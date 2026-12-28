import 'dart:convert';
import 'dart:typed_data';
import 'xtensa_elf.dart';

typedef Tile = ({int x, int y, int width, int height, int rgb565});

class LcdPanel {
  static String get sample => face();

  static String face(
          {String rim = '56EFBA',
          String mouth = 'FFBB66',
          bool smile = false}) =>
      [
        'paper 081827',
        'rect 34 26 252 120 $rim',
        'rect 38 30 244 112 081827',
        'rect 96 56 28 32 $rim',
        'rect 196 56 28 32 $rim',
        'rect 126 110 68 8 $mouth',
        if (smile) ...[
          'rect 118 98 8 12 $mouth',
          'rect 194 98 8 12 $mouth',
        ],
      ].join('\n');

  final List<Tile> tiles;
  LcdPanel._(this.tiles);

  factory LcdPanel.parse(String source) {
    if (source.length > 8192) throw const FormatException('源码过长');
    final tiles = <Tile>[];
    for (final (i, line) in const LineSplitter().convert(source).indexed) {
      final text = line.trim();
      if (text.isEmpty || text.startsWith('//')) continue;
      Never fail(String message) =>
          throw FormatException('第 ${i + 1} 行 · $message');
      final f = text.split(RegExp(r'\s+'));
      if (tiles.isEmpty) {
        if (f.length != 2 || f.first != 'paper') fail('先写 paper RRGGBB');
      } else if (f.length != 6 || f.first != 'rect') {
        fail('格式为 rect 左 上 宽 高 RRGGBB');
      }
      if (!RegExp(r'^[a-fA-F0-9]{6}$').hasMatch(f.last)) fail('颜色需六位十六进制');
      final c = int.parse(f.last, radix: 16);
      int num(int index) {
        if (!RegExp(r'^\d{1,3}$').hasMatch(f[index])) fail('坐标需为整数');
        return int.parse(f[index]);
      }

      final paper = tiles.isEmpty;
      final x = paper ? 0 : num(1),
          y = paper ? 0 : num(2),
          w = paper ? 320 : num(3),
          h = paper ? 172 : num(4);
      if (w == 0 || h == 0 || x + w > 320 || y + h > 172)
        fail('超出 320 × 172 画布或尺寸无效');
      if (tiles.length >= 84) fail('最多 83 个矩形');
      tiles.add((
        x: x,
        y: y,
        width: w,
        height: h,
        rgb565: ((c >> 8) & 0xf800) | ((c >> 5) & 0x7e0) | ((c >> 3) & 31)
      ));
    }
    if (tiles.isEmpty) throw const FormatException('请先设置底色');
    return LcdPanel._(List.unmodifiable(tiles));
  }

  Uint8List elf() {
    // Instruction template in tool/lcd147/panel.S. Only movi operands vary.
    final out = BytesBuilder();
    void op(int word, [int length = 3]) {
      for (int i = 0; i < length; i++) {
        out.addByte((word >> (8 * i)) & 255);
      }
    }

    void movi(int reg, int n) =>
        op(0xa002 | (reg << 4) | ((n & 255) << 16) | (n & 0xf00));
    op(0x004136);
    op(0x0348, 2);
    op(0x1a3266);
    movi(5, 0x54);
    for (final b in [0x53, 0x54, 0x32]) {
      op(0x115580);
      op(0xc552 | (b << 16));
    }
    op(0x0459, 2);
    op(0x020c, 2);
    op(0xf01d, 2);
    op(0x1458, 2);
    for (final tile in tiles) {
      op(0x04a8, 2);
      movi(11, tile.x);
      movi(12, tile.y);
      movi(13, tile.width);
      movi(14, tile.height);
      movi(15, tile.rgb565 >> 8);
      op(0x11ff80);
      movi(6, tile.rgb565 & 255);
      op(0x20ff60);
      op(0x0005e0);
    }
    op(0x04a8, 2);
    op(0x3458, 2);
    op(0x0005e0);
    op(0x020c, 2);
    op(0xf01d, 2);
    return xtensaElf(out.takeBytes());
  }
}
