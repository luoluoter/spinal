import 'dart:math' as math;
import 'package:flutter/widgets.dart';

const cyan = Color(0xff6be3ff),
    jade = Color(0xff62f5c4),
    purple = Color(0xffb59aff),
    gold = Color(0xffffc97b),
    rose = Color(0xffff93b2),
    blue = Color(0xff82aaff);
const paper = Color(0xffeef6ff), mist = Color(0xff9cacc9);
const tau = math.pi * 2;

Paint _stroke(Color c, [double width = 1]) => Paint()
  ..style = PaintingStyle.stroke
  ..color = c
  ..strokeWidth = width
  ..strokeCap = StrokeCap.round;
void _aura(Canvas c, Offset p, double r, Color color) {
  final rect = Rect.fromCircle(center: p, radius: r);
  c.drawCircle(
      p,
      r,
      Paint()
        ..shader = RadialGradient(colors: [
          color,
          color.withValues(alpha: color.a * .45),
          color.withValues(alpha: 0)
        ]).createShader(rect));
}

/// A fixed, seeded star field. Kept separate from moving paths so an idle
/// window never needs to generate new stars or redraw the nebula.
class Firmament extends CustomPainter {
  const Firmament(this.deep);
  final bool deep;
  @override
  void paint(Canvas c, Size s) {
    final o = s.center(Offset.zero);
    final unit = s.shortestSide;
    c.drawColor(deep ? const Color(0xff031310) : const Color(0xff060a18),
        BlendMode.src);
    _aura(c, o + Offset(-unit * .23, -unit * .13), unit * .79,
        (deep ? jade : blue).withValues(alpha: .12));
    _aura(c, o + Offset(unit * .48, unit * .1), unit * .66,
        (deep ? gold : purple).withValues(alpha: .09));
    final rnd = math.Random(18);
    final brush = Paint();
    for (int i = 0; i < (s.width * s.height / 390).clamp(680, 4900); i++) {
      final p = Offset(rnd.nextDouble() * s.width, rnd.nextDouble() * s.height);
      final v = rnd.nextDouble();
      final tint = deep
          ? jade
          : i.isEven
              ? cyan
              : purple;
      brush.color = Color.lerp(tint, paper, v)!
          .withValues(alpha: .06 + .57 * math.pow(v, 5));
      c.drawCircle(p, .3 + .75 * math.pow(v, 4), brush);
      if (v > .989) {
        _aura(c, p, 9, tint.withValues(alpha: .26));
        final pen = _stroke(brush.color, .7);
        c.drawLine(p - const Offset(3, 0), p + const Offset(3, 0), pen);
        c.drawLine(p - const Offset(0, 4), p + const Offset(0, 4), pen);
      }
    }
    if (deep) {
      for (int i = 0; i < 12; i++) {
        final dx = (i < 6 ? 0.0 : s.width), dir = i < 6 ? 1 : -1;
        final y = s.height * (.12 + (i % 6) * .17);
        final path = Path()
          ..moveTo(dx, y)
          ..relativeCubicTo(dir * 130, -88, dir * 110, 106, dir * 230, -22);
        c.drawPath(path, _stroke(jade.withValues(alpha: .08), 4));
        c.drawPath(path, _stroke(jade.withValues(alpha: .14), .8));
      }
    }
  }

  @override
  bool shouldRepaint(Firmament old) => old.deep != deep;
}

typedef Ray = ({Offset end, Color color, bool quiet});
Path _route(Offset from, Offset to, bool deep) {
  final v = to - from;
  final bend = Offset(-v.dy, v.dx);
  final mid = from + v * .5 + bend * .14;
  final path = Path()..moveTo(from.dx, from.dy);
  if (!deep) return path..quadraticBezierTo(mid.dx, mid.dy, to.dx, to.dy);
  final a = from + v * .42 + bend * .35, b = from + v * .52 - bend * .32;
  return path..cubicTo(a.dx, a.dy, b.dx, b.dy, to.dx, to.dy);
}

