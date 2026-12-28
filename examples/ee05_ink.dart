// Export one compilation for the offline Python example, just like PiDrawing.
import 'dart:convert';
import 'dart:io';

import '../clients/mobile/lib/compiler/ee05_compiler.dart';

void main(List<String> args) {
  try {
    final drawing = InkProgram.compile(File(args.single).readAsStringSync());
    stdout.write(
      jsonEncode({
        'elf': base64Encode(drawing.elf()),
        'shapes': [
          for (final r in drawing.shapes) [r.x, r.y, r.w, r.h, r.black],
        ],
      }),
    );
  } on FormatException catch (error) {
    stderr.writeln(error.message);
    exitCode = 1;
  }
}
