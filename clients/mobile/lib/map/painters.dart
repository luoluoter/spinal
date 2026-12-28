import 'dart:math' as math;
import 'dart:ui' show ClipOp;
import 'package:flutter/foundation.dart';
import 'package:flutter/widgets.dart';

class NodeSeal extends CustomPainter {
  NodeSeal(this.color, this.abyss, this.hot);
  final Color color;
  final bool abyss, hot;
  @override
  void paint(Canvas c, Size s) {
    final o = s.center(Offset.zero), r = s.width / 2;
    c.drawCircle(
        o,
        r * 1.35,
        Paint()
          ..shader = RadialGradient(colors: [
            color.withValues(alpha: hot ? 0.5 : .2),
            color.withValues(alpha: 0)
          ]).createShader(Rect.fromCircle(center: o, radius: r * 1.35)));
    final path = Path();
    for (int i = 0; i < 120; i++) {
      final a = i * math.pi / 60;
      final p = o +
          Offset.fromDirection(
              a, r * (abyss ? 0.91 + .07 * math.sin(7 * a) : .88));
      if (i == 0) {
        path.moveTo(p.dx, p.dy);
      } else {
        path.lineTo(p.dx, p.dy);
      }
    }
    path.close();
    c.drawPath(
        path,
        Paint()
          ..color = hot
              ? color
              : abyss
                  ? const Color(0xff122d25)
                  : const Color(0xff0c2237));
    final pen = Paint()
      ..color = color
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1.2;
    c.drawPath(path, pen);
    for (int i = 0; i < 4; i++) {
      c.drawArc(Rect.fromCircle(center: o, radius: r + 1),
          i * math.pi / 2 + .12, .62, false, pen);
    }
  }

  @override
  bool shouldRepaint(NodeSeal old) =>
      old.hot != hot || old.color != color || old.abyss != abyss;
}

class OrbitSky extends CustomPainter {
  OrbitSky(this.pulse, this.color, this.abyss, this.o, this.links, this.detail,
      {this.quiet = false})
      : super(repaint: pulse);
  final Animation<double> pulse;
  final Color color;
  final bool abyss;
  final Offset o;
  final List<Offset> links;
  final bool detail, quiet;
  @override
  void paint(Canvas c, Size size) {
    final t = pulse.value * math.pi * 2;
    final r = size.shortestSide;
    final pen = Paint();
    c.drawCircle(
        o,
        r,
        pen
          ..shader = RadialGradient(colors: [
            color.withValues(alpha: .16),
            color.withValues(alpha: 0)
          ]).createShader(Rect.fromCircle(center: o, radius: r)));
    pen.shader = null;
    if (abyss) {
      // Tapered fronds follow the focused organ.
      for (int i = 0; i < 16; i++) {
        final angle = i * math.pi / 8 + .08 * math.sin(t + i);
        final arm = Path();
        for (int j = 0; j <= 60; j++) {
          final f = (j <= 30 ? j : 60 - j) / 30;
          final tangent = angle + .4 * math.sin(f * 6 + t + i) * f;
          final p = o +
              Offset.fromDirection(
                  tangent, r * (.08 + f * (.52 + .21 * math.cos(i)))) +
              Offset.fromDirection(tangent + math.pi / 2,
                  (j <= 30 ? 1 : -1) * r * .025 * (1 - f));
          if (j == 0) {
            arm.moveTo(p.dx, p.dy);
          } else {
            arm.lineTo(p.dx, p.dy);
          }
        }
        c.drawPath(arm, pen..color = color.withValues(alpha: .078));
      }
    } else {
      for (final side in [-1, 1]) {
        final center = o + Offset(side * r * .38, -side * r * .42);
        final hue =
            side == 1 ? const Color(0xff7064ed) : const Color(0xff108cbe);
        c.drawCircle(
            center,
            r * .86,
            pen
              ..shader = RadialGradient(colors: [
                hue.withValues(alpha: .21),
                hue.withValues(alpha: 0)
              ]).createShader(
                  Rect.fromCircle(center: center, radius: r * .86)));
      }
      pen.shader = null;
    }
    final rand = math.Random(57);
    for (int i = 0; i < 160; i++) {
      final p = Offset(
          rand.nextDouble() * size.width, rand.nextDouble() * size.height);
      c.drawCircle(p, rand.nextDouble() * 1.25,
          pen..color = color.withValues(alpha: .29 + .22 * math.sin(t + i)));
    }
    pen.style = PaintingStyle.stroke;
    for (int i = 1; i <= 6; i++) {
      final d = r * (.09 + i * .105);
      c.save();
      c.translate(o.dx, o.dy);
      c.rotate(-.42 + .024 * math.sin(t + i));
      final oval =
          Rect.fromCenter(center: Offset.zero, width: 2 * d, height: d * 2.38);
      c.drawOval(
          oval,
          pen
            ..strokeWidth = .7
            ..color = color.withValues(alpha: .14));
      c.drawArc(
          oval, t + i, .3, false, pen..color = color.withValues(alpha: .5));
      c.restore();
    }
    if (detail) {
      c.save();
      c.clipRect(
          Rect.fromLTRB(0, size.height * .31, size.width, size.height * .625),
          clipOp: ClipOp.difference);
    }
    for (final end in links) {
      final v = end - o;
      final count = abyss ? 5 : 1;
      for (int i = 0; i < count; i++) {
        final path = _nerve(o, end, abyss, t, i);
        c.drawPath(
            path,
            pen
              ..style = PaintingStyle.stroke
              ..color = color.withValues(alpha: abyss ? 0.26 : .48)
              ..strokeWidth = abyss ? 1.6 : 1);
        if (!quiet && i == 0) {
          final u = (pulse.value * 4 + v.distance * .007) % 1;
          final metric = path.computeMetrics().first;
          final p = metric.getTangentForOffset(metric.length * u)!.position;
          c.drawCircle(
              p,
              2,
              pen
                ..style = PaintingStyle.fill
                ..color = color);
        }
      }
    }
    if (detail) c.restore();
  }

