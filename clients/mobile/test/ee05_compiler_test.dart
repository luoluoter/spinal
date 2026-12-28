import "package:flutter/foundation.dart" show listEquals;
import 'dart:io';
import 'dart:typed_data';
import 'package:body_mobile/compiler/ee05_compiler.dart';
import 'package:body_mobile/workshop/ink_studio.dart';
import 'package:crypto/crypto.dart';
// ignore: deprecated_member_use
import 'package:flutter/cupertino.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  final sample = InkProgram.compile(InkProgram.example);
  test('preview matches ESP32-S3 loader probe', () {
    final buf = Uint16List(800 * 480);
    for (final r in sample.shapes) {
      for (var row = r.y; row < r.y + r.h; row++) {
        final i = row * 800 + r.x;
        buf.fillRange(i, i + r.w, r.black ? 0 : 65535);
      }
    }
    expect(
        buf.fold<int>(2166136261, (h, v) => ((h ^ v) * 16777619) & 0xffffffff),
        0x8c362785);
    final elf = sample.elf();
    expect(elf.length, lessThanOrEqualTo(4096));
    expect(ByteData.sublistView(elf).getUint16(18, Endian.little), 94);
    expect(elf.sublist(84, 84 + sample.code.length), sample.code);
  });
  test('reject invalid and excessive drawing', () {
    for (final bad in [
      '',
      'paper blue',
      'paper black\nrect 0 0 801 480 white',
      'paper white\nrepeat 2 -1 0 rect 0 0 1 1 black',
      'paper white\nrepeat 84 0 0 rect 0 0 1 1 black',
      'paper white\nrepeat 5 0 0 rect 0 0 800 480 black'
    ]) {
      expect(() => InkProgram.compile(bad), throwsFormatException);
    }
  });
  test('link all ESP segments and check integrity', () {
    final sdk = File('assets/ee05.sdk').readAsBytesSync();
    final image = sample.firmware(sdk);
    final view = ByteData.sublistView(image);
    expect(image[0], 0xe9);
    var pos = 24, xor = 0xef, hits = 0;
    for (var i = 0; i < image[1]; i++) {
      final len = view.getUint32(pos + 4, Endian.little);
      pos += 8;
      for (var j = pos; j < pos + len; j++) {
        xor ^= image[j];
        if (image[j] == sample.code[0] &&
            j + sample.code.length <= pos + len &&
            listEquals(image.sublist(j, j + sample.code.length), sample.code))
          hits++;
      }
      pos += len;
    }
    expect(hits, 1);
    expect(image[image.length - 33], xor);
    expect(sha256.convert(image.sublist(0, image.length - 32)).bytes,
        image.sublist(image.length - 32));
    expect(InkProgram.compile('paper black').firmware(sdk).sublist(48, 68),
        isNot(image.sublist(48, 68)));
    sdk[42] ^= 1;
    expect(() => sample.firmware(sdk), throwsFormatException);
  });
  testWidgets(
      'compile offline, invalidate stale plan, then install only on confirmation',
      (t) async {
    const channel = MethodChannel('body/usb_diagnostics');
    final calls = <String>[];
    t.binding.defaultBinaryMessenger.setMockMethodCallHandler(channel,
        (c) async {
      calls.add(c.method);
      if (c.method == 'inkPlan')
        return {'slot': 37, 'policy': 'owner', 'release': 0, 'device': 'ABC'};
      expect(c.arguments['elf'], InkProgram.compile('paper black').elf());
      return {
        'releases': {'37': 42}
      };
    });
    await t.pumpWidget(const CupertinoApp(home: InkStudio()));
    Future<void> tap(String title) async {
      await t.scrollUntilVisible(find.text(title), 100,
          scrollable: find.byType(Scrollable).first);
      await t.ensureVisible(find.text(title));
      await t.pumpAndSettle();
      await t.tap(find.text(title));
      await t.pumpAndSettle();
    }

    await tap('本地编译');
    expect(calls, isEmpty);
    await tap('核对 USB 设备');
    await t.enterText(find.byType(CupertinoTextField), 'paper black');
    await t.pumpAndSettle();
    expect(find.text('签名并安装'), findsNothing);
    await tap('本地编译');
    await tap('核对 USB 设备');
    await tap('签名并安装');
    expect(calls, ['inkPlan', 'inkPlan', 'inkInstall']);
    expect(find.textContaining('已读回版本 42'), findsOneWidget);
  });
}
