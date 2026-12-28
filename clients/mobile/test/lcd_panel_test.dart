import 'dart:typed_data';
import 'package:body_mobile/compiler/lcd147_compiler.dart';
import 'package:body_mobile/devices/usb_channel.dart';
import 'package:body_mobile/workshop/lcd_panel.dart';
// ignore: deprecated_member_use
import 'package:flutter/cupertino.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  test('RGB565 pixels and bounded ELF', () {
    final program = LcdPanel.parse('paper FFFFFF\nrect 319 171 1 1 FF0000');
    expect(program.tiles.first.rgb565, 65535);
    expect(program.tiles.last.rgb565, 0xf800);
    final elf = program.elf();
    expect(elf.take(4), [127, 69, 76, 70]);
    expect(ByteData.sublistView(elf).getUint32(24, Endian.little), 84);
    expect(
        LcdPanel.parse('paper 000000\n${'rect 0 0 1 1 AABBCC\n' * 83}')
            .elf()
            .length,
        lessThan(4096));
    for (final source in [
      'paper white',
      'paper FFFFFF\nrect 319 0 2 1 FFFFFF',
      'paper FFFFFF\nrect 1 1 0 2 000000',
      'paper 000000\n${'rect 0 0 1 1 AABBCC\n' * 84}'
    ]) {
      expect(() => LcdPanel.parse(source), throwsFormatException);
    }
  });
  for (final mode in [
    'wrong',
    'guest',
    'share',
    'edited',
    'trusted',
    'swapped'
  ]) {
    testWidgets('USB panel $mode', (t) async {
      t.view.physicalSize = const Size(390, 844);
      t.view.devicePixelRatio = 1;
      addTearDown(t.view.resetPhysicalSize);
      addTearDown(t.view.resetDevicePixelRatio);
      SharedPreferences.setMockInitialValues({'ink.draft': 'paper white'});
      final calls = <String>[];
      final messenger =
          TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
      String? copied;
      messenger.setMockMethodCallHandler(SystemChannels.platform, (call) async {
        if (call.method == 'Clipboard.setData') copied = call.arguments['text'];
        return null;
      });
      addTearDown(() =>
          messenger.setMockMethodCallHandler(SystemChannels.platform, null));
      messenger.setMockMethodCallHandler(usbChannel, (call) async {
        calls.add(call.method);
        if (call.method == 'panelPlan')
          return {
            'slot': 7,
            'board': mode == 'wrong' ? 'xiaoee05' : 'xiao147',
            'trusted': mode != 'guest' && mode != 'share',
            'device': 'TEST',
            'release': 3
          };
        if (call.method == 'panelShare') return {'package': 'signed-test'};
        if (mode == 'swapped')
          throw PlatformException(code: 'changed', message: '目标已变化');
        return {
          'releases': {'7': 4}
        };
      });
      addTearDown(() => messenger.setMockMethodCallHandler(usbChannel, null));
      await t.pumpWidget(const CupertinoApp(home: PanelStudio()));
      await t.pumpAndSettle();
      Future<void> tap(String text) async {
        final action = find.text(text);
        await t.ensureVisible(action);
        await t.pumpAndSettle();
        await t.tap(action);
        await t.pumpAndSettle();
      }

      await tap('通过 USB 核对目标');
      if (mode == 'share') {
        await tap('复制签名应用包');
        expect(calls, ['panelPlan', 'panelShare']);
        expect(copied, 'signed-test');
        expect(find.textContaining('已复制签名应用包'), findsOneWidget);
        return;
      }
      if (mode == 'edited') {
        await t.enterText(find.byType(CupertinoTextField), 'paper 000000');
        await t.pumpAndSettle();
        expect((await SharedPreferences.getInstance()).getString('ink.draft'),
            'paper white');
      }
      if (mode == 'trusted' || mode == 'swapped') {
        await tap('签名并写入时停槽');
        expect(calls, ['panelPlan', 'panelInstall']);
        expect(find.textContaining(mode == 'trusted' ? '已读回版本 4' : '目标已变化'),
            findsOneWidget);
      } else {
        expect(calls, ['panelPlan']);
        expect(find.text('签名并写入时停槽'), findsNothing);
      }
    });
  }
}
