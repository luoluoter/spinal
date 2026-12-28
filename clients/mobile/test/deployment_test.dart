import 'dart:convert';

import 'package:body_mobile/desktop/deployment.dart';
import 'package:body_mobile/desktop/deployment_protocol.dart';
import 'package:body_mobile/desktop/local_spinal.dart';
// ignore: deprecated_member_use
import 'package:flutter/cupertino.dart';
import 'package:flutter_test/flutter_test.dart';

const target =
    SpinalOrgan(id: 'panel', kind: 'lcd147', name: '测试屏', state: 'ready');
const snapshot = SpinalSnapshot(port: 12345, profile: 'test', organs: [target]);

const release = {
  'kind': 'lcd147',
  'id': 'demo-audio',
  'app': 'spectrum',
  'name': '节拍器',
  'release': 4
};

class _Tools extends LocalSpinal {
  int generation = 2, writes = 0;
  bool disconnect = false, wrongReceipt = false, omitVersion = false;
  String? active;
  String reviewTarget = target.id;
  final apps = <String, int?>{'pointer': 2};
  final tools = <String>[];
  final digest = 'a' * 64;
  final flags = <String, dynamic>{};
  String? downloaded;
  Map? confirmation;
  @override
  Future<Map> tool(SpinalSnapshot s, String name, Map<String, dynamic> args,
      {SpinalOrgan? organ}) async {
    validateTool(name, args, organ);
    expect(s, snapshot);
    if (organ != null) expect(organ, target);
    tools.add(name);
    switch (name) {
      case 'app_library_list':
        return {
          'apps': [
            release,
            {...release, 'kind': 'ee05'},
            {...release, 'kind': 'draft'}
          ]
        };
      case 'app_release_sources':
        return {
          'sources': [
            {'id': 'sample', 'publisher_fingerprint': digest}
          ]
        };
      case 'app_release_list':
        return {
          'source_id': args['source_id'],
          'items': [
            {...release, 'package_sha256': digest}
          ]
        };
      case 'app_library_fetch':
        expect(args, {
          'source_id': 'sample',
          'item_id': 'demo-audio',
          'expected_release': 4,
          'expected_sha256': digest
        });
        downloaded = args['item_id'];
        return {'id': downloaded, 'result': 'imported'};
      case 'app_library_import':
        return {'id': args['bundle']['id'], 'result': 'present'};
      case 'board_app_report':
        return {
          'organ_id': target.id,
          'kind': target.kind,
          'source': 'board_ack',
          'boot_id': 1,
          'generation': generation,
          'active_app': active,
          'run_state': active == null ? 'idle' : 'running',
          'inventory_complete': true,
          'apps': [
            for (final e in apps.entries) {'id': e.key, 'release': e.value}
          ],
          ...flags
        };
      case 'app_library_check':
        final fields = {
          'organ_id': reviewTarget,
          'app': 'spectrum',
          'release': 4,
          'firmware': 'fixture',
          'replaces': apps.containsKey('pointer') ? ['pointer'] : []
        };
        confirmation = {
          ...fields,
          'item_id': 'demo-audio',
          'kind': target.kind,
          'boot_id': 1,
          'generation': generation,
          'sha256': digest
        };
        return {
          ...fields,
          'name': '节拍器',
          'active_app': active,
          'updating': apps.containsKey('spectrum'),
          'confirmation': confirmation
        };
      case 'app_library_install':
      case 'board_app':
        final op = args['operation'] ?? 'install';
        if (op == 'install') {
          expect(args['confirmation'], confirmation);
          apps
            ..remove('pointer')
            ..['spectrum'] = omitVersion ? null : 4;
        } else {
          expect(args['boot_id'], 1);
          expect(args['generation'], generation);
          active = op == 'start' ? args['app'] : null;
        }
        generation++;
        writes++;
        if (disconnect) throw const FormatException('test');
        return {
          'organ_id': target.id,
          'result': 'applied',
          'app': 'spectrum',
          'execution': {
            'stage': 'applied',
            'operation': 'app.$op',
            'organ_id': wrongReceipt ? 'other' : target.id
          }
        };
    }
    throw StateError(name);
  }
}

