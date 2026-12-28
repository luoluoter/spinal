import 'dart:io';
import '../lib/compiler/ee05_compiler.dart';

void main(List<String> args) {
  if (args.length != 1 && !(args.length == 2 && args[1] == '--companion')) {
    throw ArgumentError('Usage: dart tool/verify_ee05.dart OUT [--companion]');
  }
  final out = Directory(args.first)..createSync(recursive: true);
  final program = InkProgram.compile(args.length == 2
      ? File('../../examples/companion.ink').readAsStringSync()
      : InkProgram.example);
  File('${out.path}/sample.elf').writeAsBytesSync(program.elf());
  File('${out.path}/sample.bin').writeAsBytesSync(
      program.firmware(File('assets/ee05.sdk').readAsBytesSync()));
}
