import 'dart:convert';
import 'dart:io';

import 'package:body_mobile/desktop/controls.dart' show controlActions;
import 'package:body_mobile/desktop/controls_receipt.dart';
import 'package:body_mobile/desktop/local_spinal.dart';
import 'package:crypto/crypto.dart';
import 'package:flutter_test/flutter_test.dart';

const profile = '00000000-0000-4000-8000-000000000001';
const other = '00000000-0000-4000-8000-000000000002';

void main() {
  late HttpServer server;
  late Directory meta;
  late LocalSpinal client;
  late Map<String, Map<String, dynamic>> replies;
  late Map<String, Map> envelopes;
  late List<Map> payloads;
  String? hangOn;
  late List<String> calls;
  late List<String> paths;
  late List<int> png;
  late String redirect;
  late bool stall;

  Future<void> register(
      {String? endpoint, String id = profile, int? port}) async {
    await File('${meta.path}/mcp.json').writeAsString(jsonEncode({
      'profile_id': id,
      'port': port ?? server.port,
      'endpoint': endpoint ?? 'http://127.0.0.1:${port ?? server.port}/mcp'
    }));
  }

  setUp(() async {
    server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
    final root = await Directory.systemTemp.createTemp('spinal-desktop-');
    meta = await Directory('${root.path}/hippocampus').create();
    await File('${meta.path}/identity.json').writeAsString(jsonEncode({
      'version': 1,
      'settings': 'roles.json',
      'profile_id': profile,
    }));
    await register();
    client = LocalSpinal(profileDirectory: root.path);
    envelopes = {};
    payloads = [];
    hangOn = null;
    calls = [];
    paths = [];
    redirect = '';
    stall = false;
    // Header of a synthetic 320 × 172 PNG for transport and digest checks.
    png = [
      ...base64Decode('iVBORw0KGgo='),
      0,
      0,
      0,
      13,
      ...ascii.encode('IHDR'),
      0,
      0,
      1,
      64,
      0,
      0,
      0,
      172
    ];
    replies = {
      'hippocampus_status': {
        'profile_id': profile,
        'port': server.port,
        'mcp_enabled': true,
      },
      'list_organs': {
        'devices': [
          {
            'identity': 'organ:panel',
            'name': '显示器',
            'state': 'ready',
            'kind': 'ee05',
            'firmware_version': '1.2.3',
            'capabilities': '墨水屏 · 按键',
            'path': '/private/port'
          },
          {'identity': 'usb:unknown', 'state': 'detected'},
        ],
        'topology': {
          'local_host': {'id': 'root'},
          'hosts': [
            {'id': 'host:relay', 'name': '192.0.2.1'}
          ],
          'links': [
            {
              'from': 'root',
              'to': 'host:relay',
              'protocol': 'HTTPS',
              'state': 'verified'
            },
            {
              'from': 'host:relay',
              'to': 'organ:panel',
              'protocol': 'USB',
              'state': 'verified'
            },
          ],
        },
        'events': [
          {'id': 20}
        ],
      },
      'list_capabilities': {
        'organs': [
          {
            'organ_id': 'panel',
            'state': 'offline',
            'capabilities': [
              {'id': 'display.image@1', 'available': true}
            ]
          },
          {
            'organ_id': 'voice',
            'name': '语音',
            'state': 'ready',
            'adapter_version': '2.0.0',
            'capabilities': [
              {'id': 'audio.record@1', 'available': true},
              {'id': 'audio.play@1', 'available': false},
            ]
          },
          {'organ_id': 'remote', 'state': 'offline'},
        ],
      },
      'hippocampus_overview': {
        'memory_entries': 3,
        'total_bytes': 50,
        'backups': {'portable': 1, 'encrypted': 2},
        'history': {'mode': 'off'},
      },
      'app_project_list': {
        'official': [
          {'id': 'official:clock', 'name': '时钟'}
        ],
        'personal': [
          {'id': 'personal:clock', 'name': '时钟'}
        ],
      },
      'first_signal': {
        'simulated': true,
        'verified': true,
        'width': 320,
        'height': 172,
        'mood': 'love',
        'sha256': sha256.convert(png).toString(),
        'image_url': 'http://127.0.0.1:${server.port}/first-signal/love.png',
      },
      'activity': {
        'sequence': 24,
        'events': [
          {'id': 20, 'label': '↓ MCP', 'message': 'old · panel 请求取图'},
          {
            'id': 21,
            'label': '↓ Capability',
            'message': 'secret · voice · audio.record@1'
          },
          {
            'id': 22,
            'label': '↑ Capability',
            'message': 'secret · voice · unavailable'
          },
          {
            'id': 23,
            'label': '↑ MCP',
            'message': 'secret · panel status 返回',
            'route': {'organ_id': 'panel', 'endpoint': '/private/port'}
          },
          {'id': 24, 'label': '↓ MCP', 'message': 'secret · unknown 请求录音'},
        ],
      },
    };
    server.listen((req) async {
      final response = req.response;
      final path = req.uri.path;
      paths.add(path);
      if (stall) return;
      if (path == redirect) {
        await response
            .redirect(Uri.parse('http://127.0.0.1:${server.port}/blocked'));
        return;
      }
      if (path == '/mcp') {
        expect(req.headers.value('X-Spinal-Client-Role'), 'infrastructure');
        if (req.method == 'DELETE') {
          response.statusCode = 204;
        } else {
          final packet = jsonDecode(await utf8.decoder.bind(req).join());
          final method = packet['method'];
          if (method == 'initialize') {
            response.headers.set('MCP-Session-Id', 'session');
          } else {
            expect(req.headers.value('MCP-Session-Id'), 'session');
          }
          if (method == 'notifications/initialized') {
            response.statusCode = 202;
          } else {
            Map result = {'protocolVersion': '2025-11-25'};
            if (method != 'initialize') {
              expect(method, 'tools/call');
              final String name = packet['params']['name'];
              calls.add(name);
              payloads.add(packet['params']['arguments']);
              if (name == hangOn) return;
              expect({...replies, ...envelopes}, contains(name));
              result = envelopes[name] ?? {'structuredContent': replies[name]};
            }
            response.write(jsonEncode(
                {'jsonrpc': '2.0', 'id': packet['id'], 'result': result}));
          }
        }
      } else if (path == '/nervous-system/activity') {
        expect(req.headers.value('X-Spinal-Activity'), '1');
        response.write(jsonEncode(replies['activity']));
      } else if (path == '/first-signal/love.png') {
        response.add(png);
      } else {
        response.statusCode = 404;
      }
      await response.close();
    });
  });

  tearDown(() async {
    await client.close();
    await server.close(force: true);
    await meta.parent.delete(recursive: true);
  });

  test('restore embedded MCP only for the same valid registration', () async {
    final key = await client.servicePreference();
    expect(key, isNotNull);
    expect(key, isNot(contains(profile)));
    expect(
        await client.servicePreference(
            expected: SpinalSnapshot(profile: profile, port: server.port)),
        key);
    expect(
        await client.servicePreference(
            expected: SpinalSnapshot(profile: other, port: server.port)),
        isNull);
    await register(port: server.port == 12345 ? 12346 : 12345);
    expect(await client.servicePreference(), isNot(key));
    await register(id: other);
    expect(await client.servicePreference(), isNull);
    await register();
    await File(meta.path + '/pending-activation').create();
    expect(await client.servicePreference(), isNull);
    expect(calls, isEmpty);
  });

  test(
      'authenticate first, merge connection states without promoting stale capabilities',
      () async {
    final data = await client.snapshot();
    expect(calls, [
      'hippocampus_status',
      'list_organs',
      'list_capabilities',
      'hippocampus_overview',
      'app_project_list'
    ]);
    expect(data.organs, hasLength(3));
    expect(data.readyCount, 2);
    final panel = data.organs.first;
    expect(panel.id, 'panel');
    expect(panel.hostId, 'host:relay');
    expect(panel.version, '1.2.3');
    expect(panel.capabilities, ['墨水屏', '按键', 'display.image@1']);
    expect(panel.availableCapabilities, ['墨水屏', '按键']);
    expect(data.organs[1].availableCapabilities, ['audio.record@1']);
    expect(data.organs[1].version, isNull);
    expect(data.hosts.single.name, '神经节');
    expect(data.hosts.single.state, 'verified');
    expect(data.links.last.to, 'panel');
    expect(data.officialApps.single.id, 'official:clock');
    expect(data.personalApps.single.id, 'personal:clock');
    expect(data.memoryCount, 3);
    expect(data.storageBytes, 50);
    expect(data.backupCount, 3);
    expect(data.historyMode, 'off');
  });

  test('an empty profile is valid, a missing inventory is not', () async {
    replies['list_organs'] = {'devices': []};
    replies['list_capabilities'] = {'organs': []};
    replies['app_project_list'] = {'official': [], 'personal': []};
    final snapshot = await client.snapshot();
    expect(snapshot.organs, isEmpty);
    expect(snapshot.hosts, isEmpty);
    expect(snapshot.readyCount, 0);
    expect(await client.activity(), isEmpty);
    replies['list_capabilities'] = {};
    await expectLater(client.snapshot(), throwsFormatException);
  });

  test('no replay, raw activity text or unmatched targets', () async {
    await client.snapshot();
    final events = await client.activity();
    expect(events.map((e) => e.id), ['21', '22', '23']);
    expect(events.map((e) => e.organId), ['voice', 'voice', 'panel']);
    expect(events.map((e) => e.label), ['↓ 请求录音', '↑ 调用失败', '↑ 收到回报']);
    expect(events[1].failed, isTrue);
    expect(await client.activity(), isEmpty);
    expect(calls.where((s) => s == 'hippocampus_status'), hasLength(3));
  });

  test(
      'deny unregistered, mismatched or pending local profiles before connecting',
      () async {
    await File('${meta.path}/mcp.json').delete();
    await expectLater(client.snapshot(), throwsFormatException);
    await register(endpoint: 'http://example.invalid/mcp');
    await expectLater(client.snapshot(), throwsFormatException);
    await register(id: other);
    await expectLater(client.snapshot(), throwsFormatException);
    await register();
    await Link('${meta.path}/pending-activation').create('missing-target');
    await expectLater(client.snapshot(), throwsFormatException);
    expect(paths, isEmpty);
  });

  test('recheck activation before polling current local activity', () async {
    await client.snapshot();
    paths.clear();
    await File('${meta.path}/pending-activation').create();
    await expectLater(client.activity(), throwsFormatException);
    expect(paths, isEmpty);
  });

  test(
      'recheck identity and port on a reused session before even a simulated call',
      () async {
    await client.snapshot();
    calls.clear();
    final status = replies['hippocampus_status']!;
    status['profile_id'] = other;
    await expectLater(client.firstSignal(), throwsFormatException);
    status['profile_id'] = profile;
    status['port'] = 0;
    await expectLater(client.snapshot(), throwsFormatException);
    status['port'] = server.port;
    status['mcp_enabled'] = false;
    await expectLater(client.snapshot(), throwsFormatException);
    expect(calls, everyElement('hippocampus_status'));
  });

  test('follow neither MCP redirects nor preview redirects', () async {
    redirect = '/mcp';
    await expectLater(client.snapshot(), throwsFormatException);
    redirect = '/first-signal/love.png';
    await expectLater(client.firstSignal(), throwsFormatException);
    expect(paths, isNot(contains('/blocked')));
  });

  test(
      'virtual preview is opt-in, simulated, pinned to localhost and digest-checked',
      () async {
    await client.snapshot();
    expect(calls, isNot(contains('first_signal')));
    expect(await client.firstSignal(), png);
    final demo = replies['first_signal']!;
    demo['simulated'] = false;
    await expectLater(client.firstSignal(), throwsFormatException);
    demo['simulated'] = true;
    demo['sha256'] = 'bad';
    await expectLater(client.firstSignal(), throwsFormatException);
    demo['image_url'] = 'https://example.invalid/private';
    await expectLater(client.firstSignal(), throwsFormatException);
    expect(paths.where((p) => p.endsWith('.png')), hasLength(2));
  });

  test('timeout abandons the hung session and allows retry', () async {
    stall = true;
    await client.close();
    client = LocalSpinal(
        profileDirectory: meta.parent.path,
        timeout: const Duration(milliseconds: 500));
    await expectLater(client.snapshot(), throwsFormatException);
    stall = false;
    expect((await client.snapshot()).readyCount, 2);
  });

  group('profile-bound desktop tools', () {
    const panel = {'organ_id': 'panel'};
    const status = 'ee05_status';
    const board = {...panel, 'app': 'clock', 'boot_id': 7, 'generation': 5};
    const recording = {
      'organ_id': 'voice',
      'capability': 'audio.record@1',
      'arguments': {'duration_ms': 500}
    };
    const schema = {
      'type': 'object',
      'properties': {
        'duration_ms': {'type': 'integer', 'minimum': 100}
      }
    };
    const beforeDevice = [
      'hippocampus_status',
      'list_organs',
      'list_capabilities'
    ];

    void clearLog() {
      calls.clear();
      payloads.clear();
      paths.clear();
    }

    setUp(() {
      final Map voice = replies['list_capabilities']!['organs'][1];
      voice['capabilities'] = [
        {'id': 'audio.record@1', 'available': true, 'input': schema},
        {'id': 'audio.play@1', 'available': false, 'inputSchema': schema},
        {'id': 'firmware.apply@1', 'available': true, 'input': {}}
      ];
      replies[status] = {...panel, 'online': true};
    });

    test(
        'each catalog, control and deployment tool reaches MCP exactly once with its own arguments',
        () async {
      final inventory = replies['list_organs']!;
      inventory['devices'] = [
        ...inventory['devices'],
        for (final kind in ['lcd147', 'sticky', 'recamera', 'xiao-cam'])
          {'identity': 'organ:$kind', 'kind': kind, 'state': 'ready'}
      ];
      final snapshot = await client.snapshot();
      final organs = {for (final o in snapshot.organs) o.id: o};
      final voice = organs['voice']!;
      expect(voice.schemas['audio.record@1'], schema);
      expect(voice.schemas, isNot(contains('audio.play@1')));
      expect(controlActions(voice), ['audio.record@1']);
      const item = {'item_id': 'demo-clock'};
      const source = {'source_id': 'official'};
      const lcd = {'organ_id': 'lcd147'};
      final picture = {'image_base64': base64Encode(png)};
      final hash = sha256.convert(png).toString();
      for (final (name, args) in <(String, Map<String, dynamic>)>[
        ('app_library_list', {}),
        ('app_release_sources', {}),
        ('app_release_list', source),
        (
          'app_library_import',
          {
            'bundle': {'kind': 'ee05'}
          }
        ),
        (
          'app_library_fetch',
          {...source, ...item, 'expected_release': 2, 'expected_sha256': hash}
        ),
        ('app_library_check', {...panel, ...item}),
        (
          'app_library_install',
          {
            ...panel,
            ...item,
            'confirmation': {
              ...board,
              ...item,
              'kind': 'ee05',
              'release': 2,
              'sha256': hash,
              'firmware': '1.2.3',
              'replaces': []
            }
          }
        ),
        ('board_app_report', panel),
        for (final op in ['start', 'stop'])
          ('board_app', {...board, 'operation': op}),
        ('invoke_capability', recording),
        ('capability_job', {'organ_id': 'voice', 'job_id': other}),
        ('ee05_display', {...panel, ...picture}),
        (status, {...panel, 'expected_ticket': 8}),
        ('lcd147_display', {...lcd, ...picture}),
        ('lcd147_imu', {...lcd, 'max_age_ms': 0}),
        ('sticky_status', {'organ_id': 'sticky'}),
        ('recamera_inference', {'organ_id': 'recamera'}),
        ('camera_snapshot', {'organ_id': 'xiao-cam', 'max_age_ms': 0}),
      ]) {
        clearLog();
        final target = organs[args['organ_id']];
        final response = {
          if (target != null) 'organ_id': target.id,
          'op': name
        };
        replies[name] = response;
        if (name == 'camera_snapshot') {
          envelopes[name] = {
            'content': [
              {
                'type': 'image',
                'mimeType': 'image/png',
                'data': base64Encode(png)
              }
            ]
          };
        } else if (name == status) {
          envelopes[name] = {
            'content': [
              {'type': 'text', 'text': jsonEncode(response)}
            ]
          };
        }
        final result = await client.tool(snapshot, name, args, organ: target);
        expect(
            calls,
            [
              if (target != null) ...beforeDevice else 'hippocampus_status',
              name
            ],
            reason: name);
        expect(payloads.last, args, reason: name);
        if (name == 'camera_snapshot') {
          expect(controlActions(target!), contains(name));
          expect(result['mime_type'], 'image/png');
          expect(parseControlReceipt(name, target.id, result).picture, png);
        } else {
          expect(result, response, reason: name);
        }
      }
    });

    test(
        'rejects stale, unknown, cross-target or out-of-scope calls before any HTTP request',
        () async {
      final data = await client.snapshot();
      final screen = data.organs.first;
      final voice = data.organs[1];
      final remote = data.organs.last;
      clearLog();
      for (final (tool, args, target)
          in <(String, Map<String, dynamic>, SpinalOrgan?)>[
        ('firmware_upgrade', panel, screen),
        ('user_profile_update', {}, null),
        ('app_library_list', panel, null),
        ('app_library_list', {}, screen),
        ('app_library_import', {'bundle': 'path'}, null),
        (
          'app_library_fetch',
          {'source_id': 'official', 'item_id': 'demo-clock'},
          null
        ),
        ('app_library_install', {...panel, 'item_id': 'demo-clock'}, screen),
        for (final conflict in [
          {'organ_id': 'voice'},
          {'kind': 'lcd147'},
          {'item_id': 'other'}
        ])
          (
            'app_library_install',
            {
              ...panel,
              'item_id': 'demo-clock',
              'confirmation': {
                ...panel,
                'kind': 'ee05',
                'item_id': 'demo-clock',
                ...conflict
              }
            },
            screen
          ),
        ('app_library_check', {...panel, 'item_id': null}, screen),
        ('board_app_report', {'organ_id': 'voice'}, voice),
        ('board_app', {...board, 'operation': 'remove'}, screen),
        (
          'board_app',
          {...board, 'operation': 'start', 'generation': '5'},
          screen
        ),
        (
          'invoke_capability',
          {...recording, 'capability': 'firmware.apply@1'},
          voice
        ),
        (
          'invoke_capability',
          {...recording, 'capability': 'audio.play@1'},
          voice
        ),
        ('invoke_capability', {...recording, 'arguments': []}, voice),
        ('invoke_capability', {...recording, 'force': true}, voice),
        ('capability_job', {'organ_id': 'voice'}, voice),
        ('camera_snapshot', {...panel, 'max_age_ms': 0}, screen),
        (
          'lcd147_display',
          {...panel, 'image_base64': base64Encode(png)},
          screen
        ),
        ('ee05_display', {...panel, 'image_base64': false}, screen),
        (status, {...panel, 'expected_ticket': -1}, screen),
        (status, panel, null),
        (status, panel, voice),
        (status, {'organ_id': remote.id}, remote),
        (status, {...panel, 'route': 'foreign'}, screen),
        (
          status,
          {'organ_id': 'elsewhere'},
          const SpinalOrgan(id: 'elsewhere', kind: 'ee05', state: 'ready')
        ),
      ]) {
        await expectLater(
            client.tool(data, tool, args, organ: target), throwsFormatException,
            reason: tool);
      }
      await expectLater(
          client.tool(const SpinalSnapshot(), 'app_library_list', {}),
          throwsFormatException);
      expect(paths, isEmpty);
    });

    test('pins nested arguments and target before asynchronous preflight',
        () async {
      final data = await client.snapshot();
      final arguments = {'duration_ms': 500};
      final args = {...recording, 'arguments': arguments};
      replies['invoke_capability'] = {'organ_id': 'voice'};
      clearLog();
      final result =
          client.tool(data, 'invoke_capability', args, organ: data.organs[1]);
      args['organ_id'] = 'panel';
      arguments['duration_ms'] = 4500;
      await result;
      expect(calls, [...beforeDevice, 'invoke_capability']);
      expect(payloads.last, recording);
    });

    test('board adapter support follows current availability', () async {
      final Map adapter = replies['list_capabilities']!['organs'][1];
      final cap = {'id': 'board.app@1', 'available': true};
      adapter['capabilities'] = [cap];
      final data = await client.snapshot();
      final target = data.organs[1];
      expect(target.boardKind, 'watcher');
      expect(controlActions(target), isEmpty);
      clearLog();
      cap['available'] = false;
      await expectLater(
          client.tool(data, 'board_app_report', {'organ_id': target.id},
              organ: target),
          throwsFormatException);
      expect(calls, beforeDevice);
    });

    test(
        'rechecks local registration and live service identity and port for each request',
        () async {
      final data = await client.snapshot();
      Future<Map> read() =>
          client.tool(data, status, panel, organ: data.organs.first);
      clearLog();
      final changedPort = server.port == 65000 ? 65001 : 65000;
      await register(port: changedPort);
      await expectLater(read(), throwsFormatException);
      await register(id: other);
      final identity = File('${meta.path}/identity.json');
      final initial = await identity.readAsString();
      await identity.writeAsString(initial.replaceFirst(profile, other));
      await expectLater(
          client.tool(data, 'app_library_list', {}), throwsFormatException);
      expect(paths, isEmpty);
      await identity.writeAsString(initial);
      await register();
      final initialStatus = replies['hippocampus_status']!;
      for (final value in [
        {...initialStatus, 'profile_id': other},
        {...initialStatus, 'port': changedPort},
        {...initialStatus, 'mcp_enabled': false},
      ]) {
        clearLog();
        replies['hippocampus_status'] = value;
        await expectLater(read(), throwsFormatException);
        expect(calls, ['hippocampus_status']);
      }
    });

    test(
        'preflight catches moved, replaced and offline targets and revoked capabilities',
        () async {
      final data = await client.snapshot();
      final inventory = replies['list_organs']!;
      final device = inventory['devices'].first;
      final link = inventory['topology']['links'].last;
      for (final (entry, key, value) in <(Map, String, String)>[
        (device, 'kind', 'sticky'),
        (device, 'state', 'offline'),
        (device, 'identity', 'organ:replacement'),
        (link, 'from', 'host:other'),
      ]) {
        clearLog();
        final saved = entry[key];
        entry[key] = value;
        await expectLater(
            client.tool(data, status, panel, organ: data.organs.first),
            throwsFormatException,
            reason: key);
        expect(calls, beforeDevice, reason: key);
        entry[key] = saved;
      }
      clearLog();
      replies['list_capabilities']!['organs'][1]['capabilities'][0]
          ['available'] = false;
      await expectLater(
          client.tool(data, 'invoke_capability', recording,
              organ: data.organs[1]),
          throwsFormatException);
      expect(calls, beforeDevice);
    });

    test(
        'an error, malformed or mismatched reply is sanitized and never resubmitted',
        () async {
      final data = await client.snapshot();
      const secret = '/private/test-device';
      for (final result in [
        {
          'isError': true,
          'content': [
            {'type': 'text', 'text': '未授权 $secret'}
          ]
        },
        {
          'content': [
            {'type': 'text', 'text': 'not json $secret'}
          ]
        },
        {'structuredContent': []},
        {
          'structuredContent': {'organ_id': 'voice', 'path': secret}
        },
      ]) {
        clearLog();
        envelopes['ee05_display'] = result;
        await expectLater(
            client.tool(data, 'ee05_display',
                {...panel, 'image_base64': base64Encode(png)},
                organ: data.organs.first),
            throwsA(isA<FormatException>().having(
                (e) => e.message,
                'message',
                allOf([
                  isNot(contains(secret)),
                  if (result['isError'] == true) contains('未授权')
                ]))));
        expect(calls, [...beforeDevice, 'ee05_display']);
      }
    });

    test(
        'a lost write receipt allows a subsequent read without replaying the write',
        () async {
      await client.close();
      client = LocalSpinal(
          profileDirectory: meta.parent.path,
          toolTimeout: const Duration(milliseconds: 700));
      final data = await client.snapshot();
      final screen = data.organs.first;
      clearLog();
      hangOn = 'ee05_display';
      await expectLater(
          client.tool(data, 'ee05_display',
              {...panel, 'image_base64': base64Encode(png)}, organ: screen),
          throwsA(isA<FormatException>()
              .having((e) => e.message, 'message', contains('核对设备状态'))));
      hangOn = null;
      expect((await client.tool(data, status, panel, organ: screen))['online'],
          isTrue);
      expect(calls, [...beforeDevice, 'ee05_display', ...beforeDevice, status]);
    });
  });
}