  @override
  bool shouldRepaint(OrbitSky old) =>
      quiet != old.quiet ||
      o != old.o ||
      color != old.color ||
      !listEquals(links, old.links);
}

Path _nerve(Offset o, Offset end, bool abyss, double t, int i) {
  final v = end - o, n = Offset(-v.dy, v.dx);
  final bend = abyss ? .32 * math.sin(t + i + v.dx) : .09;
  final a = o + v * .3 + n * bend, b = o + v * .7 - n * bend;
  return Path()
    ..moveTo(o.dx, o.dy)
    ..cubicTo(a.dx, a.dy, b.dx, b.dy, end.dx, end.dy);
}

class SignalPainter extends CustomPainter {
  SignalPainter(this.pulse, this.flight, this.hub, this.ends, this.abyss,
      this.color, this.phase)
      : super(repaint: Listenable.merge([pulse, flight]));
  final Animation<double> pulse, flight;
  final Offset hub;
  final List<Offset> ends;
  final bool abyss;
  final Color color;
  final String phase;
  @override
  void paint(Canvas canvas, Size size) {
    final t = pulse.value * 2 * math.pi;
    final returning = flight.status == AnimationStatus.reverse ||
        flight.status == AnimationStatus.dismissed;
    final hue = returning ? const Color(0xffbcffab) : color;
    final pen = Paint()..strokeCap = StrokeCap.round;
    final paths = [for (final end in ends) _nerve(hub, end, abyss, t, 0)];
    final metrics = [for (final path in paths) path.computeMetrics().first];
    for (final line in paths) {
      canvas.drawPath(
          line,
          pen
            ..style = PaintingStyle.stroke
            ..strokeWidth = 2
            ..color = hue.withValues(alpha: .45));
    }
    pen.style = PaintingStyle.fill;
    for (int j = 12; j >= 0; j--) {
      final u =
          (flight.value + (returning ? 1 : -1) * j * .012).clamp(0.0, 1.0);
      final path = metrics[u < .5 ? 0 : 1];
      final pos =
          path.getTangentForOffset(path.length * (2 * u - 1).abs())!.position;
      if (j == 0) {
        canvas.drawCircle(pos, 10, pen..color = hue.withValues(alpha: .25));
        if (flight.status == AnimationStatus.completed ||
            flight.status == AnimationStatus.dismissed) {
          canvas.drawCircle(
              pos,
              30 + 3 * math.sin(t * 12),
              pen
                ..style = PaintingStyle.stroke
                ..strokeWidth = 2
                ..color = hue);
        }
      }
      canvas.drawCircle(
          pos,
          4 - j * .25,
          pen
            ..style = PaintingStyle.fill
            ..color = hue.withValues(alpha: 1 - j / 13));
    }
  }

  @override
  bool shouldRepaint(SignalPainter old) => true;
}
