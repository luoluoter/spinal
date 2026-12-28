import 'dart:io';
import '../../lib/compiler/lcd147_compiler.dart';

/// Cross-check emitted bytes against the ESP-IDF assembler without a device.
void main() {
  final tmp = Directory.systemTemp.createTempSync('panel-');
  try {
    final src = File('tool/lcd147/panel.S').readAsStringSync();
    for (final text in [
      'paper FFFFFF',
      LcdPanel.sample,
      'paper FF0000\nrect 319 171 1 1 00FFFF'
    ]) {
      final panel = LcdPanel.parse(text);
      final ops = panel.tiles.map((t) => ''' l32i.n a10, a4, 0
 movi a11, ${t.x}
 movi a12, ${t.y}
 movi a13, ${t.width}
 movi a14, ${t.height}
 movi a15, ${t.rgb565 >> 8}
 slli a15, a15, 8
 movi a6, ${t.rgb565 & 255}
 or a15, a15, a6
 callx8 a5
''').join();
      File('${tmp.path}/test.S').writeAsStringSync(src.replaceRange(
          src.indexOf('tile:') + 6, src.indexOf('finish:'), ops));
      void run(String name, List<String> args) {
        final p = Process.runSync('xtensa-esp32s3-elf-$name', args,
            workingDirectory: tmp.path);
        if (p.exitCode != 0) throw StateError(p.stderr.toString());
      }

      run('as', ['--no-transform', 'test.S', '-o', 'test.o']);
      run('objcopy', ['-O', 'binary', '-j', '.text', 'test.o', 'test.bin']);
      final expected = File('${tmp.path}/test.bin').readAsBytesSync();
      final elf = panel.elf();
      for (int i = 0; i < expected.length; i++) {
        if (elf[84 + i] != expected[i]) throw StateError('Mismatch at $i');
      }
      stdout.writeln('${expected.length} instruction bytes match');
    }
  } finally {
    tmp.deleteSync(recursive: true);
  }
}
