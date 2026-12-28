import 'dart:math' as math;
import 'package:flutter/widgets.dart';
import 'neural_map.dart';
import 'painters.dart';

/// Portrait scene with a focused ring, nested commands and optional signal.
class CompactOrbit extends StatelessWidget {
  const CompactOrbit(
      {super.key,
      required this.size,
      required this.root,
      required this.visible,
      required this.commands,
      required this.index,
      required this.which,
      required this.asking,
      required this.cloud,
      required this.locked,
      required this.abyss,
      required this.pulse,
      required this.flight,
      required this.phase,
      required this.light,
      required this.gold,
      required this.ink,
      required this.pan,
      required this.zoom,
      required this.onViewport,
      required this.back,
      required this.details,
      required this.hud,
      this.reserve});
  final Size size;
  final List<OrbitNode> root, visible, commands;
  final int index, which;
  final bool asking, cloud, locked, abyss;
  final Animation<double> pulse, flight;
  final String phase;
  final Color light, gold, ink;
  final Offset pan;
  final double zoom;
  final void Function(Offset, double) onViewport;
  final VoidCallback back;
  final Widget Function(double, double) details;
  final List<Widget> Function(double) hud;
  final Widget Function(Widget)? reserve;
  OrbitNode collapse(OrbitNode n, [String note = '']) =>
      (id: n.id, name: n.name, icon: n.icon, note: note, tap: back);
  @override
  Widget build(BuildContext context) {
    final expanded = index >= 0 && !asking;
    final detail = which >= 0;
    final w = size.width, h = size.height;
    final mapHeight = (h * .42).clamp(184.0, 236.0);
    final center = Offset(w * .5, asking ? mapHeight * .43 : h * .46);
    final rx = math.min(w * .345, 215.0), ry = math.min(h * .285, 260.0);
    Offset ring(int i, int count) => orbitPosition(i, count, rx, ry);
    final points = [
      Offset.zero,
      if (asking) ...[
        Offset(49 - w / 2, 18),
        Offset(w / 2 - 49, 18)
      ] else if (cloud) ...[
        for (int i = 0; i < root.length - 1; i++)
          orbitPosition(i, root.length - 1, rx, ry, start: -2.35)
      ] else ...[
        Offset(-rx * .68, -ry * .79),
        Offset(rx * .73, -ry * .86),
        Offset(0, ry * .83),
        Offset(rx * .92, ry * .39),
        Offset(-rx * .92, ry * .39)
      ]
    ];
    final anchor = expanded ? points[index] : Offset.zero;
    final drift = asking
        ? Offset.zero
        : expanded
            ? -anchor * 1.24
            : pan;
    final scale = asking ? 1.0 : zoom;
    final offset = detail
        ? Offset(0, -h * .255) - ring(which, visible.length)
        : Offset.zero;
    MapPoint star(OrbitNode n, Offset pos,
        {bool hot = false, bool dim = false, bool command = false}) {
      final color =
          n.note == '有更新' || n.note.contains('候选') || command ? gold : light;
      final brain = n.id == 'brain' && !cloud;
      final diameter = hot ? (brain ? 52.0 : 64.0) : 46.0;
      Widget wrap(Widget child) =>
          brain && reserve != null ? reserve!(child) : child;
      return MapPoint(
          n,
          pos,
          wrap(Column(children: [
            SizedBox(
                height: 66,
                child: Center(
                    child: CustomPaint(
                        painter: NodeSeal(color, abyss, hot),
                        child: SizedBox.square(
                            dimension: diameter,
                            child: Icon(n.icon,
                                color: hot ? ink : color,
                                size: hot ? 29 : 22))))),
            SizedBox(
                height: 16,
                child: FittedBox(
                    fit: BoxFit.scaleDown,
                    child: Text(n.name,
                        style: TextStyle(
                            fontWeight: FontWeight.w600,
                            fontSize: hot ? 15 : 13,
                            shadows: const [Shadow(blurRadius: 5)])))),
            if (n.note.isNotEmpty && !brain)
              SizedBox(
                  height: 14,
                  child: FittedBox(
                      fit: BoxFit.scaleDown,
                      child: Text(n.note,
                          style: TextStyle(color: color, fontSize: 11)))),
          ])),
          disabled: asking || dim || locked,
          opacity: dim ? (detail ? .045 : .13) : 1);
    }

    final base = center + drift + offset;
    final hub = expanded ? center + offset : base;
    final links = [
      if (!expanded)
        for (int i = 1; i < root.length; i++) base + points[i] * scale,
      if (expanded)
        for (int i = 0; i < visible.length; i++) hub + ring(i, visible.length)
    ];
    final targets = [
      for (int i = 0; i < commands.length; i++)
        Offset(w * (i + .5) / commands.length,
            h * (.70 + .055 * math.sin(math.pi * (i + .5) / commands.length)))
    ];

    return NeuralMap(
        center: center,
        pan: pan,
        zoom: zoom,
        bounds: Offset(rx, ry),
        onBackground: asking ? null : back,
        onViewport: asking || expanded || locked ? null : onViewport,
        backdrop: CustomPaint(
            painter: OrbitSky(
                pulse,
                light,
                abyss,
                detail ? Offset(w * .5, h * .205) : hub,
                detail ? targets : links,
                detail,
                quiet: asking || !cloud && !expanded),
            foregroundPainter: asking && phase.isNotEmpty
                ? SignalPainter(pulse, flight, hub, links, abyss,
                    phase == '未确认' ? gold : light, phase)
                : null),
        points: [
          for (int i = 0; i < root.length; i++)
            star(i == index ? collapse(root[i], '收起') : root[i],
                base + points[i] * (expanded ? 1.24 : scale),
                hot: asking
                    ? false
                    : expanded
                        ? i == index
                        : i == 0,
                dim: expanded && (i != index || detail)),
          for (int i = 0; i < visible.length; i++)
            star(i == which ? collapse(visible[i]) : visible[i],
                hub + ring(i, visible.length),
                hot: i == which, dim: detail && i != which),
          for (int i = 0; i < commands.length; i++)
            star(commands[i], targets[i], command: i == 0),
        ],
        overlays: [
          if (detail)
            Positioned(top: h * .32, left: w * .05, child: details(w, h)),
          ...hud(mapHeight)
        ]);
  }
}
