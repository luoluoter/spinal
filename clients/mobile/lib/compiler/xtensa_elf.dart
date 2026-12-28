import 'dart:convert';
import 'dart:typed_data';

/// Single RX segment, no relocations, Xtensa windowed ABI.
Uint8List xtensaElf(Uint8List code) {
  const start = 84;
  final names = ascii.encode('\x00.text\x00.shstrtab\x00');
  final end = (start + code.length + 3) & ~3,
      table = (end + names.length + 3) & ~3;
  final buf = Uint8List(table + 120);
  final data = ByteData.sublistView(buf);
  void words(int p, List<int> values) {
    for (final v in values) {
      data.setUint32(p, v, Endian.little);
      p += 4;
    }
  }

  buf.setAll(0, [127, 69, 76, 70, 1, 1, 1]);
  words(16, [
    3 | (94 << 16),
    1,
    start,
    52,
    table,
    0x300,
    52 | (32 << 16),
    1 | (40 << 16),
    3 | (2 << 16)
  ]);
  words(52, [1, start, start, start, end - start, end - start, 5, 4]);
  buf.setAll(start, code);
  buf.setAll(end, names);
  words(table + 40, [1, 1, 6, start, start, end - start, 0, 0, 4, 0]);
  words(table + 80, [7, 3, 0, 0, end, names.length, 0, 0, 1, 0]);
  if (buf.length > 4096) throw const FormatException('应用超过 4 KB');
  return buf;
}
