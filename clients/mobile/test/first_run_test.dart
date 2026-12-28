import 'package:body_mobile/compiler/lcd147_compiler.dart';
import 'package:body_mobile/main.dart';
import 'package:flutter/services.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  for (final small in [true, false]) {
    testWidgets('phone-only LCD147 trial, small=$small', (t) async {
      SharedPreferences.setMockInitialValues({
        if (!small) 'map.abyss': true,
        if (!small) 'lcd147.panel.draft': 'personal draft',
      });
      t.view.devicePixelRatio = 1;
      t.view.physicalSize = small ? const Size(320, 568) : const Size(390, 844);
      addTearDown(t.view.resetDevicePixelRatio);
      addTearDown(t.view.resetPhysicalSize);
      final messenger =
          TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
      final calls = <String>[];
      for (final channel in [
        'usb_diagnostics',
        'ink_model',
        'official_apps',
        'app_update'
      ]) {
        final target = MethodChannel('body/$channel');
        messenger.setMockMethodCallHandler(target, (call) async {
          calls.add('$channel/${call.method}');
          return switch (call.method) {
            'list' => {'hostSupported': small, 'devices': []},
            'targets' => <String>[],
            _ => null,
          };
        });
        addTearDown(() => messenger.setMockMethodCallHandler(target, null));
      }
      Future<void> step([String? label]) async {
        if (label != null) await t.tap(find.text(label));
        await t.pump();
        await t.pump(const Duration(milliseconds: 650));
        expect(t.takeException(), isNull);
      }

      await t.pumpWidget(const BodyMobile());
      await step();
      expect(find.textContaining('试玩 LCD147'), findsOneWidget);
      await step('这台手机');
      await step('LCD147 试玩');
      expect(find.textContaining('不写入设备'), findsOneWidget);
      expect(find.textContaining('写入时停槽'), findsNothing);
      final original = LcdPanel.parse(LcdPanel.sample).elf().length;
      expect(find.textContaining('$original B'), findsOneWidget);
      expect(find.bySemanticsLabel('薄荷色像素脸 · 平静'), findsOneWidget);
      await step('换配色');
      expect(find.bySemanticsLabel('蜜桃色像素脸 · 平静'), findsOneWidget);
      await step('换表情');
      final changed = LcdPanel.parse(LcdPanel.face(smile: true)).elf().length;
      expect(changed, greaterThan(original));
      expect(find.textContaining('$changed B'), findsOneWidget);
      expect(find.bySemanticsLabel('蜜桃色像素脸 · 微笑'), findsOneWidget);
      await step('还原');
      expect(find.bySemanticsLabel('薄荷色像素脸 · 平静'), findsOneWidget);
      expect(find.textContaining('$original B'), findsOneWidget);
      await step('LCD147 试玩');
      await step('这台手机');
      await step('云应用');
      expect(find.textContaining('未配置云应用'), findsOneWidget);
      await step('云固件管理');
      expect(find.text('这台手机'), findsOneWidget);
      final prefs = await SharedPreferences.getInstance();
      expect(prefs.getString('lcd147.panel.draft'),
          small ? null : 'personal draft');
      expect(calls, contains('usb_diagnostics/list'));
      expect(
          calls.toSet().difference({
            'usb_diagnostics/list',
            'official_apps/targets',
            'ink_model/status'
          }),
          isEmpty);
      await t.pumpWidget(const SizedBox.shrink());
    });
  }
}
