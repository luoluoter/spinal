import 'dart:async';
import 'dart:convert';

import 'package:body_mobile/compiler/ee05_compiler.dart';
import 'package:body_mobile/compiler/lcd147_compiler.dart';
import 'package:body_mobile/desktop/controls.dart';
import 'package:body_mobile/desktop/local_spinal.dart';
import 'package:body_mobile/desktop/pi_drawing.dart';
import 'package:body_mobile/desktop/pi_panel.dart';
import 'package:body_mobile/desktop/pi_settings.dart';
import 'package:body_mobile/models/ink_agent.dart';
// ignore: deprecated_member_use
import 'package:flutter/cupertino.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

const _screen = SpinalOrgan(
    id: 'private-panel',
    name: 'private-screen',
    hostId: 'private-relay',
    kind: 'ee05',
    state: 'ready');
const _mic = SpinalOrgan(
    id: 'private-mic',
    name: 'private-name',
    kind: 'private-adapter',
    state: 'ready',
    availableCapabilities: [
      'audio.record@1',
      'private.admin@1'
    ],
    schemas: {
      'private.admin@1': {},
      'audio.record@1': {
        'description': 'private-description',
        'required': ['duration_ms', 'private-key'],
        'properties': {
          'duration_ms': {
            'type': 'integer',
            'minimum': 100,
            'maximum': 2000,
            'description': 'private-description',
            'examples': ['private-example'],
            'default': 'private-default'
          },
          'private-key': {'type': 'string'},
          'image_base64': {'type': 'string'}
        }
      },
    });
const _snapshot =
    SpinalSnapshot(profile: 'private-profile', port: 12345, organs: [
  _screen,
  SpinalOrgan(id: 'private-offline', kind: 'ee05'),
  SpinalOrgan(id: 'private-unsupported', state: 'ready'),
  _mic,
  SpinalOrgan(id: 'private-lcd', kind: 'lcd147', state: 'ready')
], personalApps: [
  SpinalProject(id: 'private-project', name: 'private-title')
]);
const _package = {
  'kind': 'ee05',
  'id': 'private-install',
  'app': 'calendar',
  'release': 5,
  'name': 'private-calendar'
};
final _rows = [
  _package,
  {..._package, 'name': false},
  {..._package, 'trust_state': 'unsigned'},
  {..._package, 'kind': 'sticky'},
  {
    ..._package,
    'kind': 'lcd147',
    'app': 'private-slot',
    'id': 'private-lcd-app'
  },
];
const _record = {
  'action': 'invoke',
  'organ_id': 'adapter-2',
  'capability': 'audio.record@1',
  'arguments': {'duration_ms': 850}
};
const _install = {'action': 'install', 'organ_id': 'ee05-1', 'item_id': 'pkg1'};

class _Catalog extends LocalSpinal {
  final calls = <String>[];
  bool available = true;

  @override
  Future<Map> tool(
      SpinalSnapshot snapshot, String tool, Map<String, dynamic> args,
      {SpinalOrgan? organ}) async {
    calls.add(tool);
    if (!available) throw const FormatException('目录暂不可读');
    return {'apps': _rows};
  }
}

typedef _Turn = ({
  String profile,
  String model,
  String prompt,
  String source,
  bool brain,
  bool lcd
});

class _Agent implements InkAgent {
  _Agent(this.history, this.reply);
  final List<_Turn> history;
  final FutureOr<String> reply;
  final result = Completer<String>();
  bool cancelled = false;

  @override
  Future<String> draw(String profile, String model, String prompt,
      String source, void Function(String) status,
      {bool brain = false, bool lcd = false}) {
    history.add((
      profile: profile,
      model: model,
      prompt: prompt,
      source: source,
      brain: brain,
      lcd: lcd
    ));
    status('模型处理中');
    Future.value(reply).then((s) {
      if (!result.isCompleted) result.complete(s);
    });
    return result.future;
  }

