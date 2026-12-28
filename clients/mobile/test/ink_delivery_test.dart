import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:body_mobile/compiler/ee05_compiler.dart';
import 'package:body_mobile/desktop/deployment_protocol.dart';
import 'package:body_mobile/desktop/ink_delivery.dart';
import 'package:body_mobile/desktop/ink_deploy_panel.dart';
import 'package:body_mobile/desktop/local_spinal.dart';
import 'package:crypto/crypto.dart';
// ignore: deprecated_member_use
import 'package:flutter/cupertino.dart';
import 'package:flutter_test/flutter_test.dart';

const _panel = SpinalOrgan(
    id: 'ink', kind: 'ee05', hostId: 'bridge', state: 'ready', name: '画屏');
const _map = SpinalSnapshot(profile: 'fixture', port: 12345, organs: [
  _panel,
  SpinalOrgan(id: 'off', kind: 'ee05', name: '离线屏'),
  SpinalOrgan(id: 'other', kind: 'lcd147', name: '彩屏', state: 'ready')
]);
final _draft = InkProgram.compile(InkProgram.example).elf();
final _public = List<int>.filled(91, 42);
final _fp = sha256.convert(_public).toString();
final _other = sha256.convert([17]).toString();

/// Exercise the production compiler, review, import, tool argument validator
/// and panel. Only the signing subprocess and MCP transport are substituted.
class _Fixture extends LocalSpinal {
  _Fixture([this.mode = 'owner']);
  final String mode;
  final events = <String>[];
  final lock = <bool>[];
  final signals = <(String, bool, bool)>[];
  final slots = <String, int>{
    'calendar': 4,
    'today': 7,
    'wallpaper': 8,
    'reader': 10
  };
  late final state = <String, dynamic>{
    'organ_id': _panel.id,
    'hardware_id': '02005e000001',
    'firmware': 'v1',
    'boot_id': 42,
    'generation': 0xfffffffe,
    'active_app': 'calendar',
    'slots': slots,
    'owned': mode != 'bind',
    'publisher_epoch': 2,
    'publisher_fingerprint': switch (mode) {
      'bind' => null,
      'guest' => _other,
      _ => _fp
    }
  };
  late final delivery = InkDelivery(this, _map, _panel, _draft, signer: sign);
  late Map bundle;
  late Map confirmed;
  final modifiedBundle = <String, dynamic>{},
      libraryEntry = <String, dynamic>{};
  final badObservation = <String, dynamic>{}, badResponse = <String, dynamic>{};
  final readback = <String, dynamic>{};
  bool lost = false, offline = false;
  Completer<void>? pending;
  int get writes => events.where((e) => e == 'ee05_ink_install').length;

  Future<Map> sign(Map<String, dynamic> request) async {
    final op = request['op'];
    events.add(op);
    final fields = {
      'profile_id': _map.profile,
      'port': _map.port,
      'hardware_id': state['hardware_id'],
      'op': op
    };
    if (op == 'identity') {
      expect(request, fields);
      return {'fingerprint': _fp};
    }
    expect(op, 'sign');
    expect(request, {
      ...fields,
      'fingerprint': _fp,
      'app': request['app'],
      'firmware': 'v1',
      'release': request['release'],
      'elf': base64Encode(_draft)
    });
    bundle = {
      'format': 'spinal-app-v1',
      'id': 'fixture-art',
      'elf': request['elf'],
      'publisher': base64Encode(_public),
      'signature': 'test',
      'manifest': 'test',
      'metadata': {
        'kind': 'ee05',
        'app': request['app'],
        'release': request['release'],
        'firmware': 'v1',
        'name': '画稿'
      },
      ...modifiedBundle
    };
    return {'bundle': bundle};
  }

  @override
  Future<Map> tool(
      SpinalSnapshot snapshot, String tool, Map<String, dynamic> args,
      {SpinalOrgan? organ}) async {
    validateTool(tool, args, organ);
    events.add(tool);
    expect(snapshot, _map);
    if (tool.startsWith('ee05_')) expect(organ, _panel);
    switch (tool) {
      case 'ee05_ink_plan':
        if (writes == 0) return state;
        if (offline) throw const FormatException('no connection');
        return readback;
      case 'app_library_import':
        expect(args, {'bundle': bundle});
        return {'result': 'imported', 'id': bundle['id']};
      case 'app_library_list':
        return {
          'apps': [
            {
              'id': bundle['id'],
              ...bundle['metadata'] as Map,
              'publisher_fingerprint': _fp,
              ...libraryEntry
            }
          ]
        };
      case 'ee05_ink_install':
        final meta = bundle['metadata'] as Map;
        final slot = meta['app'], release = meta['release'];
        confirmed = args['confirmation'];
        expect(confirmed, {
          'item_id': bundle['id'],
          'mode': mode,
          'fingerprint': _fp,
          'plan': state,
          'sha256': sha256.convert(_draft).toString(),
          'slot': slot,
          'release': release,
          'run': true,
        });
        final changes = 2 +
            (state['active_app'] == null ? 0 : 1) +
            (mode == 'bind' ? 1 : 0);
        final observed = {
          ...state,
          'owned': true,
          'publisher_fingerprint': mode == 'guest' ? _other : _fp,
          'publisher_epoch': mode == 'bind' ? 3 : 2,
          'generation': (state['generation'] + changes) & 0xffffffff,
          'slots': {...slots, slot: release},
          'active_app': slot
        };
        final updates = Map.of(readback);
        readback.addAll({...observed, ...updates});
        if (pending != null) await pending!.future;
        if (lost) throw TimeoutException('receipt lost');
        return {
          'organ_id': _panel.id,
          'mode': mode,
          'result': 'applied',
          'release': release,
          'app': slot,
          'sha256': confirmed['sha256'],
          'observed': {...observed, ...badObservation},
          ...badResponse
        };
    }
    fail(tool);
  }

