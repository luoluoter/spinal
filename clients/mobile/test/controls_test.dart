import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';
import 'dart:ui' as ui;

// ignore: deprecated_member_use
import 'package:flutter/cupertino.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:body_mobile/desktop/controls.dart';
import 'package:body_mobile/desktop/controls_labels.dart';
import 'package:body_mobile/desktop/controls_media.dart';
import 'package:body_mobile/desktop/controls_receipt.dart';
import 'package:body_mobile/desktop/local_spinal.dart';
import 'package:body_mobile/phone/mobile_media.dart';

const target = 'example-device';
const job = '00000000-0000-4000-8000-000000000001';
const display =
    SpinalOrgan(id: target, name: '测试屏幕', kind: 'lcd147', state: 'ready');
SpinalOrgan adapter(String id, Map specs) => SpinalOrgan(
        id: target,
        name: '测试器官',
        kind: 'adapter',
        state: 'ready',
        capabilities: [
          id
        ],
        availableCapabilities: [
          id
        ],
        schemas: {
          id: {
            'type': 'object',
            'properties': specs,
            'required': specs.keys.toList()
          }
        });

Map response(String id, Map output, {bool submitted = false}) => {
      'organ_id': target,
      'request_id': 'sample',
      'capability': id,
      'output': output,
      'execution': {
        'organ_id': target,
        'operation': id,
        'request_id': 'sample',
        'stage': submitted ? 'submitted' : 'responded'
      },
    };

Widget pane(SpinalOrgan device,
        Future<Map> Function(String, Map<String, dynamic>) call,
        {Map? plan,
        void Function(bool)? onResult,
        Future<Uint8List?> Function(String, String) pick =
            chooseControlFile}) =>
    CupertinoApp(
        home: Center(
            child: SizedBox(
                width: 244,
                child: SingleChildScrollView(
                    child: OrganControls(
                        organ: device,
                        pickFile: pick,
                        plan: plan,
                        call: (tool, args) {
                          validateTool(tool, args, device);
                          return call(tool, args);
                        },
                        accent: const Color(0xff80ffee),
                        onResult: (_, ok) => onResult?.call(ok))))));

Future<Uint8List> samplePng(int width, int height) async {
  final rec = ui.PictureRecorder();
  ui.Canvas(rec).drawColor(const ui.Color(0xff2200ff), ui.BlendMode.src);
  final pic = rec.endRecording();
  final raw = await pic.toImage(16, 9);
  final png = await panelImage(raw, width, height);
  raw.dispose();
  pic.dispose();
  return png;
}

