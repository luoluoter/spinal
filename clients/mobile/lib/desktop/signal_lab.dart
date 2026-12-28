import 'dart:typed_data';
import 'dart:ui' as ui;

// ignore: deprecated_member_use
import 'package:flutter/cupertino.dart';

/// A virtual panel. Only a decoded MCP response counts as a delivered signal.
class SignalLab extends StatefulWidget {
  const SignalLab({
    super.key,
    required this.send,
    required this.accent,
    required this.onResult,
  });

  final Future<Uint8List> Function(String mood)? send;
  final Color accent;
  final ValueChanged<bool> onResult;

  @override
  State<SignalLab> createState() => _SignalLabState();
}

enum _Mood {
  love('爱心', CupertinoIcons.heart_fill, Color(0xffff859a)),
  happy('开心', CupertinoIcons.smiley_fill, Color(0xffffcf80)),
  sleep('睡觉', CupertinoIcons.moon_stars_fill, Color(0xffb2adff));

  const _Mood(this.label, this.icon, this.color);

  final String label;
  final IconData icon;
  final Color color;
}

enum _Phase { preview, sending, received, failed }

class _SignalLabState extends State<SignalLab> {
  _Mood _mood = _Mood.love;
  _Phase _phase = _Phase.preview;
  ui.Image? _frame;
  int _session = 0;

  @override
  void didUpdateWidget(SignalLab oldWidget) {
    super.didUpdateWidget(oldWidget);
    // A polling parent can supply a new closure without changing connectivity.
    if ((oldWidget.send == null) != (widget.send == null)) {
      _session++;
      _preview();
    }
  }

  void _preview() {
    _frame?.dispose();
    _frame = null;
    _phase = _Phase.preview;
  }

  @override
  void dispose() {
    _frame?.dispose();
    super.dispose();
  }

  Future<void> _choose(_Mood mood) async {
    if (_phase == _Phase.sending) return;
    final send = widget.send;
    final session = _session;
    setState(() {
      _preview();
      _mood = mood;
      if (send != null) _phase = _Phase.sending;
    });
    if (send == null) return;

    ui.Image? image;
    try {
      final bytes = await send(mood.name);
      if (!mounted || _session != session) return;
      final codec = await ui.instantiateImageCodec(bytes);
      try {
        image = (await codec.getNextFrame()).image;
      } finally {
        codec.dispose();
      }
    } catch (_) {
      // Transport details can include private profile paths and local addresses.
      image?.dispose();
      image = null;
    }
    if (!mounted || _session != session) {
      image?.dispose();
      return;
    }
    setState(() {
      _frame = image;
      _phase = image == null ? _Phase.failed : _Phase.received;
    });
    widget.onResult(image != null);
  }

