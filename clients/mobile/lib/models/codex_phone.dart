import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';
import 'package:crypto/crypto.dart';
import 'package:flutter/services.dart';

// Android transport for Pi 1.10 openai-codex. The WebView only sees drawing text.
class PhoneCodex {
  static const channel = MethodChannel('body/ink_model');
  static const clientId = 'app_EMoamEEZ73f0CkXaXp7hrann';
  static const redirect = 'http://localhost:1455/auth/callback';
  static const root = 'https://auth.openai.com';
  static HttpServer? listener;
  static Future<String>? refreshing;
  static int epoch = 0;
  static String nonce() {
    final rng = Random.secure();
    return base64Url
        .encode(List.generate(32, (_) => rng.nextInt(256)))
        .replaceAll('=', '');
  }

  static bool valid(Uri u, String state) =>
      u.path == '/auth/callback' &&
      u.queryParameters['state'] == state &&
      state.isNotEmpty &&
      u.queryParametersAll['state']?.length == 1;

  static void cancel() {
    epoch++;
    unawaited(listener?.close(force: true));
  }

  static Future<String> login(String model) async {
    final generation = ++epoch;
    final verifier = nonce(), state = nonce();
    final challenge = base64Url
        .encode(sha256.convert(ascii.encode(verifier)).bytes)
        .replaceAll('=', '');
    final url = Uri.parse('$root/oauth/authorize').replace(queryParameters: {
      'client_id': clientId,
      'response_type': 'code',
      'redirect_uri': redirect,
      'scope': 'openid profile email offline_access',
      'code_challenge_method': 'S256',
      'code_challenge': challenge,
      'state': state,
      'id_token_add_organizations': 'true',
      'codex_cli_simplified_flow': 'true',
      'originator': 'pi'
    });
    final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 1455);
    listener = server;
    final code = Completer<String>();
    try {
      if (generation != epoch) throw const FormatException('已取消登录');
      server.listen((request) async {
        final ok = request.method == 'GET' && valid(request.uri, state);
        final response = request.response;
        response.statusCode = ok ? 200 : 400;
        response.headers.contentType = ContentType.text;
        response.headers.set('Cache-Control', 'no-store');
        response.headers.set('Referrer-Policy', 'no-referrer');
        response.write(ok ? '请返回 Body 查看登录结果，可关闭此页。' : '链接已失效，请返回 Body。');
        try {
          await response.close();
        } on IOException {/* browser left */}
        if (ok && !code.isCompleted)
          code.complete(request.uri.queryParameters['code'] ?? '');
      }, onDone: () {
        if (!code.isCompleted) code.complete('');
      });
      await channel
          .invokeMethod('browser', {'profile': 'codex', 'url': url.toString()});
      final value = await code.future.timeout(const Duration(minutes: 5));
      if (value.isEmpty || epoch != generation)
        throw const FormatException('已取消登录');
      await exchange({
        'grant_type': 'authorization_code',
        'code': value,
        'redirect_uri': redirect,
        'code_verifier': verifier
      }, model, generation);
      return 'chatgpt.com · $model';
    } finally {
      if (identical(listener, server)) listener = null;
      await server.close(force: true);
    }
  }

  static Future<HttpClientResponse> post(HttpClient client, String url,
      String body, Map<String, String> headers) async {
    final req = await client.postUrl(Uri.parse(url));
    req.followRedirects = false;
    headers.forEach((key, value) => req.headers.set(key, value));
    req.add(utf8.encode(body));
    return req.close().timeout(const Duration(seconds: 45));
  }

  static Future<String> exchange(
      Map<String, String> fields, String model, int generation) async {
    final client = HttpClient()
      ..connectionTimeout = const Duration(seconds: 15);
    try {
      final response = await post(
          client,
          '$root/oauth/token',
          Uri(queryParameters: {...fields, 'client_id': clientId}).query,
          {'Content-Type': 'application/x-www-form-urlencoded'});
      if (response.statusCode != 200)
        throw const FormatException('授权失效，请重新登录 ChatGPT');
      final data = jsonDecode(await utf8.decoder
          .bind(response)
          .join()
          .timeout(const Duration(seconds: 15)));
      final access = data['access_token'] as String;
      final refresh =
          (data['refresh_token'] ?? fields['refresh_token']) as String;
      final expires = DateTime.now().millisecondsSinceEpoch +
          (data['expires_in'] as int) * 1000;
      if (epoch != generation || access.isEmpty || refresh.isEmpty)
        throw const FormatException('登录已中止');
      final sealed =
          base64Url.encode(utf8.encode(jsonEncode([access, refresh, expires])));
      await channel.invokeMethod(
          'save', {'profile': 'codex', 'token': sealed, 'model': model});
      return access;
    } finally {
      client.close(force: true);
    }
  }

  static Future<String> access(String model, bool force) async {
    final generation = epoch;
    final value =
        await channel.invokeMethod<String>('readSession', {'profile': 'codex'});
    final saved = jsonDecode(utf8.decode(base64Url.decode(value!)));
    if (!force && DateTime.now().millisecondsSinceEpoch + 120000 < saved[2])
      return saved[0];
    return refreshing ??= exchange(
            {'grant_type': 'refresh_token', 'refresh_token': saved[1]},
            model,
            generation)
        .whenComplete(() => refreshing = null);
  }

  static Future<String> parse(Stream<String> lines) async {
    final out = StringBuffer();
    await for (final line in lines) {
      if (!line.startsWith('data:')) continue;
      final raw = line.substring(5).trim();
      if (raw == '[DONE]') break;
      final item = jsonDecode(raw);
      if (item['type'] == 'response.output_text.delta')
        out.write(item['delta'] as String);
      if (out.length > 16384) throw const FormatException('图形过于复杂');
      if (item['type'] == 'response.completed' && out.isNotEmpty)
        return out.toString();
      if (['error', 'response.failed', 'response.incomplete']
          .contains(item['type'])) break;
    }
    throw const FormatException('Codex 未完整返回画稿，请重试或切换模型');
  }

  static Future<Map> quota(String model) async {
    final token = await access(model, false);
    final claims = jsonDecode(utf8
        .decode(base64Url.decode(base64Url.normalize(token.split('.')[1]))));
    final account =
        claims['https://api.openai.com/auth']['chatgpt_account_id'] as String;
    final client = HttpClient()..connectionTimeout = const Duration(seconds: 6);
    try {
      final req = await client
          .getUrl(Uri.parse('https://chatgpt.com/backend-api/wham/usage'));
      req.followRedirects = false;
      req.headers.set('Authorization', 'Bearer $token');
      req.headers.set('ChatGPT-Account-Id', account);
      final res = await req.close().timeout(const Duration(seconds: 8));
      if (res.statusCode != 200) throw const FormatException('查询失败');
      final bytes = await res.fold<List<int>>([], (a, b) {
        if (a.length + b.length > 131072) throw const FormatException('响应过大');
        return a..addAll(b);
      }).timeout(const Duration(seconds: 8));
      return jsonDecode(utf8.decode(bytes)) as Map;
    } finally {
      client.close(force: true);
    }
  }

  static Future<String> generate(String model, List messages,
      {bool retry = true}) async {
    final token = await access(model, !retry);
    final claims = jsonDecode(utf8
        .decode(base64Url.decode(base64Url.normalize(token.split('.')[1]))));
    final account =
        claims['https://api.openai.com/auth']['chatgpt_account_id'] as String;
    final client = HttpClient()
      ..connectionTimeout = const Duration(seconds: 15);
    try {
      final r = await post(
          client,
          'https://chatgpt.com/backend-api/codex/responses',
          jsonEncode({
            'model': model,
            'store': false,
            'stream': true,
            'instructions': messages.first['content'],
            'input': messages
                .skip(1)
                .map((m) => {'role': m['role'], 'content': m['content']})
                .toList()
          }),
          {
            'Authorization': 'Bearer $token',
            'ChatGPT-Account-Id': account,
            'originator': 'pi',
            'OpenAI-Beta': 'responses=experimental',
            'Accept': 'text/event-stream',
            'Content-Type': 'application/json'
          });
      if (r.statusCode == 401 && retry)
        return await generate(model, messages, retry: false);
      if (r.statusCode != 200)
        throw FormatException(switch (r.statusCode) {
          401 => '请重新登录 ChatGPT',
          403 => '账号无权使用此模型，请检查订阅',
          429 => 'Codex 已限流或额度用尽',
          _ => 'Codex 请求失败（${r.statusCode}），请检查模型'
        });
      return await parse(utf8.decoder.bind(r).transform(const LineSplitter()))
          .timeout(const Duration(seconds: 70));
    } finally {
      client.close(force: true);
    }
  }
}