  Widget view({Uint8List? elf, SpinalSnapshot? snapshot = _map}) =>
      CupertinoApp(
          home: Center(
              child: SizedBox(
                  width: 236,
                  height: 402,
                  child: SingleChildScrollView(
                    child: InkDeployPanel(
                        snapshot: snapshot,
                        client: this,
                        elf: elf ?? _draft,
                        accent: const Color(0xff44ffff),
                        signer: sign,
                        onBusy: lock.add,
                        onSignal: (s, r, f) => signals.add((s, r, f))),
                  ))));
}

Future<void> _tap(WidgetTester t, String label) async {
  await t.ensureVisible(find.text(label));
  await t.tap(find.text(label));
  await t.pumpAndSettle();
  expect(t.takeException(), isNull);
}

void main() {
  final rejected = isA<DeploymentError>();
  testWidgets(
      'full slots require an explicit choice, same owner signs and runs without a second gate',
      (t) async {
    final f = _Fixture();
    await t.pumpWidget(f.view());
    expect(find.textContaining('部署到'), findsOneWidget);
    await _tap(t, '部署到 画屏');
    expect(f.events, ['ee05_ink_plan', 'identity']);
    expect(find.textContaining('同主'), findsOneWidget);
    expect(find.textContaining('都已占用'), findsOneWidget);
    expect(find.text('部署并运行'), findsNothing);
    expect(find.textContaining('长按'), findsNothing);
    expect(find.textContaining('壁纸'), findsNothing);
    await _tap(t, '今日大字日历槽 · 7');
    expect(find.textContaining('将先停止月历'), findsOneWidget);
    expect(find.textContaining('将覆盖今日大字日历'), findsOneWidget);
    expect(find.textContaining('画稿版本 8'), findsOneWidget);
    expect(f.events, ['ee05_ink_plan', 'identity']);
    await _tap(t, '部署并运行');
    expect(f.events, [
      'ee05_ink_plan',
      'identity',
      'sign',
      'app_library_import',
      'app_library_list',
      'ee05_ink_install'
    ]);
    expect(f.lock, [true, false]);
    expect(f.confirmed['slot'], 'today');
    expect(f.confirmed['release'], 8);
    expect(f.signals.last.$2, isTrue);
    expect(f.signals.last.$3, isFalse);
    expect(find.textContaining('画稿正在运行'), findsOneWidget);
  });

  for (final mode in ['bind', 'guest']) {
    testWidgets(
        '$mode shows physical approval, selects only an empty slot and sends once',
        (t) async {
      final f = _Fixture(mode)..pending = Completer<void>();
      f.slots.remove('today');
      await t.pumpWidget(f.view());
      await _tap(t, '部署到 画屏');
      expect(find.textContaining(_fp.substring(0, 8).toUpperCase()),
          findsOneWidget);
      expect(find.textContaining(mode == 'bind' ? '首次认主' : '原主人不变'),
          findsOneWidget);
      expect(find.textContaining('将覆盖'), findsNothing);
      final button = find.text(mode == 'bind' ? '认主、部署并运行' : '申请单次安装并运行');
      await t.ensureVisible(button);
      await t.tap(button);
      await t.pump();
      expect(find.textContaining('60 秒内'), findsOneWidget);
      expect(button, findsNothing);
      expect(f.lock, [true]);
      expect(f.writes, 1);
      expect(f.confirmed['slot'], 'today');
      expect(f.confirmed['release'], greaterThan(0));
      f.pending!.complete();
      await t.pumpAndSettle();
      expect(f.lock, [true, false]);
      expect(f.writes, 1);
      expect(find.textContaining('已核对板端'), findsOneWidget);
    });
  }

  testWidgets(
      'a changed draft, changed route, or offline target cancels the review',
      (t) async {
    final f = _Fixture();
    await t.pumpWidget(f.view());
    await _tap(t, '部署到 画屏');
    await _tap(t, '月历槽 · 4');
    expect(find.text('部署并运行'), findsOneWidget);
    final other = InkProgram.compile('paper black').elf();
    await t.pumpWidget(f.view(elf: other));
    expect(find.text('部署并运行'), findsNothing);
    await _tap(t, '部署到 画屏');
    await t.pumpWidget(f.view(
        elf: other,
        snapshot:
            const SpinalSnapshot(profile: 'fixture', port: 12345, organs: [
          SpinalOrgan(
              id: 'ink',
              kind: 'ee05',
              hostId: 'new',
              name: '另一个宿主',
              state: 'ready')
        ])));
    expect(find.text('部署到 另一个宿主'), findsOneWidget);
    await t.pumpWidget(f.view(elf: other, snapshot: null));
    expect(find.textContaining('连接一台'), findsOneWidget);
    expect(f.writes, 0);
  });

  testWidgets(
      'a lost reply locks out another submission and makes one read only',
      (t) async {
    final f = _Fixture()..lost = true;
    await t.pumpWidget(f.view());
    await _tap(t, '部署到 画屏');
    await _tap(t, '月历槽 · 4');
    await _tap(t, '部署并运行');
    expect(f.lock, [true, false]);
    expect(f.signals.last.$3, isTrue);
    expect(find.textContaining('请勿重复写入'), findsOneWidget);
    expect(find.text('部署并运行'), findsNothing);
    expect(f.events.sublist(f.events.length - 2),
        ['ee05_ink_install', 'ee05_ink_plan']);
    expect(f.writes, 1);
  });

  test(
      'mismatched or incomplete board identity is rejected before contacting the signer',
      () async {
    for (final change in [
      {'hardware_id': 'bad'},
      {'organ_id': 'different'},
      {'publisher_epoch': 65536},
      {'generation': -1},
      {'owned': true, 'publisher_fingerprint': null},
      {'active_app': 'unknown'},
      {
        'slots': {'calendar': 1.0}
      }
    ]) {
      final f = _Fixture();
      f.state.addAll(change);
      await expectLater(f.delivery.review(), throwsA(rejected));
      expect(f.events, ['ee05_ink_plan']);
    }
    final unclaimed = _Fixture('bind');
    unclaimed.state.remove('publisher_fingerprint');
    await expectLater(unclaimed.delivery.review(), throwsA(rejected));
  });

  test(
      'signer substitution, library race and unsupported slot fail before writing',
      () async {
    for (final f in [
      _Fixture()
        ..modifiedBundle['elf'] =
            base64Encode(InkProgram.compile('paper black').elf()),
      _Fixture()..modifiedBundle['publisher'] = base64Encode([1]),
      _Fixture()..libraryEntry['publisher_fingerprint'] = _other,
      _Fixture()..libraryEntry['release'] = 99
    ]) {
      final r = await f.delivery.review();
      await expectLater(
          f.delivery.install(r, 'today', 8, (_) {}), throwsA(rejected));
      expect(f.writes, 0);
    }
    final f = _Fixture(), other = _Fixture();
    final r = await f.delivery.review();
    await expectLater(
        f.delivery.install(r, 'reader', 11, (_) {}), throwsA(rejected));
    await expectLater(
        f.delivery.install(r, 'today', 7, (_) {}), throwsA(rejected));
    await expectLater(
        other.delivery.install(r, 'today', 8, (_) {}), throwsA(rejected));
    expect(f.events, ['ee05_ink_plan', 'identity']);
    expect(other.events, isEmpty);
  });

  test(
      'wrong owner, changed firmware, inconsistent ACK or missing reply cannot succeed or auto-retry',
      () async {
    for (final f in [
      _Fixture()..badObservation['generation'] = 0xfffffffe,
      _Fixture()..badObservation['generation'] = null,
      _Fixture()..badObservation['boot_id'] = 42.0,
      _Fixture()..badObservation['hardware_id'] = '02005e000002',
      _Fixture()..badObservation['firmware'] = 'other',
      _Fixture()..badObservation['active_app'] = 'calendar',
      _Fixture()
        ..badObservation['slots'] = {
          'calendar': 4,
          'today': 8.0,
          'wallpaper': 8,
          'reader': 10
        },
      _Fixture()..badResponse['sha256'] = _other,
      _Fixture()..badResponse['mode'] = 'guest',
      _Fixture('bind')..badObservation['publisher_epoch'] = 2,
      _Fixture('guest')..badObservation['publisher_fingerprint'] = _fp,
      _Fixture()
        ..lost = true
        ..offline = true,
      _Fixture('bind')
        ..lost = true
        ..readback['active_app'] = null,
    ]) {
      final r = await f.delivery.review();
      final progress = <String>[];
      await expectLater(
          f.delivery.install(r, 'today', 8, progress.add), throwsA(rejected));
      expect(f.events.last, 'ee05_ink_plan');
      expect(progress.last, contains('读取板端状态'));
      await expectLater(
          f.delivery.install(r, 'today', 8, progress.add), throwsA(rejected));
      expect(f.writes, 1);
      expect(f.events.where((e) => e == 'sign'), hasLength(1));
      expect(f.events.where((e) => e == 'ee05_ink_plan'), hasLength(2));
    }
  });
}
