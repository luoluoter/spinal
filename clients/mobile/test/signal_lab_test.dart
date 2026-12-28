import 'dart:async';
import 'dart:typed_data';
import 'dart:ui' as ui;

import 'package:body_mobile/desktop/signal_lab.dart';
import 'package:crypto/crypto.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter_test/flutter_test.dart';

Widget _lab(
  ValueChanged<bool> report, {
  Future<Uint8List> Function(String)? send,
  double width = 244,
}) =>
    Directionality(
      textDirection: TextDirection.ltr,
      child: MediaQuery(
        data: const MediaQueryData(textScaler: TextScaler.linear(1.25)),
        child: Center(
          child: SizedBox(
            width: width,
            child: SingleChildScrollView(
              child: SignalLab(
                accent: const Color(0xff83eaff),
                send: send,
                onResult: report,
              ),
            ),
          ),
        ),
      ),
    );

Future<Uint8List> _pixels(
    WidgetTester tester, ui.ImageByteFormat format) async {
  final sprite = tester.widget<CustomPaint>(find.descendant(
    of: find.byType(AspectRatio),
    matching: find.byType(CustomPaint),
  ));
  final data = await tester.runAsync(() async {
    final recorder = ui.PictureRecorder();
    sprite.painter!.paint(Canvas(recorder), const Size(320, 172));
    final picture = recorder.endRecording();
    final image = await picture.toImage(320, 172);
    final result = await image.toByteData(format: format);
    image.dispose();
    picture.dispose();
    return result!;
  });
  return Uint8List.sublistView(data!);
}

void main() {
  testWidgets('offline panel matches first_signal and makes no delivery claim',
      (tester) async {
    final reports = <bool>[];
    await tester.pumpWidget(_lab(reports.add));
    expect(find.text('虚拟屏 · 离线本地预览'), findsOneWidget);
    // SHA-256 of the three START.html frames rendered as 320 × 172 RGBA.
    for (final pair in const {
      '爱心': '39848485c01b1867dcbd73b499863af2f63f6f64d1c50b1d2e6d4b853acf08c0',
      '开心': 'e98ed0d71e45db5056496cd38d8908f77535d7550eb30ddd4f75f93555a864c9',
      '睡觉': '26069756172b03fd9c63fd48a051891cfa976c8f3facae59ef9f54cb966fd356',
    }.entries) {
      await tester.tap(find.text(pair.key));
      await tester.pumpAndSettle();
      final pixels = await _pixels(tester, ui.ImageByteFormat.rawRgba);
      expect(sha256.convert(pixels).toString(), pair.value);
    }
    expect(reports, isEmpty);
    expect(tester.takeException(), isNull);
  });

  testWidgets('MCP response replaces preview and disconnect clears the image',
      (tester) async {
    late final Completer<bool> delivered;
    final moods = <String>[];
    await tester.pumpWidget(_lab((_) => fail('offline delivery')));
    await tester.tap(find.text('开心'));
    await tester.pumpAndSettle();
    final bytes = await _pixels(tester, ui.ImageByteFormat.png);
    await tester.pumpWidget(
        _lab((ok) => delivered.complete(ok), width: 300, send: (mood) async {
      moods.add(mood);
      return bytes;
    }));
    expect(find.text('虚拟屏 · 点表情发送'), findsOneWidget);
    expect(moods, isEmpty);
    final result = await tester.runAsync(() async {
      delivered = Completer<bool>();
      await tester.tap(find.text('开心'));
      return delivered.future.timeout(const Duration(seconds: 3));
    });
    await tester.pumpAndSettle();
    expect(moods, ['happy']);
    expect(result, isTrue);
    expect(find.text('虚拟屏 · MCP 已回传'), findsOneWidget);
    expect(tester.widget<RawImage>(find.byType(RawImage)).image!.width, 320);
    await tester.pumpWidget(_lab(delivered.complete));
    expect(find.byType(RawImage), findsNothing);
    expect(find.text('虚拟屏 · 离线本地预览'), findsOneWidget);
  });

  testWidgets('unreadable image is never reported as a delivered signal',
      (tester) async {
    late final Completer<bool> delivered;
    await tester.pumpWidget(_lab(
      (ok) => delivered.complete(ok),
      send: (_) async => Uint8List(8),
    ));
    final result = await tester.runAsync(() async {
      delivered = Completer<bool>();
      await tester.tap(find.text('爱心'));
      return delivered.future.timeout(const Duration(seconds: 3));
    });
    await tester.pumpAndSettle();
    expect(result, isFalse);
    expect(find.byType(RawImage), findsNothing);
    expect(find.text('虚拟屏 · 失败，点表情重试'), findsOneWidget);
  });

  testWidgets('failure is short, hides internals and allows another attempt',
      (tester) async {
    final moods = <String>[];
    final reports = <bool>[];
    await tester.pumpWidget(_lab(reports.add, send: (mood) async {
      moods.add(mood);
      throw StateError('sensitive details ' * 200);
    }));
    for (final title in ['爱心', '睡觉']) {
      await tester.tap(find.text(title));
      await tester.pumpAndSettle();
      expect(find.textContaining('sensitive'), findsNothing);
      expect(find.text('虚拟屏 · 失败，点表情重试'), findsOneWidget);
      expect(tester.takeException(), isNull);
    }
    expect(moods, ['love', 'sleep']);
    expect(reports, [false, false]);
  });

  testWidgets('one request at a time, no late result after disconnect',
      (tester) async {
    final pending = Completer<Uint8List>();
    final moods = <String>[];
    final reports = <bool>[];
    await tester.pumpWidget(_lab(reports.add, send: (mood) {
      moods.add(mood);
      return pending.future;
    }));
    await tester.tap(find.text('睡觉'));
    await tester.pump();
    expect(find.text('虚拟屏 · 正在发送'), findsOneWidget);
    await tester.tap(find.text('爱心'));
    await tester.pumpWidget(_lab(reports.add));
    pending.complete(Uint8List(0));
    await tester.pumpAndSettle();
    expect(moods, ['sleep']);
    expect(reports, isEmpty);
    expect(find.text('虚拟屏 · 离线本地预览'), findsOneWidget);
  });
}