  @override
  void cancel() {
    cancelled = true;
    if (!result.isCompleted) result.completeError(const FormatException('已停止'));
  }
}

class _Harness {
  final session = PiSession();
  final client = _Catalog();
  final plans = <(SpinalOrgan, Map)>[];
  final history = <_Turn>[];
  final replies = <FutureOr<String>>[];
  final agents = <_Agent>[];
  bool moved = false;

  Future<void> show(WidgetTester t,
      {bool linked = true,
      bool connected = true,
      bool locked = false,
      PiDeploymentBuilder? deploymentBuilder}) async {
    SharedPreferences.setMockInitialValues({'mac.pi.profile': 'zai'});
    final messenger =
        TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
    messenger.setMockMethodCallHandler(inkModel, (c) async {
      if (c.method != 'status') fail('Unexpected model channel call');
      return linked ? 'fixture · model-test' : null;
    });
    addTearDown(() => messenger.setMockMethodCallHandler(inkModel, null));
    await t.pumpWidget(CupertinoApp(
        home: Center(
            child: SizedBox(
                width: 243,
                child: SingleChildScrollView(
                    child: PiPanel(
                  session: session,
                  locked: locked,
                  deploymentBuilder: deploymentBuilder,
                  client: client,
                  snapshot: connected ? _snapshot : null,
                  accent: const Color(0xff66ddff),
                  onPlan: (organ, plan) {
                    if (moved) throw const FormatException('器官已变化，请重新查看地图');
                    plans.add((organ, plan));
                  },
                  createAgent: () {
                    final a = _Agent(history, replies.removeAt(0));
                    agents.add(a);
                    return a;
                  },
                ))))));
    await t.pumpAndSettle();
  }
}

Future<void> _tap(WidgetTester t, String label) async {
  await t.ensureVisible(find.text(label));
  await t.tap(find.text(label));
  await t.pump();
  await t.pump(const Duration(milliseconds: 460));
  expect(t.takeException(), isNull);
}

