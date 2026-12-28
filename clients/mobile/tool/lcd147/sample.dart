import 'dart:io';
import '../../lib/compiler/lcd147_compiler.dart';

void main(List<String> args) {
  File(args.single).writeAsBytesSync(LcdPanel.parse(LcdPanel.sample).elf());
}
