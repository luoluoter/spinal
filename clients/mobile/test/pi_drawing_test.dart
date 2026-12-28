import 'dart:io';

import 'package:body_mobile/compiler/ee05_compiler.dart';
import 'package:body_mobile/compiler/lcd147_compiler.dart';
import 'package:body_mobile/desktop/pi_drawing.dart';
import 'package:file_selector_platform_interface/file_selector_platform_interface.dart';
// ignore: deprecated_member_use
import 'package:flutter/cupertino.dart';
import 'package:flutter_test/flutter_test.dart';

class _SaveLocation extends FileSelectorPlatform {
  _SaveLocation(this.dir);
  final Directory dir;
  bool cancel = false;
  @override
  Future<FileSaveLocation?> getSaveLocation({
    List<XTypeGroup>? acceptedTypeGroups,
    SaveDialogOptions options = const SaveDialogOptions(),
  }) async {
    if (cancel) return null;
    final name = options.suggestedName!;
    expect(acceptedTypeGroups!.single.extensions!.single, name.split('.').last);
    return FileSaveLocation('${dir.path}/$name');
  }
}

void main() {
  Widget view(bool lcd, String source) => CupertinoApp(
      home: Center(
          child: SizedBox(
              width: 220,
              child: PiDrawing(
                  source: source, lcd: lcd, accent: const Color(0xff70ddee)))));
  for (final lcd in [true, false]) {
    final board = lcd ? 'lcd147' : 'ee05';
    testWidgets('$board preview renders the same source as the exported ELF',
        (t) async {
      final source = lcd ? LcdPanel.sample : InkProgram.example;
      final expected =
          lcd ? LcdPanel.parse(source).elf() : InkProgram.compile(source).elf();
      final temp = Directory.systemTemp.createTempSync('pi-drawing-test.');
      final old = FileSelectorPlatform.instance;
      final output = _SaveLocation(temp);
      FileSelectorPlatform.instance = output;
      addTearDown(() {
        FileSelectorPlatform.instance = old;
        temp.deleteSync(recursive: true);
      });
      await t.pumpWidget(view(lcd, source));
      expect(
          find.textContaining('${expected.length} B  ·  未签名'), findsOneWidget);
      expect(
          find.bySemanticsLabel('${board.toUpperCase()} 画稿预览'), findsOneWidget);
      output.cancel = true;
      await t.tap(find.text('导出 ELF'));
      await t.pumpAndSettle();
      expect(temp.listSync(), isEmpty);
      output.cancel = false;
      for (final binary in [false, true]) {
        final button = t.widget<CupertinoButton>(find.ancestor(
            of: find.text(binary ? '导出 ELF' : '另存源码'),
            matching: find.byType(CupertinoButton)));
        // Start and await the file write outside the test clock.
        final dynamic export = button.onPressed;
        await t.runAsync(() async {
          await export();
        });
        final file =
            File('${temp.path}/pi-$board${binary ? "-unsigned.elf" : ".txt"}');
        await t.pumpAndSettle();
        if (binary) {
          expect(file.readAsBytesSync(), expected);
        } else {
          expect(file.readAsStringSync(), source);
        }
      }
      await t.pumpWidget(view(lcd, 'invalid'));
      expect(find.text('导出 ELF'), findsNothing);
      expect(find.text('另存源码'), findsNothing);
    });
  }
}