void main() {
  test('Pi and controls discover exactly the same native actions', () {
    for (final row in const {
      'ee05': ['ee05_status', 'ee05_display'],
      'lcd147': ['lcd147_imu', 'lcd147_display'],
      'sticky': ['sticky_status'],
      'recamera': ['camera_snapshot', 'recamera_inference'],
      'xiao-cam': ['camera_snapshot'],
      'adapter': <String>[],
    }.entries) {
      final connected = SpinalOrgan(id: target, state: 'ready', kind: row.key);
      expect(controlActions(connected), row.value);
      expect(controlActions(SpinalOrgan(id: target, kind: row.key)), isEmpty);
      for (final action in row.value) {
        expect(controlTitle(action), isNot(action));
      }
    }
    final unsafe = adapter('firmware.apply@1', {});
    expect(controlActions(unsafe), isEmpty);
  });
  testWidgets(
      'native Pi plan is review-only, bound to target and a user-selected file',
      (t) async {
    final requests = <Map>[];
    Future<Map> capture(String tool, Map<String, dynamic> args) async {
      requests.add(args);
      return {};
    }

    await t.pumpWidget(pane(display, capture, plan: {
      'organ_id': 'another-device',
      'capability': 'lcd147_imu',
      'arguments': {}
    }));
    expect(find.textContaining('不匹配'), findsOneWidget);
    await t.pumpWidget(pane(display, capture, plan: {
      'organ_id': target,
      'capability': 'lcd147_display',
      'arguments': {'image_base64': 'untrusted', 'organ_id': 'another-device'}
    }));
    expect(find.textContaining('Pi 建议'), findsOneWidget);
    expect(requests, isEmpty);
    await t.tap(find.text('发送图片'));
    await t.pumpAndSettle();
    expect(find.textContaining('请先选择图片'), findsOneWidget);
    expect(requests, isEmpty);
    await t.pumpWidget(pane(display, capture, plan: {
      'capability': 'lcd147_imu',
      'arguments': {
        'organ_id': 'another-device',
        'max_age_ms': 42,
        'operation': 'reset'
      }
    }));
    expect(requests, isEmpty);
    await t.tap(find.text('读取姿态'));
    await t.pumpAndSettle();
    expect(requests.single, {'organ_id': target, 'max_age_ms': 0});
  });

  testWidgets(
      'Pi can prefill known parameters but cannot send or bypass schema',
      (t) async {
    const id = 'audio.volume@1';
    final device = adapter(id, {
      'percent': {'type': 'integer', 'minimum': 0, 'maximum': 100}
    });
    final requests = <Map>[];
    await t.pumpWidget(pane(device, (tool, args) async {
      expect(tool, 'invoke_capability');
      requests.add(args);
      return response(id, {'applied': true});
    }, plan: {
      'capability': id,
      'arguments': {'percent': 120, 'untrusted': 'ignored'}
    }));
    expect(find.text('120'), findsOneWidget);
    await t.tap(find.text('调节音量'));
    await t.pumpAndSettle();
    expect(requests, isEmpty);
    expect(find.textContaining('需要 0 至 100'), findsOneWidget);
    await t.enterText(find.byType(CupertinoTextField), '45');
    await t.tap(find.text('调节音量'));
    await t.pumpAndSettle();
    expect(requests.single, {
      'organ_id': target,
      'capability': id,
      'arguments': {'percent': 45}
    });
    expect(find.textContaining('已应用'), findsOneWidget);
  });
  testWidgets(
      'unavailable and privileged tools stay outside the control palette',
      (t) async {
    for (final id in [
      'board.app@1',
      'firmware.apply@1',
      'wifi.configure@1',
      'usb.debug@1'
    ]) {
      expect(controlLabels.containsKey(id), isFalse);
      await t.pumpWidget(
          pane(adapter(id, {}), (_, __) async => fail('must not call'), plan: {
        'capability': id,
        'arguments': {'operation': 'install'}
      }));
      expect(find.text('器官操作'), findsNothing);
    }
    await t.pumpWidget(pane(const SpinalOrgan(id: target, kind: 'lcd147'),
        (_, __) async => fail('offline')));
    expect(find.text('读取姿态'), findsNothing);
  });
  testWidgets(
      'playback reuses the Android test tone, ignores agent media and debounces',
      (t) async {
    const id = 'audio.play@1';
    final device = adapter(id, {
      'wav_base64': {'type': 'string', 'maxLength': 22000}
    });
    final calls = <Map>[], reports = <bool>[];
    final completer = Completer<Map>();
    await t.pumpWidget(pane(device, (tool, args) async {
      calls.add(args);
      return completer.future;
    }, plan: {
      'capability': id,
      'arguments': {'wav_base64': 'untrusted'}
    }, onResult: reports.add));
    expect(calls, isEmpty);
    await t.tap(find.text('扬声器播放'));
    await t.tap(find.text('扬声器播放'));
    await t.pump();
    expect(calls.single['arguments']['wav_base64'], MobileMedia.testTone());
    completer.complete(response(id, {'played_ms': 500}));
    await t.pumpAndSettle();
    expect(reports, [true]);
    expect(find.textContaining('500 毫秒'), findsOneWidget);
  });
  testWidgets('a malformed or stale reply is neither confirmation nor a retry',
      (t) async {
    const id = 'watcher.status@1';
    int calls = 0;
    final reports = <bool>[];
    await t.pumpWidget(pane(adapter(id, {}), (_, __) async {
      calls++;
      return {
        ...response(id, {'online': true, 'mac': 'private'}),
        'organ_id': 'wrong'
      };
    }, onResult: reports.add));
    await t.tap(find.text('读取 Watcher 状态'));
    await t.pump(const Duration(seconds: 60));
    await t.pumpAndSettle();
    expect(calls, 1);
    expect(reports, [false]);
    expect(find.textContaining('未自动重发'), findsOneWidget);
    expect(find.textContaining('private'), findsNothing);
  });
  testWidgets('a completed preview does not leak to a different selected organ',
      (t) async {
    const id = 'watcher.status@1';
    final completer = Completer<Map>();
    final reports = <bool>[];
    await t.pumpWidget(pane(adapter(id, {}), (_, __) => completer.future,
        onResult: reports.add));
    await t.tap(find.text('读取 Watcher 状态'));
    await t.pumpWidget(pane(display, (_, __) async => fail('wrong organ')));
    completer.complete(response(id, {'online': true, 'version': '1.5.2'}));
    await t.pumpAndSettle();
    expect(reports, isEmpty);
    expect(find.textContaining('1.5.2'), findsNothing);
  });
  testWidgets(
      'asynchronous job queries the same id, never resubmits after an interrupted poll',
      (t) async {
    const id = 'image.generate@1';
    final device = adapter(id, {
      'prompt': {'type': 'string'},
      'seed': {'type': 'integer'}
    });
    final calls = <String>[], reports = <bool>[];
    await t.pumpWidget(pane(device, (tool, args) async {
      calls.add(tool);
      if (tool == 'invoke_capability')
        return response(id, {'job_id': job}, submitted: true);
      expect(args, {'job_id': job, 'organ_id': target});
      if (calls.length == 2)
        throw const FormatException('example private error');
      return {
        'organ_id': target,
        'capability': id,
        'job_id': job,
        'state': 'failed'
      };
    }, plan: {
      'capability': id,
      'arguments': {'prompt': '一只猫', 'seed': 7}
    }, onResult: reports.add));
    await t.tap(find.text('生成图片'));
    await t.pumpAndSettle();
    expect(reports, isEmpty);
    expect(find.textContaining('任务已提交'), findsOneWidget);
    await t.pump(const Duration(seconds: 3));
    await t.pumpAndSettle();
    expect(find.textContaining('进度未确认'), findsOneWidget);
    expect(find.textContaining('private'), findsNothing);
    await t.tap(find.text('查询进度'));
    await t.pumpAndSettle();
    expect(calls, ['invoke_capability', 'capability_job', 'capability_job']);
    expect(reports, isNot(contains(true)));
    expect(find.textContaining('任务失败'), findsOneWidget);
  });
  test('display acknowledgement and tickets require actual completion', () {
    const status = {
      'refresh': 'complete',
      'online': true,
      'ticket': 22,
      'matches_ticket': true
    };
    final request = parseControlReceipt(
        'ee05_display', target, {'ticket': 22, 'refresh': 'refreshing'});
    expect(request.ticket, 22);
    expect(request.pending, isTrue);
    expect(
        parseControlReceipt('ee05_display', target, status, ticket: 22).pending,
        isFalse);
    expect(
        () => parseControlReceipt('ee05_display', target, status, ticket: 10),
        throwsFormatException);
    expect(
        () => parseControlReceipt(
            'lcd147_display', target, {'display': 'queued'}),
        throwsFormatException);
    expect(
        parseControlReceipt(
            'lcd147_display', target, {'display': 'acknowledged'}).failed,
        isFalse);
  });
  testWidgets('LCD dispatch asks for fresh IMU readings and shows axes',
      (t) async {
    final requests = <Map>[];
    await t.pumpWidget(pane(display, (tool, args) async {
      expect(tool, 'lcd147_imu');
      requests.add(args);
      return {
        'organ_id': target,
        'samples': List.filled(3, {
          'acc_mg': [1, 2, 3],
          'gyro_protocol_values': [5, 6, 7]
        })
      };
    }));
    await t.tap(find.text('读取姿态'));
    await t.pumpAndSettle();
    expect(requests, isEmpty);
    await t.tap(find.text('读取姿态'));
    await t.pumpAndSettle();
    expect(requests.single, {'organ_id': target, 'max_age_ms': 0});
    expect(find.textContaining('1 / 2 / 3'), findsOneWidget);
  });
  testWidgets('PNG conversion and image display require a decoded frame',
      (t) async {
    late final Completer<bool> done;
    final frame = await t.runAsync(() => samplePng(320, 172));
    await t.pumpWidget(
        pane(const SpinalOrgan(id: target, kind: 'xiao-cam', state: 'ready'),
            (tool, args) async {
      expect(tool, 'camera_snapshot');
      expect(args, {'organ_id': target, 'max_age_ms': 0});
      return {'image_base64': base64Encode(frame!)};
    }, onResult: (ok) => done.complete(ok)));
    final ok = await t.runAsync(() async {
      done = Completer<bool>();
      await t.tap(find.text('拍照'));
      return done.future.timeout(const Duration(seconds: 4));
    });
    expect(ok, isTrue);
    await t.pumpAndSettle();
    expect(t.widget<RawImage>(find.byType(RawImage)).image!.width, 320);
    expect(t.takeException(), isNull);
  });

  testWidgets('EE05 waits for file review, polls only the original ticket',
      (t) async {
    const board =
        SpinalOrgan(id: target, kind: 'ee05', name: '测试纸屏', state: 'ready');
    final calls = <String>[], reports = <bool>[];
    final png = await t.runAsync(() => samplePng(800, 480));
    await t.pumpWidget(pane(board, (tool, args) async {
      calls.add(tool);
      if (tool == 'ee05_display') {
        expect(args['image_base64'], base64Encode(png!));
        return {'ticket': 102, 'refresh': 'queued'};
      }
      expect(args, {'organ_id': target, 'expected_ticket': 102});
      return {
        'ticket': 102,
        'refresh': 'complete',
        'online': true,
        'matches_ticket': true
      };
    }, pick: (field, action) async {
      expect(field, 'image_base64');
      expect(action, 'ee05_display');
      return png;
    }, onResult: reports.add));
    await t.tap(find.text('发送图片'));
    await t.pumpAndSettle();
    await t.tap(find.text('发送图片'));
    await t.pumpAndSettle();
    expect(find.textContaining('请先选择图片'), findsOneWidget);
    final pick = t
        .widget<CupertinoButton>(find.ancestor(
            of: find.text('选择图片'), matching: find.byType(CupertinoButton)))
        .onPressed!;
    await t.runAsync(() async => await (pick as dynamic)());
    await t.pumpAndSettle();
    expect(t.widget<RawImage>(find.byType(RawImage)).image!.width, 800);
    expect(calls, isEmpty);
    await t.tap(find.text('发送图片'));
    await t.pumpAndSettle();
    expect(calls, ['ee05_display']);
    expect(reports, isEmpty);
    expect(find.textContaining('等待刷新确认'), findsOneWidget);
    await t.pump(const Duration(seconds: 3));
    await t.pumpAndSettle();
    expect(find.textContaining('刷新完成'), findsOneWidget);
    expect(calls, ['ee05_display', 'ee05_status']);
    expect(reports, [true]);
  });
}
