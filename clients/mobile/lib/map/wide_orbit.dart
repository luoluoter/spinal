import 'dart:math' as math;
import 'package:flutter/widgets.dart';
import 'neural_map.dart';
import 'sky.dart';

class Orb {
  const Orb(this.node, this.color, {this.quiet = false, this.wrap});
  final OrbitNode node;
  final Color color;
  final bool quiet;
  final Widget Function(Widget)? wrap;
}

/// A wide map keeps the entire overview alive behind the expanded ring.
/// The transform animates the line endpoints and the glyphs together.
class WideOrbit extends StatelessWidget {
  const WideOrbit(
      {super.key,
      required this.core,
      required this.branches,
      required this.satellites,
      required this.deep,
      required this.pan,
      required this.zoom,
      required this.onViewport,
      required this.back,
      required this.panelWidth,
      required this.flight,
      this.focus,
      this.selected,
      this.trace,
      this.inbound = false,
      this.failed = false});
  final Orb core;
  final List<Orb> branches, satellites;
  final String? focus, selected, trace;
  final bool deep, inbound, failed;
  final double panelWidth, zoom;
  final Offset pan;
  final void Function(Offset, double) onViewport;
  final VoidCallback back;
  final Animation<double> flight;
  @override
  Widget build(BuildContext context) => LayoutBuilder(builder: (context, box) {
        final size = box.biggest;
        final compact = size.height < 650 || size.width < 950;
        final center = size.center(const Offset(0, -14));
        final rx = math.min(size.width * .338, size.height * .56);
        final ry = math.min(size.height * .30, size.height * .5 - 115);
        final offsets = {
          core.node.id: Offset.zero,
          for (int i = 0; i < branches.length; i++)
            branches[i].node.id: orbitPosition(i, branches.length, rx, ry,
                start: -math.pi / 2 + math.pi / branches.length),
        };
        final active = offsets[focus] != null;
        final target = Offset((size.width - panelWidth) * .5, center.dy);
        final camera = active ? target - offsets[focus]! * 1.25 : center + pan;
        final end = Rect.fromLTWH(
            camera.dx, camera.dy, active ? 1.25 : zoom, active ? 1 : 0);
        final focusX =
            math.min((size.width - panelWidth) * .345, size.height * .39);
        final focusY = math.min(ry, focusX * .92);
        final tint = deep ? jade : cyan;
        return TweenAnimationBuilder<Rect?>(
            duration: Duration(
                milliseconds: MediaQuery.disableAnimationsOf(context)
                    ? 0
                    : active || pan == Offset.zero
                        ? 410
                        : 90),
            curve: Curves.easeOutCubic,
            tween: RectTween(begin: end, end: end),
            builder: (context, rect, _) {
              final o = rect!.topLeft;
              final z = rect.width;
              final positions = {
                for (final e in offsets.entries) e.key: o + e.value * z
              };
              final hub = positions[focus] ?? o;
              final entries = [...branches, core];
              final rays = <Ray>[
                for (final orb in branches)
                  (
                    end: positions[orb.node.id]!,
                    color: orb.color,
                    quiet: orb.quiet
                  )
              ];
              final local = <Ray>[];
              for (int i = 0; i < satellites.length; i++) {
                final child = satellites[i];
                final p = hub +
                    orbitPosition(i, satellites.length, focusX, focusY,
                            start: satellites.length == 2 ? 0 : -math.pi / 2) *
                        (.55 + .45 * rect.height);
                positions[child.node.id] = p;
                local.add((end: p, color: child.color, quiet: child.quiet));
              }
              final traced = positions[trace];
              final points = <MapPoint>[];
              void place(Orb orb, {bool satellite = false}) {
                final n = orb.node;
                final dim = active && !satellite && n.id != focus;
                final big = n.id == core.node.id || n.id == focus;
                final selectedHere = selected == n.id;
                final diameter = big
                    ? (compact ? 78.0 : 96.0)
                    : satellite
                        ? (compact ? 42.0 : 52.0)
                        : (compact ? 50.0 : 62.0);
                final width = big
                    ? 164.0
                    : satellite
                        ? (compact ? 106.0 : 128.0)
                        : (compact ? 122.0 : 156.0);
                final color =
                    deep ? Color.lerp(orb.color, jade, .48)! : orb.color;
                final label = TextStyle(
                    color: selectedHere ? color : paper,
                    fontWeight: FontWeight.w600,
                    fontSize: big
                        ? 19
                        : satellite
                            ? 14
                            : compact
                                ? 14
                                : 16,
                    shadows: const [
                      Shadow(color: Color(0xff020819), blurRadius: 5)
                    ]);
                final face = Column(children: [
                  SizedBox.square(
                      dimension: diameter,
                      child: CustomPaint(
                          painter: Medallion(color, deep,
                              core: big, active: selectedHere),
                          child: Center(
                              child: n.id == core.node.id
                                  ? CustomPaint(
                                      size:
                                          Size(diameter * .48, diameter * .54),
                                      painter: Helix(tint))
                                  : Icon(n.icon,
                                      color: Color.lerp(color, paper, .22),
                                      size: diameter * .49)))),
                  SizedBox(height: big ? 21 : 13),
                  Text(n.name,
                      style: label,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis),
                  const SizedBox(height: 3),
                  if (n.note.isNotEmpty)
                    Text(n.note,
                        style: TextStyle(
                            fontSize: compact ? 11.5 : 12.5,
                            color: orb.quiet ? mist : color),
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis),
                ]);
                points.add(MapPoint(
                    n, positions[n.id]!, orb.wrap?.call(face) ?? face,
                    extent: Size(width, diameter + (big ? 86 : 61)),
                    anchor: Offset(width / 2, diameter / 2),
                    opacity: dim ? .14 : 1,
                    disabled: dim));
              }

              for (final e in entries) place(e);
              for (final e in satellites) place(e, satellite: true);
              return NeuralMap(
                  points: points,
                  center: center,
                  pan: pan,
                  zoom: zoom,
                  bounds: Offset(size.width * .8, size.height * .8),
                  minZoom: .68,
                  maxZoom: 2.1,
                  duration: Duration.zero,
                  onViewport: active ? null : onViewport,
                  onBackground: back,
                  backdrop: Stack(fit: StackFit.expand, children: [
                    RepaintBoundary(
                        child: CustomPaint(painter: Firmament(deep))),
                    Opacity(
                        opacity: 1 - .88 * rect.height,
                        child: CustomPaint(
                            painter: Astrolabe(
                                o, rx * z, ry * z, rays, deep, tint))),
                    if (active && satellites.isNotEmpty)
                      CustomPaint(
                          painter: Astrolabe(hub, focusX, focusY, local, deep,
                              satellites.first.color,
                              focus: true)),
                    if (traced != null)
                      CustomPaint(
                          painter: Trace(
                              satellites.any((e) => e.node.id == trace)
                                  ? hub
                                  : o,
                              traced,
                              deep,
                              failed ? rose : tint,
                              flight,
                              inbound))
                  ]));
            });
      });
}
