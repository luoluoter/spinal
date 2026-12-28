import 'dart:convert';
import 'package:body_mobile/brain/brain_mcp.dart';
import 'package:body_mobile/models/ink_agent.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

void main() {
  test('reject arbitrary methods and invented app controls', () {
    for (final data in [
      '{"action":"shell"}',
      '{"action":"usb","slot":1,"operation":"erase"}',
      '{"action":"invoke","arguments":{}}'
    ]) {
      expect(() => parsePlan(data), throwsFormatException);
    }
    expect(parsePlan('{"action":"develop"}')['action'], 'develop');
    expect(
        BrainMcp.registeredIds({
          'devices': [
            {'identity': 'organ:lcd'},
            {'identity': 'usb:123'}
          ]
        }),
        ['lcd']);
    expect(() => BrainMcp('http://example.com/mcp'), throwsFormatException);
  });
  test('session binding and fresh capability gate before invocation', () async {
    var ready = true, calls = 0, closed = false;
    final client = MockClient((req) async {
      if (req.method == 'DELETE') {
        closed = true;
        return http.Response('', 204);
      }
      final packet = jsonDecode(req.body);
      final method = packet['method'];
      Map result = {};
      if (method == 'initialize') {
        result = {'protocolVersion': '2025-06-18'};
      } else {
        expect(req.headers['MCP-Session-Id'], 'bound');
        if (method == 'notifications/initialized')
          return http.Response('', 202);
        final p = packet['params'];
        if (p['name'] == 'list_capabilities') {
          result = {
            'structuredContent': {
              'organs': [
                {
                  'organ_id': 'light',
                  'state': 'ready',
                  'capabilities': [
                    {'available': ready, 'id': 'light.set@1', 'input': {}}
                  ]
                }
              ]
            }
          };
        } else {
          expect(p['name'], 'invoke_capability');
          expect(p['arguments']['arguments'], {'on': true});
          expect(p['arguments'].containsKey('action'), false);
          calls++;
          result = {
            'structuredContent': {'ok': true}
          };
        }
      }
      return http.Response(
          jsonEncode({'jsonrpc': '2.0', 'id': packet['id'], 'result': result}),
          200,
          headers: {'mcp-session-id': 'bound'});
    });
    final m = BrainMcp('https://localhost/mcp', transport: client);
    await m.open();
    final task = parsePlan(
        '{"action":"invoke","organ_id":"light","capability":"light.set@1","arguments":{"on":true}}');
    var dispatched = 0;
    void send() {
      dispatched++;
    }

    expect(await m.invoke(task, onDispatch: send), {'ok': true});
    ready = false;
    await expectLater(m.invoke(task, onDispatch: send), throwsFormatException);
    expect(dispatched, 1);
    expect(calls, 1);
    await m.close();
    expect(closed, true);
  });
}