  @override
  Widget build(BuildContext context) {
    final accent = widget.accent;
    final failed = _phase == _Phase.failed;
    final status = switch (_phase) {
      _Phase.preview => widget.send == null ? '离线本地预览' : '点表情发送',
      _Phase.sending => '正在发送',
      _Phase.received => 'MCP 已回传',
      _Phase.failed => '失败，点表情重试',
    };
    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Semantics(
          image: true,
          label: '虚拟屏 · ${_mood.label} · ${_frame == null ? "本地预览" : "MCP 回传"}',
          child: ClipRRect(
            borderRadius: BorderRadius.circular(12),
            child: AspectRatio(
              aspectRatio: 320 / 172,
              child: _frame == null
                  ? CustomPaint(painter: _PixelCat(_mood))
                  : RawImage(
                      image: _frame,
                      fit: BoxFit.contain,
                      filterQuality: FilterQuality.none,
                    ),
            ),
          ),
        ),
        const SizedBox(height: 10),
        Row(
          spacing: 6,
          children: [
            for (final mood in _Mood.values) Expanded(child: _choice(mood)),
          ],
        ),
        const SizedBox(height: 8),
        Semantics(
          liveRegion: true,
          child: Row(
            mainAxisAlignment: MainAxisAlignment.center,
            spacing: 6,
            children: [
              if (_phase == _Phase.sending)
                CupertinoActivityIndicator(color: accent, radius: 6)
              else
                Icon(
                  failed
                      ? CupertinoIcons.exclamationmark_triangle_fill
                      : _frame == null
                          ? CupertinoIcons.tv
                          : CupertinoIcons.check_mark_circled_solid,
                  size: 14,
                  color: failed ? const Color(0xffffb579) : accent,
                ),
              Flexible(
                child: Text(
                  '虚拟屏 · $status',
                  style: TextStyle(
                    fontSize: 12,
                    color: failed
                        ? const Color(0xffffb579)
                        : const Color(0xffafc4dc),
                  ),
                ),
              ),
            ],
          ),
        ),
      ],
    );
  }

  Widget _choice(_Mood mood) {
    final selected = mood == _mood;
    final accent = widget.accent;
    return Semantics(
      selected: selected,
      child: CupertinoButton(
        onPressed: _phase == _Phase.sending ? null : () => _choose(mood),
        minimumSize: Size.zero,
        padding: EdgeInsets.zero,
        child: AnimatedContainer(
          duration: const Duration(milliseconds: 170),
          constraints: const BoxConstraints(minHeight: 42),
          decoration: BoxDecoration(
            color: accent.withValues(alpha: selected ? 0.12 : 0.035),
            borderRadius: BorderRadius.circular(10),
            border: Border.all(
                color: accent.withValues(alpha: selected ? 0.64 : 0.14)),
          ),
          child: Row(
            mainAxisAlignment: MainAxisAlignment.center,
            spacing: 5,
            children: [
              Icon(mood.icon, size: 15, color: mood.color),
              Flexible(
                child: Text(
                  mood.label,
                  style: TextStyle(
                    fontSize: 12,
                    fontWeight: selected ? FontWeight.w600 : FontWeight.w400,
                    color: selected ? accent : const Color(0xffd2dfef),
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

// The same 40 × 21 sprite grid, 8 px cells and 2 px inset as START.html.
class _PixelCat extends CustomPainter {
  const _PixelCat(this.mood);
  final _Mood mood;

  static const _palette = {
    '.': Color(0xff0b2130),
    'k': Color(0xff132736),
    'm': Color(0xff64c5ce),
    'c': Color(0xffb1f3e6),
    'w': Color(0xffffefc5),
    'g': Color(0xffffc471),
    'o': Color(0xffec8752),
    'p': Color(0xfffc7975),
    'b': Color(0xff6fdcb6),
    'h': Color(0xffff536f),
  };

  static const _cat = [
    '........................................',
    '........................................',
    '............gg..........c.gg...m........',
    '...c.......gwwg..........gwwg...........',
    '..ccc......gwowggggggggggwowg...........',
    '...c.......gwpooggggggggoopwg...........',
    '...........gwoogggoggoogggowg...........',
    '.........gggggggggoggooggggggg..........',
    '..........gggggggggggggggggggg....b.....',
    '..........gggggggggggggggggggg..........',
    '..........gggggggggggggggggggg..........',
    '..........gggggggggkkggggggggg..........',
    '....c...wwwwooopwwwkkwwwpooowwww........',
    '...........gowwwwwkwwkwwwwwog...........',
    '.........ww.wwwwwwwwwwwwwwww.ww...g.....',
    '......m......owwwwwwwwwwwwo......ggg....',
    '.............gggwwwwwwwwggg.......g.....',
    '............gwwwgwwwwwwgwwwg........c...',
    '............owwwoooooooowwwo............',
    '..........mmmmmmmmmmmmmmmmmmmmm.........',
    '.............mmmmmmmmmmmmmmm............',
  ];

  static const _heart = [' h h', 'hhhhh', ' hhh', '  h'];
  static const _faces = {
    _Mood.love: [
      (12, 7, _heart),
      (23, 7, _heart),
      (31, 3, [' p p', 'ppppp', ' ppp', '  p']),
      (5, 8, ['p p', 'ppp', ' p']),
    ],
    _Mood.happy: [
      (14, 8, [' k', 'k k']),
      (23, 8, [' k', 'k k']),
      (31, 3, ['    g', '  gg', '    g']),
      (14, 12, ['pp']),
      (24, 12, ['pp']),
    ],
    _Mood.sleep: [
      (13, 9, ['k  k', ' kk']),
      (23, 9, ['k  k', ' kk']),
      (18, 11, ['wwww', 'wkkw', 'wkkw']),
      (30, 5, ['ccc', ' c', 'ccc']),
      (34, 1, ['bbbb', '  b', ' b', 'bbbb']),
    ],
  };

  @override
  void paint(Canvas canvas, Size size) {
    final brush = Paint()..isAntiAlias = false;
    canvas.drawRect(Offset.zero & size, brush..color = _palette['.']!);
    canvas.save();
    canvas.scale(size.width / 320, size.height / 172);

    void draw(int left, int top, List<String> rows) {
      for (var j = 0; j < rows.length; j++) {
        for (var i = 0; i < rows[j].length; i++) {
          final symbol = rows[j][i];
          if (symbol == '.' || symbol == ' ') continue;
          final pixel =
              Rect.fromLTWH((left + i) * 8.0, 2 + (top + j) * 8.0, 8, 8);
          canvas.drawRect(pixel, brush..color = _palette[symbol]!);
        }
      }
    }

    draw(0, 0, _cat);
    for (final (left, top, rows) in _faces[mood]!) {
      draw(left, top, rows);
    }
    canvas.restore();
  }

  @override
  bool shouldRepaint(_PixelCat oldDelegate) => mood != oldDelegate.mood;
}
