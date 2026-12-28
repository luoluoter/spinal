import 'dart:convert';
import 'package:http/http.dart' as http;

/// Spinal Cord FastMCP uses Streamable HTTP with json_response=True.
class BrainMcp {
  final Uri uri;
  final http.Client client;
  final Duration responseTimeout;
  final int responseLimit;
  final headers = {
    'Accept': 'application/json, text/event-stream',
    'Content-Type': 'application/json'
  };
  int sequence = 0;
  BrainMcp(String address,
      {http.Client? transport,
      this.responseTimeout = const Duration(seconds: 20),
      this.responseLimit = 2000000})
      : uri = Uri.parse(address),
        client = transport ?? http.Client() {
    if (uri.host.isEmpty ||
        uri.userInfo.isNotEmpty ||
        uri.hasQuery ||
        uri.hasFragment ||
        !(uri.scheme == 'https' ||
            (uri.scheme == 'http' &&
                ['127.0.0.1', 'localhost', '::1'].contains(uri.host)))) {
      client.close();
      throw const FormatException('请使用可信的 HTTPS 脊髓地址，不要在地址里填写密钥');
    }
  }
  static List<String> registeredIds(Map snapshot) => [
        for (final d in snapshot['devices'])
          if (d['identity'] is String && d['identity'].startsWith('organ:'))
            d['identity'].substring(6)
          else if (d['organ_id'] is String)
            d['organ_id']
      ];
  Future<Map> rpc(String method, Map params) async {
    final id = ++sequence;
    final notify = method.startsWith('notifications/');
    final request = http.Request('POST', uri)
      ..followRedirects = false
      ..headers.addAll(headers)
      ..body = jsonEncode({
        'jsonrpc': '2.0',
        if (!notify) 'id': id,
        'method': method,
        'params': params
      });
    final response = await client.send(request).timeout(responseTimeout);
    if (response.statusCode < 200 || response.statusCode >= 300)
      throw FormatException('脊髓连接失败 · HTTP ${response.statusCode}');
    final bytes = await response.stream.fold<List<int>>([], (a, b) {
      if (a.length + b.length > responseLimit)
        throw const FormatException('脊髓回报过大');
      return a..addAll(b);
    }).timeout(responseTimeout);
    if (notify) return {};
    final msg = jsonDecode(utf8.decode(bytes));
    if (msg['jsonrpc'] != '2.0' ||
        msg['id'] != id ||
        msg['result'] is! Map ||
        msg['error'] != null) throw FormatException('脊髓没有确认 $method');
    if (method == 'initialize') {
      final session = response.headers['mcp-session-id'];
      if (session != null) headers['MCP-Session-Id'] = session;
      headers['MCP-Protocol-Version'] = msg['result']['protocolVersion'];
    }
    return msg['result'];
  }

  Future<void> open() async {
    await rpc('initialize', {
      'protocolVersion': '2025-06-18',
      'capabilities': {},
      'clientInfo': {'name': 'body-pi', 'version': '1'}
    });
    await rpc('notifications/initialized', {});
  }

  Future<Map> call(String name, [Map args = const {}]) async {
    final reply = await rpc('tools/call', {'name': name, 'arguments': args});
    if (reply['isError'] == true)
      throw FormatException('脊髓拒绝或未完成 $name，请检查目标状态');
    return reply['structuredContent'] ??
        jsonDecode(reply['content'][0]['text']);
  }

  Future<List<Map>> capabilities() async {
    final data = await call('list_capabilities');
    return [
      for (final organ in data['organs'])
        if (organ['state'] == 'ready')
          for (final cap in organ['capabilities'])
            if (cap['available'] == true)
              {
                'organ_id': organ['organ_id'],
                'capability': cap['id'],
                'schema': cap['input'] ?? cap['inputSchema'] ?? {}
              }
    ];
  }

  Future<Map> invoke(Map action, {void Function()? onDispatch}) async {
    final options = await capabilities();
    if (!options.any((o) =>
            o['organ_id'] == action['organ_id'] &&
            o['capability'] == action['capability']) ||
        action['arguments'] is! Map) throw const FormatException('器官未就绪或能力已变化');
    onDispatch?.call();
    return call('invoke_capability', {
      for (final k in ['organ_id', 'capability', 'arguments']) k: action[k]
    });
  }

  Future<void> close() async {
    try {
      if (headers.containsKey('MCP-Session-Id')) {
        final end = http.Request('DELETE', uri)
          ..headers.addAll(headers)
          ..followRedirects = false;
        final reply =
            await client.send(end).timeout(const Duration(seconds: 3));
        await reply.stream.drain<void>().timeout(const Duration(seconds: 3));
      }
    } catch (_) {
      // Unsupported DELETE or expired session must not mask the device receipt.
    } finally {
      client.close();
    }
  }
}
