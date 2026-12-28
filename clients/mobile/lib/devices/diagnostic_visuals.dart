import 'dart:math' as math;

import 'package:flutter/widgets.dart';

class BoardAttitude extends StatelessWidget {
  const BoardAttitude({super.key, required this.acceleration});

  final List<int> acceleration;

  @override
  Widget build(BuildContext context) {
    final [x, y, z] = acceleration.take(3).toList();
    final roll = math.atan2(-y, -z);
    final pitch = math.atan2(x, math.sqrt(y * y + z * z));
    return Semantics(
      label:
          '重力倾角，横滚 ${(roll * 180 / math.pi).round()} 度，俯仰 ${(pitch * 180 / math.pi).round()} 度',
      child: SizedBox(
        height: 150,
        width: double.infinity,
        child: TweenAnimationBuilder<Offset>(
          tween: Tween(end: Offset(roll, pitch)),
          duration: const Duration(milliseconds: 300),
          curve: Curves.easeOut,
          builder: (context, angle, _) =>
              CustomPaint(painter: _BoardPainter(angle)),
        ),
      ),
    );
  }
}

class _BoardPainter extends CustomPainter {
  const _BoardPainter(this.angle);
  final Offset angle;

  @override
  void paint(Canvas canvas, Size size) {
    final center = Offset(size.width / 2, size.height / 2);
    final scale = math.min(size.width / 255, size.height / 138);
    final r = angle.dx;
    final p = angle.dy;
    (Offset, double) project(double x, double y, double z) {
      final x1 = x * math.cos(p) + z * math.sin(p);
      final z1 = -x * math.sin(p) + z * math.cos(p);
      final y1 = y * math.cos(r) - z1 * math.sin(r);
      final z2 = y * math.sin(r) + z1 * math.cos(r);
      // A fixed camera elevation makes the case thickness visible at rest.
      final depth = z2 * .91 + y1 * .41;
      final height = y1 * .91 - z2 * .41;
      final perspective = 280 / (280 - depth);
      return (center + Offset(x1, height) * (scale * perspective), depth);
    }

    final grid = Paint()..color = const Color(0x2842695d);
    for (var i = -3; i <= 3; i++) {
      final y = center.dy + 12 * i;
      canvas.drawLine(
          Offset(center.dx - 112, y), Offset(center.dx + 112, y), grid);
    }
    const vertices = [
      (-92.0, -44.0, -6.0),
      (92.0, -44.0, -6.0),
      (92.0, 44.0, -6.0),
      (-92.0, 44.0, -6.0),
      (-92.0, -44.0, 6.0),
      (92.0, -44.0, 6.0),
      (92.0, 44.0, 6.0),
      (-92.0, 44.0, 6.0),
    ];
    final projected = [for (final (x, y, z) in vertices) project(x, y, z)];
    const faces = [
      ([0, 1, 2, 3], Color(0xff1a3030)),
      ([0, 1, 5, 4], Color(0xff45645d)),
      ([1, 2, 6, 5], Color(0xff365952)),
      ([2, 3, 7, 6], Color(0xff45645d)),
      ([3, 0, 4, 7], Color(0xff365952)),
      ([4, 5, 6, 7], Color(0xff274f49)),
    ];
    final ordered = faces.toList()
      ..sort((a, b) {
        double depth(List<int> ids) =>
            ids.fold(0.0, (value, id) => value + projected[id].$2);
        return depth(a.$1).compareTo(depth(b.$1));
      });
    Path polygon(Iterable<Offset> points) =>
        Path()..addPolygon(points.toList(), true);
    for (final (ids, color) in ordered) {
      final path = polygon(ids.map((index) => projected[index].$1));
      canvas.drawPath(path, Paint()..color = color);
      canvas.drawPath(
          path,
          Paint()
            ..color = const Color(0xff81ae9f)
            ..style = PaintingStyle.stroke
            ..strokeWidth = .8);
      if (ids == faces.last.$1) {
        Path top(double left, double right, double top, double bottom) =>
            polygon([
              project(left, top, 6).$1,
              project(right, top, 6).$1,
              project(right, bottom, 6).$1,
              project(left, bottom, 6).$1,
            ]);
        canvas.drawPath(
            top(-80, 54, -34, 34), Paint()..color = const Color(0xff112c30));
        canvas.drawPath(
            top(-73, 47, -27, 27), Paint()..color = const Color(0xff1d4244));
        canvas.drawPath(
            top(62, 77, -24, -10), Paint()..color = const Color(0xffadf4cc));
        canvas.drawPath(
            top(62, 77, 10, 24), Paint()..color = const Color(0xff91b6e8));
      }
    }
  }

  @override
  bool shouldRepaint(_BoardPainter oldDelegate) => oldDelegate.angle != angle;
}

class DiagnosticMeter extends StatelessWidget {
  const DiagnosticMeter(
      {super.key, required this.fraction, required this.color});

  final double fraction;
  final Color color;

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.only(top: 10),
        child: ClipRRect(
          borderRadius: BorderRadius.circular(6),
          child: SizedBox(
            width: double.infinity,
            height: 10,
            child: ColoredBox(
              color: const Color(0xff25423e),
              child: Align(
                alignment: Alignment.centerLeft,
                child: FractionallySizedBox(
                  widthFactor: fraction.clamp(0, 1).toDouble(),
                  heightFactor: 1,
                  child: ColoredBox(color: color),
                ),
              ),
            ),
          ),
        ),
      );
}
