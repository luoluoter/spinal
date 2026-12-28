import 'dart:convert';
import 'dart:typed_data';

import 'package:file_selector/file_selector.dart';
// ignore: deprecated_member_use
import 'package:flutter/cupertino.dart';

import '../compiler/ee05_compiler.dart';
import '../compiler/lcd147_compiler.dart';

typedef PiDeploymentBuilder = Widget Function(String source, Uint8List elf);

/// A single compilation supplies the preview, the reviewed board operation
/// and any optional file exports. A new draft invalidates the previous review.
class PiDrawing extends StatefulWidget {
  const PiDrawing(
      {super.key,
      required this.source,
      required this.lcd,
      required this.accent,
      this.deploymentBuilder,
      this.locked = false});

  final String source;
  final bool lcd;
  final Color accent;
  final PiDeploymentBuilder? deploymentBuilder;
  final bool locked;
  @override
  State<PiDrawing> createState() => _PiDrawingState();
}

class _PiDrawingState extends State<PiDrawing> {
  List<Tile> tiles = const [];
  Uint8List? elf;
  String? notice;
  bool saving = false, exports = false;

  @override
  void initState() {
    super.initState();
    compile();
  }

  @override
  void didUpdateWidget(PiDrawing oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.source != oldWidget.source || widget.lcd != oldWidget.lcd)
      compile();
  }

  void compile() {
    elf = null;
    notice = null;
    tiles = const [];
    exports = false;
    try {
      if (widget.lcd) {
        final panel = LcdPanel.parse(widget.source);
        tiles = panel.tiles;
        elf = panel.elf();
      } else {
        final ink = InkProgram.compile(widget.source);
        tiles = [
          for (final r in ink.shapes)
            (
              x: r.x,
              y: r.y,
              width: r.w,
              height: r.h,
              rgb565: r.black ? 0 : 0xffff
            ),
        ];
        elf = ink.elf().asUnmodifiableView();
      }
    } on FormatException catch (e) {
      notice = e.message;
    }
  }

  Future<void> save(bool binary) async {
    if (saving || widget.locked || elf == null) return;
    final draft = widget.source;
    final built = elf!;
    final file = widget.lcd ? 'pi-lcd147' : 'pi-ee05';
    final ext = binary ? 'elf' : 'txt';
    final name = binary ? '$file-unsigned.elf' : '$file.txt';
    setState(() {
      saving = true;
      notice = null;
    });
    String? result;
    try {
      final target = await getSaveLocation(
        suggestedName: name,
        acceptedTypeGroups: [
          XTypeGroup(label: binary ? '未签名 ELF' : '画稿源码', extensions: [ext])
        ],
      );
      if (target == null || !mounted || widget.locked || !identical(built, elf))
        return;
      await XFile.fromData(binary ? built : utf8.encode(draft), name: name)
          .saveTo(target.path);
      result = binary ? '已保存未签名 ELF' : '已保存画稿源码';
    } catch (_) {
      result = '保存失败，请换一个位置重试';
    } finally {
      if (mounted)
        setState(() {
          saving = false;
          if (identical(built, elf)) notice = result;
        });
    }
  }

  @override
  Widget build(BuildContext context) {
    final board = widget.lcd ? 'LCD147' : 'EE05';
    final canvas = widget.lcd ? const Size(320, 172) : const Size(800, 480);
    final deploy = widget.lcd ? null : widget.deploymentBuilder;
    return Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          if (elf != null) ...[
            Semantics(
                image: true,
                label: '$board 画稿预览',
                child: AspectRatio(
                    aspectRatio: canvas.aspectRatio,
                    child: CustomPaint(painter: _Drawing(tiles, canvas)))),
            const SizedBox(height: 8),
            Text(
                deploy == null
                    ? '$board  ·  ELF ${elf!.length} B  ·  未签名'
                    : '$board  ·  本机编译完成  ·  ${elf!.length} B',
                style: TextStyle(color: widget.accent, fontSize: 12)),
            if (deploy != null) ...[
              KeyedSubtree(
                  key: ObjectKey(elf!), child: deploy(widget.source, elf!)),
              CupertinoButton(
                  minimumSize: const Size(0, 34),
                  padding: EdgeInsets.zero,
                  onPressed: widget.locked || saving
                      ? null
                      : () => setState(() => exports = !exports),
                  child: Text(exports ? '收起导出选项' : '导出副本',
                      style: const TextStyle(fontSize: 12))),
            ],
            if (deploy == null || exports)
              Wrap(spacing: 18, children: [
                for (final binary in [false, true])
                  CupertinoButton(
                      minimumSize: const Size(0, 34),
                      padding: EdgeInsets.zero,
                      onPressed:
                          saving || widget.locked ? null : () => save(binary),
                      child: Row(mainAxisSize: MainAxisSize.min, children: [
                        Icon(
                            binary
                                ? CupertinoIcons.arrow_down_to_line
                                : CupertinoIcons.doc_text,
                            size: 14,
                            color: widget.accent),
                        const SizedBox(width: 5),
                        Text(
                            binary
                                ? (deploy == null ? '导出 ELF' : '未签名 ELF')
                                : '另存源码',
                            style:
                                TextStyle(fontSize: 13, color: widget.accent))
                      ]))
              ])
          ],
          if (notice != null)
            Semantics(
                liveRegion: true,
                child: Text(notice!, style: const TextStyle(fontSize: 12))),
        ]);
  }
}

class _Drawing extends CustomPainter {
  const _Drawing(this.tiles, this.canvasSize);
  final List<Tile> tiles;
  final Size canvasSize;
  @override
  void paint(Canvas canvas, Size size) {
    canvas.scale(
        size.width / canvasSize.width, size.height / canvasSize.height);
    final ink = Paint()..isAntiAlias = false;
    for (final t in tiles) {
      final c = t.rgb565;
      ink.color = Color.fromARGB(255, (c >> 11) * 255 ~/ 31,
          ((c >> 5) & 63) * 255 ~/ 63, (c & 31) * 255 ~/ 31);
      canvas.drawRect(
          Rect.fromLTWH(t.x.toDouble(), t.y.toDouble(), t.width.toDouble(),
              t.height.toDouble()),
          ink);
    }
  }

  @override
  bool shouldRepaint(_Drawing oldDelegate) =>
      oldDelegate.tiles != tiles || oldDelegate.canvasSize != canvasSize;
}