void main() {
  test(
      'the per-turn model context strips local names, routes, untrusted package rows and sensitive schema fields',
      () {
    final d = PiDirectory(_snapshot, _rows);
    final source = d.context(true);
    final context = jsonDecode(source);
    expect(source, isNot(contains('private')));
    expect(context['ids'], ['ee05-1', 'adapter-2', 'lcd147-3']);
    expect(context['apps'], [
      {'id': 'pkg1', 'kind': 'ee05', 'release': 5, 'app': 'calendar'},
      {'id': 'pkg2', 'kind': 'lcd147', 'release': 5},
    ]);
    expect(context['self']['development'], ['lcd147.rgb565']);
    expect(
        context['capabilities'],
        contains(equals({
          'organ_id': 'adapter-2',
          'capability': 'audio.record@1',
          'schema': {
            'properties': {
              'duration_ms': {
                'type': 'integer',
                'minimum': 100,
                'maximum': 2000
              }
            },
            'required': ['duration_ms']
          }
        })));
    expect(
        jsonDecode(PiDirectory(null, _rows).context(false))['apps'], isEmpty);
    expect(
        () => PiDirectory(
            SpinalSnapshot(
                organs: List.generate(
                    500,
                    (i) => SpinalOrgan(
                        id: 'fixture-$i', kind: 'ee05', state: 'ready'))),
            []).context(false),
        throwsFormatException);
  });

  test(
      'resolve maps only compatible aliases and strips model approval, routing and unlisted actions',
      () {
    final d = PiDirectory(_snapshot, _rows);
    final (device, task) =
        d.resolve({..._record, 'force': true, 'endpoint': 'ignored'});
    expect(device, same(_mic));
    expect(task, {..._record, 'organ_id': _mic.id});
    final (_, filtered) = d.resolve({
      ..._record,
      'arguments': {
        'duration_ms': 850,
        'organ_id': 'hidden',
        'path': 'hidden',
        'image_base64': 'hidden'
      }
    });
    expect(filtered['arguments'], {'duration_ms': 850});
    final (_, nested) = d.resolve({
      ..._record,
      'arguments': {
        'duration_ms': {'nested': true}
      }
    });
    expect(nested['arguments'], isEmpty);
    final (_, native) = d.resolve({
      'action': 'invoke',
      'organ_id': 'ee05-1',
      'capability': 'ee05_display',
      'arguments': {'image_base64': 'hidden'}
    });
    expect(native['arguments'], isEmpty);
    final (board, install) = d.resolve({
      ..._install,
      'confirmation': {'approved': true}
    });
    expect(board, same(_screen));
    expect(install, {
      'action': 'install',
      'organ_id': _screen.id,
      'item_id': _package['id']
    });
    for (final p in [
      {..._record, 'organ_id': _mic.id},
      {..._record, 'arguments': null},
      {..._record, 'capability': 'private.admin@1'},
      {..._record, 'organ_id': 'ee05-1'},
      {..._install, 'item_id': _package['id']},
      {..._install, 'item_id': 'pkg2'},
      {..._install, 'organ_id': 'adapter-2'},
      {..._install, 'action': 'usb'}
    ]) {
      expect(() => d.resolve(p), throwsFormatException);
    }
  });

  testWidgets('a target disappearing after inventory is reported inline',
      (t) async {
    final h = _Harness();
    await h.show(t, linked: false);
    await _tap(t, '本机清单');
    h.moved = true;
    await _tap(t, 'ee05-1 · private-screen');
    expect(find.textContaining('器官已变化'), findsOneWidget);
    expect(h.plans, isEmpty);
    expect(h.client.calls, ['app_library_list']);
  });

  testWidgets(
      'without model credentials inventory opens local targets and never asks a model',
      (t) async {
    final h = _Harness();
    await h.show(t, linked: false);
    await _tap(t, '本机清单');
    expect(find.textContaining('可操作器官 3'), findsOneWidget);
    await _tap(t, 'ee05-1 · private-screen');
    expect(h.plans.single.$1, same(_screen));
    expect(h.plans.single.$2, {'action': 'open'});
    await _tap(t, '交给 Pi');
    expect(find.byType(PiSettings), findsOneWidget);
    await _tap(t, '返回 Pi');
    expect(h.agents, isEmpty);
    expect(h.client.calls, ['app_library_list']);
  });

  testWidgets(
      'a model turn reads only the catalog and produces a proposal, never a device operation',
      (t) async {
    final h = _Harness();
    await h.show(t);
    await _tap(t, '交给 Pi');
    expect(h.client.calls, isEmpty);
    await t.enterText(find.byType(CupertinoTextField), '读取录音能力');
    h.replies.addAll([
      jsonEncode(_record),
      jsonEncode(_install),
      jsonEncode({..._record, 'capability': 'private.admin@1'}),
      jsonEncode(_install),
      jsonEncode({'action': 'answer', 'text': '可在本机操作'})
    ]);
    await _tap(t, '交给 Pi');
    final call = h.history.single;
    expect(call.brain, isTrue);
    expect(call.profile, 'zai');
    expect(call.model, 'model-test');
    expect(call.prompt, '读取录音能力');
    expect(call.source, isNot(contains('private')));
    expect(h.plans.single.$2, {..._record, 'organ_id': _mic.id});
    await _tap(t, '交给 Pi');
    expect(h.plans.last.$2, {
      'action': 'install',
      'organ_id': _screen.id,
      'item_id': _package['id']
    });
    await _tap(t, '交给 Pi');
    expect(h.plans, hasLength(2));
    h.client.available = false;
    await _tap(t, '交给 Pi');
    expect(jsonDecode(h.history.last.source)['apps'], isEmpty);
    expect(h.plans, hasLength(2));
    await _tap(t, '交给 Pi');
    expect(find.text('可在本机操作'), findsOneWidget);
    expect(h.client.calls, List.filled(5, 'app_library_list'));
  });

  testWidgets(
      'native status plan preselects the control and only a user click issues it',
      (t) async {
    final h = _Harness();
    await h.show(t);
    await t.enterText(find.byType(CupertinoTextField), '查看屏幕状态');
    h.replies.add(jsonEncode({
      'action': 'invoke',
      'organ_id': 'ee05-1',
      'capability': 'ee05_status',
      'arguments': {'organ_id': 'other', 'expected_ticket': 3}
    }));
    await _tap(t, '交给 Pi');
    final (organ, plan) = h.plans.single;
    final calls = <(String, Map)>[];
    await t.pumpWidget(CupertinoApp(
        home: OrganControls(
            organ: organ,
            plan: plan,
            accent: const Color(0xff66ddff),
            call: (name, args) async {
              calls.add((name, args));
              return {'organ_id': organ.id, 'online': true};
            })));
    await t.pumpAndSettle();
    expect(find.textContaining('Pi 建议'), findsOneWidget);
    expect(calls, isEmpty);
    await _tap(t, '读取屏幕状态');
    expect(calls.single.$1, 'ee05_status');
    expect(calls.single.$2, {'organ_id': _screen.id});
    expect(find.textContaining('在线'), findsOneWidget);
  });

  testWidgets(
      'direct and planned artwork keep EE05 and LCD147 drafts separate without a service',
      (t) async {
    final h = _Harness();
    await h.show(t, connected: false);
    expect(find.text('本机清单'), findsNothing);
    await t.enterText(find.byType(CupertinoTextField), '设计时钟');
    h.replies.addAll([
      InkProgram.example,
      jsonEncode({'action': 'develop'}),
      LcdPanel.sample
    ]);
    await _tap(t, '生成画稿');
    expect(h.history.single.brain, isFalse);
    expect(h.history.single.lcd, isFalse);
    expect(find.textContaining('EE05  ·  ELF'), findsOneWidget);
    await _tap(t, 'LCD147 画稿');
    await _tap(t, '交给 Pi');
    expect(h.history[1].brain, isTrue);
    expect(h.history.last.lcd, isTrue);
    expect(h.history.last.source, LcdPanel.sample);
    expect(
        h.session.drafts, {false: InkProgram.example, true: LcdPanel.sample});
    expect(find.textContaining('LCD147  ·  ELF'), findsOneWidget);
    expect(h.plans, isEmpty);
    expect(h.client.calls, isEmpty);
  });

  testWidgets('cancel and dispose suppress late proposals and retain the draft',
      (t) async {
    final h = _Harness();
    final deferred = Completer<String>();
    h.replies.addAll([deferred.future, deferred.future]);
    h.session.drafts[false] = InkProgram.example;
    await h.show(t);
    await t.enterText(find.byType(CupertinoTextField), '查询电量');
    await _tap(t, '交给 Pi');
    expect(find.text('交给 Pi'), findsNothing);
    await _tap(t, '停止');
    expect(h.agents.single.cancelled, isTrue);
    await _tap(t, '交给 Pi');
    await t.pumpWidget(const SizedBox());
    deferred.complete(jsonEncode(_install));
    await t.pump();
    expect(h.agents.last.cancelled, isTrue);
    expect(h.session.drafts[false], InkProgram.example);
    expect(h.plans, isEmpty);
    expect(t.takeException(), isNull);
  });

  testWidgets(
      'Pi template edits and board changes invalidate stale deployments without a model',
      (t) async {
    final h = _Harness();
    var latest = '';
    await h.show(t, linked: false, deploymentBuilder: (source, elf) {
      latest = source;
      expect(elf, InkProgram.compile(source).elf());
      expect(() => elf[0] = 0, throwsUnsupportedError);
      return const Text('选择 EE05');
    });
    expect(find.text('选择 EE05'), findsNothing);
    await _tap(t, '从模板开始');
    expect(latest, InkProgram.example);
    expect(find.text('选择 EE05'), findsOneWidget);
    expect(find.text('导出 ELF'), findsNothing);
    expect(find.text('未签名 ELF'), findsNothing);
    await _tap(t, '导出副本');
    expect(find.text('未签名 ELF'), findsOneWidget);
    await _tap(t, '编辑画稿');
    final editor = find.byKey(const ValueKey('pi-source'));
    expect(t.widget<CupertinoTextField>(editor).controller!.text,
        InkProgram.example);
    await t.enterText(editor, 'paper blue');
    await t.pump();
    expect(find.textContaining('颜色为 black'), findsOneWidget);
    expect(find.text('选择 EE05'), findsNothing);
    expect(find.text('导出副本'), findsNothing);
    await t.enterText(editor, 'paper black');
    await t.pump();
    expect(latest, 'paper black');
    expect(h.session.drafts[false], 'paper black');
    expect(find.text('选择 EE05'), findsOneWidget);
    expect(find.text('未签名 ELF'), findsNothing);
    await _tap(t, '收起源码');
    await _tap(t, 'LCD147 画稿');
    await _tap(t, '从模板开始');
    expect(find.text('选择 EE05'), findsNothing);
    expect(h.session.drafts[true], LcdPanel.sample);
    await _tap(t, 'EE05 画稿');
    expect(latest, 'paper black');
    expect(h.client.calls, isEmpty);
    expect(h.agents, isEmpty);
  });

  testWidgets(
      'edited template becomes the next model input and the response is editable',
      (t) async {
    final h = _Harness();
    var latest = '';
    await h.show(t, deploymentBuilder: (draft, elf) {
      expect(elf, InkProgram.compile(draft).elf());
      latest = draft;
      return const Text('选择 EE05');
    });
    await t.enterText(find.byType(CupertinoTextField), '画一个方框');
    await _tap(t, '从模板开始');
    await _tap(t, '编辑画稿');
    final editor = find.byKey(const ValueKey('pi-source'));
    await t.enterText(editor, 'paper black');
    await t.pump();
    const answer = 'paper black\nrect 0 0 20 20 white';
    h.replies.add(answer);
    await _tap(t, '生成画稿');
    expect(h.history.single.source, 'paper black');
    expect(latest, answer);
    await _tap(t, '编辑画稿');
    expect(t.widget<CupertinoTextField>(editor).controller!.text, answer);
    await t.enterText(editor, 'paper white');
    await t.pump();
    expect(latest, 'paper white');
    expect(h.client.calls, isEmpty);
  });

  testWidgets(
      'deploy lock cancels pending generation and preserves the same board review',
      (t) async {
    final h = _Harness();
    final deferred = Completer<String>();
    h.replies.add(deferred.future);
    h.session.drafts[false] = 'paper black';
    Future<void> show(bool locked) => h.show(t,
        locked: locked,
        deploymentBuilder: (draft, elf) => Text('选择 EE05 · ' + draft));
    await show(false);
    await t.enterText(find.byType(CupertinoTextField), '调整画面');
    await _tap(t, '生成画稿');
    expect(find.textContaining('选择 EE05'), findsNothing);
    await show(true);
    expect(h.agents.single.cancelled, isTrue);
    deferred.complete('paper white');
    await t.pump();
    final entry = find.text('选择 EE05 · paper black');
    final element = t.element(entry);
    expect(
        t.widget<CupertinoTextField>(find.byType(CupertinoTextField)).enabled,
        isFalse);
    await _tap(t, '编辑画稿');
    expect(find.byKey(const ValueKey('pi-source')), findsNothing);
    await show(false);
    expect(t.element(entry), same(element));
    expect(h.session.drafts[false], 'paper black');
  });
}
