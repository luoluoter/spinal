import 'dart:convert';
import 'xtensa_elf.dart';
import 'dart:typed_data';
import 'package:crypto/crypto.dart';

typedef InkRect = ({int x, int y, int w, int h, bool black});

/// A bounded drawing language. Source coordinates never become unchecked addresses.
class InkProgram {
  final List<InkRect> shapes;
  final Uint8List code;
  InkProgram._(this.shapes, this.code);
  static const example = '''paper white
rect 40 40 720 400 black
rect 48 48 704 384 white
rect 268 128 264 224 black
rect 300 180 48 52 white
rect 452 180 48 52 white
rect 348 284 104 16 white
rect 392 88 16 48 black
rect 380 76 40 24 black
repeat 3 0 62 rect 146 168 56 20 black
repeat 3 0 62 rect 598 168 56 20 black''';

  static InkProgram compile(String source) {
    if (source.length > 8192) throw const FormatException('源码超过 8192 字符');
    final shapes = <InkRect>[];
    var writes = 800 * 480;
    for (final (line, raw) in const LineSplitter().convert(source).indexed) {
      final text = raw.split('#').first.trim();
      if (text.isEmpty) continue;
      Never fail(String message) =>
          throw FormatException('第 ${line + 1} 行 · $message');
      final fields = text.split(RegExp(r'\s+'));
      int number(int i) {
        if (!RegExp(r'^-?[0-9]{1,4}$').hasMatch(fields[i])) fail('请用整数坐标');
        return int.parse(fields[i]);
      }

      bool ink(String s) => switch (s) {
            'black' => true,
            'white' => false,
            _ => fail('颜色为 black 或 white')
          };
      if (shapes.isEmpty) {
        if (fields.length != 2 || fields[0] != 'paper')
          fail('请先写 paper white 或 paper black');
        shapes.add((x: 0, y: 0, w: 800, h: 480, black: ink(fields[1])));
        continue;
      }
      final k = fields[0] == 'repeat' ? 4 : 0;
      if (fields.length != k + 6 || fields[k] != 'rect')
        fail('用 rect 左 上 宽 高 颜色');
      final count = k == 0 ? 1 : number(1),
          dx = k == 0 ? 0 : number(2),
          dy = k == 0 ? 0 : number(3);
      if (count < 1 || count + shapes.length > 84) fail('最多 83 个图形');
      final w = number(k + 3), h = number(k + 4), black = ink(fields[k + 5]);
      for (var i = 0; i < count; i++) {
        final x = number(k + 1) + dx * i, y = number(k + 2) + dy * i;
        if (x < 0 || y < 0 || w <= 0 || h <= 0 || x + w > 800 || y + h > 480)
          fail('图形超出 800 × 480 画布或尺寸无效');
        writes += w * h;
        if (writes > 2000000) fail('重复绘制面积过大');
        shapes.add((x: x, y: y, w: w, h: h, black: black));
      }
    }
    if (shapes.isEmpty) throw const FormatException('缺少 paper 底色');
    final out = BytesBuilder();
    void instruction(int word, [int size = 3]) {
      for (var i = 0; i < size; i++) {
        out.addByte((word >> (8 * i)) & 255);
      }
    }

    void movi(int reg, int n) =>
        instruction(0xa002 | reg << 4 | (n & 255) << 16 | (n & 0xf00));
    // Windowed ABI: a2=operation, a3=argv. DESCRIBE writes EE05_CANVAS_ABI.
    instruction(0x004136);
    instruction(0x0338, 2);
    instruction(0x016256);
    movi(4, 0x454);
    instruction(0x114480);
    instruction(0x53c442);
    instruction(0x114440);
    movi(5, 0x36);
    instruction(0x204450);
    instruction(0x0349, 2);
    instruction(0x000286);
    // Only START draws. The canvas points to 800x480 RGB565 pixels.
    instruction(0x071266);
    instruction(0x0348, 2);
    movi(5, 1600);
    instruction(0xc6);
    void done() {
      instruction(0x020c, 2);
      instruction(0xf01d, 2);
    }

    done();
    for (final r in shapes) {
      movi(6, r.black ? 0 : -1);
      movi(7, r.x * 2);
      movi(8, r.y);
      movi(9, r.w);
      movi(10, r.h);
      instruction(0x828850);
      instruction(0x807780);
      instruction(0x807740);
      // row: a11=cursor, a12=remaining pixels. Advance a7 one row per iteration.
      instruction(0x07bd, 2);
      instruction(0x09cd, 2);
      instruction(0x005b62);
      instruction(0xbb2b, 2);
      instruction(0xcc0b, 2);
      instruction(0xff5c56);
      instruction(0x775a, 2);
      instruction(0xaa0b, 2);
      instruction(0xfeaa56);
    }
    done();
    return InkProgram._(List.unmodifiable(shapes), out.takeBytes());
  }

  Uint8List elf() => xtensaElf(code);

  /// Link IROM and the SDK segments into one ESP32-S3 application partition.
  Uint8List firmware(Uint8List sdk) {
    const bad = FormatException('EE05 运行库无效，请重新安装 App');
    if (sdk.length < 300 ||
        sdk.length > 0x320000 ||
        ascii.decode(sdk.sublist(0, 4), allowInvalid: true) != 'E5L1' ||
        sdk[4] != 0xe9 ||
        sdk[16] != 9 ||
        sdk[17] != 0 ||
        sdk[27] != 1 ||
        sha256.convert(Uint8List.sublistView(sdk, 0, sdk.length - 32)) !=
            Digest(sdk.sublist(sdk.length - 32))) throw bad;
    final id = sha256.convert([...sdk.sublist(sdk.length - 32), ...code]);
    final image = BytesBuilder()..add(sdk.sublist(4, 28));
    final data = ByteData.sublistView(sdk);
    var offset = 28, holes = 0, xor = 0xef;
    for (int i = 0; i < sdk[5]; i++) {
      if (offset + 12 > sdk.length - 32) throw bad;
      final addr = data.getUint32(offset, Endian.little),
          size = data.getUint32(offset + 4, Endian.little);
      final cut = data.getInt32(offset + 8, Endian.little);
      final n = size - (cut == -1 ? 0 : 8192);
      if (n < 0 || size > 0x320000 || offset + 12 + n > sdk.length - 32)
        throw bad;
      image.add(sdk.sublist(offset, offset + 8));
      offset += 12;
      final segment = Uint8List(size);
      if (cut == -1) {
        segment.setRange(0, size, sdk, offset);
      } else {
        if (cut < 0 ||
            cut > n ||
            cut % 4 != 0 ||
            addr + cut < 0x42000000 ||
            addr + cut >= 0x44000000) throw bad;
        holes++;
        segment.setRange(0, cut, sdk, offset);
        segment.setAll(cut, code);
        segment.setRange(cut + 8192, size, sdk, offset + cut);
      }
      if (i == 0) {
        if (size < 256 ||
            ascii.decode(segment.sublist(48, 65), allowInvalid: true) !=
                'body_xiao_s3_ee05') throw bad;
        segment.setAll(
            16, ascii.encode('0.5.36-l${id.toString().substring(0, 12)}'));
        segment.setAll(144, id.bytes);
      }
      for (final v in segment) {
        xor ^= v;
      }
      image.add(segment);
      offset += n;
    }
    if (holes != 1 || offset != sdk.length - 32) throw bad;
    image.add(Uint8List(15 - image.length % 16));
    image.addByte(xor);
    final bytes = image.takeBytes();
    return (BytesBuilder()
          ..add(bytes)
          ..add(sha256.convert(bytes).bytes))
        .takeBytes();
  }
}