class Astrolabe extends CustomPainter {
  Astrolabe(this.origin, this.rx, this.ry, this.rays, this.deep, this.accent,
      {this.focus = false});
  final Offset origin;
  final double rx, ry;
  final List<Ray> rays;
  final bool deep, focus;
  final Color accent;
  @override
  void paint(Canvas c, Size s) {
    final pen = _stroke(accent.withValues(alpha: .17), .8);
    _aura(c, origin, ry * 1.16, accent.withValues(alpha: .065));
    if (!deep) {
      for (final scale in [.68, 1.0, 1.24]) {
        final oval = Rect.fromCenter(
            center: origin, width: rx * 2 * scale, height: ry * 2 * scale);
        final a = scale == 1.0 ? .22 : .104;
        pen.color = accent.withValues(alpha: a);
        c.drawOval(oval, pen);
        for (int i = 0; i < 120; i++) {
          final rad = tau * i / 120;
          final unit = Offset.fromDirection(rad);
          final p = origin + Offset(unit.dx * rx, unit.dy * ry) * scale;
          if (i % 15 == 0 && scale != 1) {
            c.drawCircle(p, 2.5, pen..color = accent.withValues(alpha: .41));
            pen.color = accent.withValues(alpha: a);
          }
          if (scale == 1.0) c.drawLine(p, p + unit * (i % 5 == 0 ? 7 : 3), pen);
        }
      }
    }
    for (final ray in rays) {
      final path = _route(origin, ray.end, deep);
      final color = ray.color;
      final amount = ray.quiet ? .22 : .57;
      c.drawPath(
          path, _stroke(color.withValues(alpha: amount * .09), deep ? 8 : 4));
      if (ray.quiet) {
        final metric = path.computeMetrics().firstOrNull;
        if (metric != null)
          for (double t = 0; t < metric.length; t += 8) {
            c.drawPath(metric.extractPath(t, t + 4),
                _stroke(color.withValues(alpha: amount)));
          }
      } else {
        c.drawPath(path, _stroke(color.withValues(alpha: amount), 1.1));
        final mark = path.computeMetrics().firstOrNull;
        if (mark != null) {
          final p = mark.getTangentForOffset(mark.length * .66)?.position;
          if (p != null) {
            c.drawCircle(p, 2, Paint()..color = color);
            _aura(c, p, 7, color.withValues(alpha: .3));
          }
        }
      }
    }
    if (!focus) {
      for (int i = 0; i < 90; i++) {
        final a = i * tau / 90;
        final start = origin + Offset.fromDirection(a, 83);
        c.drawLine(start, start + Offset.fromDirection(a, i % 5 == 0 ? 6 : 2),
            _stroke(accent.withValues(alpha: .32)));
      }
    }
  }

  @override
  bool shouldRepaint(Astrolabe old) =>
      origin != old.origin ||
      rx != old.rx ||
      ry != old.ry ||
      rays != old.rays ||
      accent != old.accent ||
      focus != old.focus;
}

/// Only actual messages (or explicit sandbox actions) fire this animation.
class Trace extends CustomPainter {
  Trace(
      this.origin, this.end, this.deep, this.color, this.progress, this.inbound)
      : super(repaint: progress);
  final Offset origin, end;
  final Color color;
  final bool deep, inbound;
  final Animation<double> progress;
  @override
  void paint(Canvas c, Size s) {
    final metric = _route(origin, end, deep).computeMetrics().firstOrNull;
    if (metric == null || progress.isCompleted) return;
    for (int i = 0; i < 28; i++) {
      final u = progress.value - i * .008;
      if (u < 0) break;
      final p = metric
          .getTangentForOffset(metric.length * (inbound ? 1 - u : u))
          ?.position;
      if (p == null) continue;
      c.drawCircle(
          p,
          (28 - i) * .12,
          Paint()
            ..color = Color.lerp(paper, color, i * .16)!
                .withValues(alpha: 1 - i / 28));
      if (i == 0) _aura(c, p, 16, color.withValues(alpha: .55));
    }
  }

