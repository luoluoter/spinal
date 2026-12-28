import 'dart:convert';
import 'dart:io';
import 'package:body_mobile/models/codex_phone.dart';
import 'package:flutter_test/flutter_test.dart';

class LocalIO extends HttpOverrides {}

class FixtureClient implements HttpClient {
  final HttpClient actual;
  final int port;
  FixtureClient(this.actual, this.port);
  @override
  Duration? connectionTimeout;
  @override
  Future<HttpClientRequest> getUrl(Uri u) {
    expect(u.toString(), 'https://chatgpt.com/backend-api/wham/usage');
    return actual.getUrl(Uri.parse('http://127.0.0.1:$port${u.path}'));
  }

  @override
  Future<HttpClientRequest> postUrl(Uri u) {
    expect(u.scheme, 'https');
    expect(['auth.openai.com', 'chatgpt.com'], contains(u.host));
    return actual.postUrl(Uri.parse('http://127.0.0.1:$port${u.path}'));
  }

  @override
  void close({bool force = false}) => actual.close(force: force);
  @override
  dynamic noSuchMethod(Invocation i) => super.noSuchMethod(i);
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  test('reject wrong state, duplicate state and wrong route', () {
    for (final path in [
      '/auth/callback?state=x',
      '/auth/callback?state=a&state=a',
      '/other?state=a'
    ]) {
      expect(PhoneCodex.valid(Uri.parse(path), 'a'), isFalse);
    }
  });
  test('truncated response cannot replace drawing', () async {
    await expectLater(
        PhoneCodex.parse(Stream.value(
            'data: {"type":"response.output_text.delta","delta":"paper black"}')),
        throwsFormatException);
  });
  test(
      'phone browser callback, exchange, refreshed session and SSE with local fixture',
      () async {
    final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    addTearDown(() => server.close(force: true));
    final actual = LocalIO().createHttpClient(null);
    final claims = base64Url.encode(utf8.encode(
        '{"https://api.openai.com/auth":{"chatgpt_account_id":"fixture"}}'));
    var exchanges = 0;
    server.listen((req) async {
      final body = await utf8.decoder.bind(req).join();
      final res = req.response;
      if (req.uri.path == '/oauth/token') {
        final data = Uri.splitQueryString(body);
        if (exchanges++ == 0) {
          expect(data['code'], 'fixture');
          expect(data['code_verifier']!.length, 43);
        } else {
          expect(data['refresh_token'], 'refresh1');
        }
        res.write(jsonEncode({
          'access_token': 'x.$claims.$exchanges',
          'refresh_token': 'refresh$exchanges',
          'expires_in': exchanges == 1 ? 1 : 3600
        }));
      } else if (req.uri.path == '/backend-api/wham/usage') {
        expect(req.headers.value('authorization'), 'Bearer x.$claims.2');
        expect(req.headers.value('ChatGPT-Account-Id'), 'fixture');
        res.write('{"rate_limit":{"primary_window":{"used_percent":15}}}');
      } else {
        expect(req.uri.path, '/backend-api/codex/responses');
        expect(req.headers.value('authorization'), 'Bearer x.$claims.2');
        expect(req.headers.value('ChatGPT-Account-Id'), 'fixture');
        expect(jsonDecode(body)['store'], false);
        res.writeln(
            'data: {"type":"response.output_text.delta","delta":"paper white"}');
        res.writeln('data: {"type":"response.completed"}');
      }
      await res.close();
    });
    String? sealed;
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(PhoneCodex.channel, (c) async {
      switch (c.method) {
        case 'browser':
          final url = Uri.parse(c.arguments['url']);
          expect(url.host, 'auth.openai.com');
          expect(url.queryParameters['code_challenge_method'], 'S256');
          final req = await actual.getUrl(Uri.parse(
              'http://127.0.0.1:1455/auth/callback?code=fixture&state=${url.queryParameters["state"]}'));
          await (await req.close()).drain();
        case 'save':
          sealed = c.arguments['token'];
        case 'readSession':
          return sealed;
        default:
          fail(c.method);
      }
      return null;
    });
    final clients = List.generate(4, (_) => LocalIO().createHttpClient(null));
    await HttpOverrides.runZoned(() async {
      await PhoneCodex.login('test');
      expect(
          await PhoneCodex.generate('test', [
            {'content': 'ink'},
            {'role': 'user', 'content': 'test'}
          ]),
          'paper white');
      expect(
          (await PhoneCodex.quota('test'))['rate_limit']['primary_window']
              ['used_percent'],
          15);
      expect(exchanges, 2);
    },
        createHttpClient: (_) =>
            FixtureClient(clients.removeLast(), server.port));
    actual.close(force: true);
  });
}
