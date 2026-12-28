// ignore: deprecated_member_use
import 'package:flutter/cupertino.dart';
import 'package:flutter/gestures.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'package:body_mobile/desktop/desktop_home.dart';
import 'package:body_mobile/desktop/local_spinal.dart';
import 'package:body_mobile/map/neural_map.dart';

class _Fixture extends LocalSpinal {
  bool online = true;
  int visits = 0;
  @override
  Future<SpinalSnapshot> snapshot() async {
    visits++;
    if (!online) throw const FormatException('尚未登记');
    return const SpinalSnapshot(port: 12345, organs: [
      SpinalOrgan(
          name: 'EE05',
          id: 'ink',
          kind: 'ee05',
          state: 'ready',
          capabilities: ['paper.render'],
          availableCapabilities: ['paper.render']),
      SpinalOrgan(name: 'LCD147', id: 'panel', kind: 'lcd147'),
      SpinalOrgan(name: 'Cam', id: 'eye', kind: 'xiao-cam'),
      SpinalOrgan(
          name: 'Speech',
          id: 'ears',
          kind: 'adapter',
          capabilities: ['audio.play']),
      SpinalOrgan(name: 'Mac', id: 'other', kind: 'adapter'),
    ], officialApps: [
      SpinalProject(id: 'official:ee05-calendar', name: '月历')
    ], personalApps: [
      SpinalProject(id: 'personal:draft', name: '草稿')
    ]);
  }

  @override
  Future<List<SpinalActivity>> activity() async => [];
}

void main() {
  for (final size in [const Size(820, 580), const Size(1280, 820)]) {
    testWidgets('wide map, search and staging at $size', (t) async {
      SharedPreferences.setMockInitialValues({});
      t.view.devicePixelRatio = 1;
      t.view.physicalSize = size;
      addTearDown(t.view.resetDevicePixelRatio);
      addTearDown(t.view.resetPhysicalSize);
      final client = _Fixture();
      await t.pumpWidget(CupertinoApp(home: DesktopHome(client: client)));
      Future<void> step([String? text]) async {
        if (text != null) await t.tap(find.text(text).first);
        await t.pump();
        await t.pump(const Duration(milliseconds: 650));
        expect(t.takeException(), isNull);
      }

      await step();
      expect(find.byType(NeuralMap), findsOneWidget);
      expect(find.text('已连接脊髓'), findsOneWidget);
      await step('显示');
      await step('EE05');
      expect(find.text('paper.render'), findsOneWidget);
      await t.sendKeyEvent(LogicalKeyboardKey.escape);
      await step();
      await step('Esc   收起');
      final pos = t.getCenter(find.text('显示'));
      await t.sendEventToBinding(const PointerScrollEvent(
          position: Offset(120, 134), scrollDelta: Offset(0, -90)));
      await step();
      expect(find.text('118%'), findsOneWidget);
      expect(t.getCenter(find.text('显示')), isNot(pos));
      await step('118%');
      await step('应用星系');
      await step('EE05');
      await step('月历');
      await step('带回神经地图');
      expect(find.textContaining('候选  ·  月历'), findsOneWidget);
      await t.dragFrom(
          t.getCenter(find.textContaining('候选  ·  月历')) - const Offset(49, 0),
          t.getCenter(find.text('显示')) -
              t.getCenter(find.textContaining('候选  ·  月历')) +
              const Offset(49, -40));
      await step();
      expect(find.textContaining('尚未部署'), findsOneWidget);
      await step('Esc   收起');
      await t.sendKeyDownEvent(LogicalKeyboardKey.metaLeft);
      await t.sendKeyEvent(LogicalKeyboardKey.keyK);
      await t.sendKeyUpEvent(LogicalKeyboardKey.metaLeft);
      await step();
      await t.enterText(find.byType(CupertinoTextField), 'paper.render');
      await step();
      await step('EE05');
      expect(find.text('paper.render'), findsOneWidget);
      await step('Esc   收起');
      await step('虚拟屏幕');
      await t.sendKeyEvent(LogicalKeyboardKey.escape);
      await step();
      expect(find.text('Esc   收起'), findsNothing);
      client.online = false;
      await step('已连接脊髓');
      await step('刷新连接');
      expect(find.text('离线体验'), findsWidgets);
      expect(find.textContaining('候选  ·  月历'), findsNothing);
      await step('虚拟屏幕');
      await step('爱心');
      expect(client.visits, 2);
      client.online = true;
      await t.pump(const Duration(seconds: 30));
      await step();
      expect(find.text('已连接脊髓'), findsOneWidget);
      expect(find.textContaining('候选  ·  月历'), findsNothing);
      await t.pumpWidget(const SizedBox.shrink());
    });
  }
}