  @override
  bool shouldRepaint(Trace old) =>
      origin != old.origin ||
      end != old.end ||
      color != old.color ||
      deep != old.deep ||
      inbound != old.inbound;
}

class Medallion extends CustomPainter {
  const Medallion(this.color, this.deep,
      {this.core = false, this.active = false});
  final Color color;
  final bool deep, core, active;
  @override
  void paint(Canvas c, Size s) {
    final o = s.center(Offset.zero), r = s.width / 2;
    _aura(c, o, r * 2.0, color.withValues(alpha: core || active ? .42 : .23));
    final rect = Rect.fromCircle(center: o, radius: r);
    final paint = Paint()
      ..shader = RadialGradient(
          center: const Alignment(-.34, -.56),
          radius: .9,
          colors: [
            Color.lerp(const Color(0xff081325), color, core ? .44 : .28)!,
            deep ? const Color(0xff041b18) : const Color(0xff0a152a),
            Color.lerp(const Color(0xff0e1732), color, .29)!
          ],
          stops: const [
            0,
            .76,
            1
          ]).createShader(rect);
    c.drawCircle(o, r, paint);
    c.drawCircle(o, r, _stroke(color.withValues(alpha: .86), 1.2));
    final pen = _stroke(color.withValues(alpha: .38));
    if (deep) {
      final path = Path();
      for (int i = 0; i <= 144; i++) {
        final a = tau * i / 144;
        final p = o + Offset.fromDirection(a, r + 5 + math.sin(a * 8) * 3);
        if (i == 0) {
          path.moveTo(p.dx, p.dy);
        } else {
          path.lineTo(p.dx, p.dy);
        }
      }
      c.drawPath(path, pen);
    } else {
      c.drawCircle(o, r + 5, pen);
      for (int i = 0; i < 3; i++) {
        final a = i * tau / 3 - 1.5;
        c.drawArc(
            rect.inflate(5), a, .55, false, _stroke(color, core ? 2.2 : 1.45));
        if (core) {
          c.drawArc(rect.inflate(12), a + .45, 1.3, false, pen);
          c.drawCircle(o + Offset.fromDirection(a + .45, r + 12), 2.6,
              Paint()..color = color);
        }
      }
    }
    if (core) {
      c.drawCircle(o, r - 6, pen);
      c.drawArc(rect.deflate(2), -2.8, 1.88, false,
          _stroke(paper.withValues(alpha: .75), 1.6));
    }
  }

  @override
  bool shouldRepaint(Medallion old) =>
      color != old.color ||
      core != old.core ||
      active != old.active ||
      deep != old.deep;
}

class Helix extends CustomPainter {
  const Helix(this.color);
  final Color color;
  @override
  void paint(Canvas c, Size s) {
    c.translate(s.width / 2, s.height / 2);
    c.rotate(.46);
    final d = s.width / 23;
    final left = Path(), right = Path();
    for (int i = 0; i <= 48; i++) {
      final y = (i / 48 - .5) * s.height;
      final x = s.width * .34 * math.cos(i * tau / 48);
      if (i == 0) {
        left.moveTo(x, y);
        right.moveTo(-x, y);
      } else {
        left.lineTo(x, y);
        right.lineTo(-x, y);
      }
      if (i % 4 == 0 && i > 0 && i < 48) {
        c.drawLine(Offset(-x, y), Offset(x, y),
            _stroke(color.withValues(alpha: .83), d * .8));
        c.drawCircle(Offset(x, y), d, Paint()..color = paper);
      }
    }
    c.drawPath(left, _stroke(paper, d * 1.35));
    c.drawPath(right, _stroke(color, d * 1.35));
  }

  @override
  bool shouldRepaint(Helix old) => color != old.color;
}
