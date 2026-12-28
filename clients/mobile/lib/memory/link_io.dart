import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'package:crypto/crypto.dart';
import 'link.dart';

Future<Map> exchangePost(ExchangeCode target, String path,
    Map<String, Object> payload, String? token) async {
  // Trust only this scan. Do not inherit the system CA list, proxies or redirects.
  final client = HttpClient(context: SecurityContext(withTrustedRoots: false))
    ..findProxy = ((_) => 'DIRECT')
    ..connectionTimeout = const Duration(seconds: 5)
    ..badCertificateCallback = (cert, host, port) =>
        host == target.host &&
        port == target.port &&
        sha256.convert(cert.der).toString() == target.pin;
  Future<Map> send() async {
    final req =
        await client.postUrl(Uri.https('${target.host}:${target.port}', path));
    req.followRedirects = false;
    req.headers.contentType = ContentType.json;
    if (token != null) req.headers.set('Authorization', 'Bearer $token');
    final body = utf8.encode(jsonEncode(payload));
    req.contentLength = body.length;
    req.add(body);
    final response = await req.close();
    final cert = response.certificate;
    if (cert == null || sha256.convert(cert.der).toString() != target.pin) {
      throw const FormatException('电脑身份不匹配，请在电脑重新生成配对码');
    }
    if (response.statusCode != 200) {
      throw ExchangeRefused(
          response.statusCode,
          switch (response.statusCode) {
            401 || 403 => '配对码已使用或连接已过期，请在电脑重新配对',
            409 => '电脑记忆已变化、重名或正在待审，请刷新比较后再试',
            429 => '操作较多，请稍后刷新，先在电脑上处理待审记忆',
            400 => '请检查内容，不要发送账号凭据、口令或整段对话',
            _ => '同步请求未完成，请检查电脑上的配对状态',
          });
    }
    final bytes = <int>[];
    await for (final block in response) {
      if (bytes.length + block.length > 512 * 1024)
        throw const FormatException('同步内容过大');
      bytes.addAll(block);
    }
    try {
      return jsonDecode(utf8.decode(bytes)) as Map;
    } catch (_) {
      throw const FormatException('电脑回执格式不匹配，请重新配对');
    }
  }

  try {
    return await send().timeout(const Duration(seconds: 10));
  } on HandshakeException {
    throw const FormatException('电脑证书不匹配，请在电脑重新生成配对码');
  } on FormatException {
    rethrow;
  } catch (_) {
    throw const FormatException('未收到电脑回执，请检查两端 Wi-Fi 和配对时间，刷新后再试');
  } finally {
    client.close(force: true);
  }
}