void main() {
  late _Tools client;
  late DeploymentSession session;
  setUp(() {
    client = _Tools();
    session = DeploymentSession(client, snapshot, target);
  });
  test('session changes and stale controls cannot replay board writes',
      () async {
    final other = DeploymentSession(client, snapshot, target);
    final plan = await session.prepare((await session.library()).single);
    expect(() => other.install(plan), throwsA(isA<DeploymentError>()));
    final before = await session.report();
    expect(() => other.control(before, 'pointer', start: true),
        throwsA(isA<DeploymentError>()));
    expect(client.writes, 0);
    expect((await session.control(before, 'pointer', start: true)).verified,
        isTrue);
    expect(() => session.control(before, 'pointer', start: true),
        throwsA(isA<DeploymentError>()));
    expect(client.writes, 1);
  });
  test('only available board adapters offer Watcher deployment', () {
    const supported = SpinalOrgan(
        kind: 'adapter',
        capabilities: ['board.app@1'],
        availableCapabilities: ['board.app@1']);
    const unavailable =
        SpinalOrgan(kind: 'adapter', capabilities: ['board.app@1']);
    expect(supportsDeployment(supported), isTrue);
    expect(DeploymentSession(client, snapshot, supported).kind, 'watcher');
    expect(supportsDeployment(unavailable), isFalse);
  });
  test('signed source pins release and digest, import never installs',
      () async {
    final name = (await session.sources()).single;
    final item = (await session.releases(name)).single;
    expect((await session.fetch(name, item)).id, 'demo-audio');
    expect(client.downloaded, 'demo-audio');
    final imported = await session.importBytes(utf8.encode(jsonEncode(
        {'format': 'spinal-app-v1', 'id': 'demo-audio', 'metadata': release})));
    expect(imported.slot, 'spectrum');
    await expectLater(
        session.importBytes(List.filled(DeploymentSession.maxBytes + 1, 0)),
        throwsA(isA<DeploymentError>()));
    expect(client.writes, 0);
    expect(client.tools.where((name) => name == 'app_library_import'),
        hasLength(1));
  });
  test(
      'stale instance, incomplete slots, child lock and same version block installation',
      () async {
    final item = (await session.library()).single;
    for (final state in [
      {'child_locked': true},
      {'inventory_complete': false},
      {'organ_id': 'other'}
    ]) {
      client.flags
        ..clear()
        ..addAll(state);
      await expectLater(session.prepare(item), throwsA(isA<DeploymentError>()));
    }
    client.flags.clear();
    client.apps['spectrum'] = 4;
    expect((await session.report()).conflict(item), '已安装');
    await expectLater(session.prepare(item), throwsA(isA<DeploymentError>()));
    client.apps.clear();
    client.reviewTarget = 'other';
    await expectLater(session.prepare(item), throwsA(isA<DeploymentError>()));
    expect(client.writes, 0);
  });
  for (final failure in ['lost', 'wrong', 'missing-version']) {
    test('$failure cannot confirm installation or replay a write', () async {
      final plan = await session.prepare((await session.library()).single);
      client.disconnect = failure == 'lost';
      client.wrongReceipt = failure == 'wrong';
      client.omitVersion = failure == 'missing-version';
      final receipt = await session.install(plan);
      expect(receipt.verified, isFalse);
      expect(receipt.board!.versions.containsKey('spectrum'), isTrue);
      expect(client.tools.last, 'board_app_report');
      expect(() => session.install(plan), throwsA(isA<DeploymentError>()));
      expect(client.writes, 1);
    });
  }
  testWidgets('narrow inspector requires review, then readback, start and stop',
      (t) async {
    final changes = <bool>[];
    await t.pumpWidget(CupertinoApp(
        home: Center(
            child: SizedBox(
                width: 240,
                child: SingleChildScrollView(
                    child: DeploymentPanel(
                        client: client,
                        snapshot: snapshot,
                        organ: target,
                        accent: const Color(0xff00ff99),
                        onBusy: changes.add,
                        requestedItemId: 'demo-audio'))))));
    Future<void> tap(String text) async {
      final widget = find.text(text);
      await t.ensureVisible(widget);
      await t.tap(widget);
      await t.pumpAndSettle();
      expect(t.takeException(), isNull);
    }

    await tap('读取槽位与发布包');
    await tap('节拍器 · 4');
    expect(find.textContaining('将覆盖 触摸鼠标'), findsOneWidget);
    expect(client.writes, 0);
    await tap('取消');
    expect(client.writes, 0);
    await tap('节拍器 · 4');
    await tap('确认替换');
    expect(find.textContaining('已安装 · 板端已回读'), findsOneWidget);
    expect(find.text('已安装'), findsOneWidget);
    expect(client.tools.last, 'board_app_report');
    await tap('启动');
    expect(client.active, 'spectrum');
    await tap('停止');
    expect(client.active, isNull);
    expect(changes, [true, false, true, false, true, false]);
    expect(client.writes, 3);
  });
}
