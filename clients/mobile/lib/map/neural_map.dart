import 'dart:math' as math;
import 'package:flutter/gestures.dart';
import 'package:flutter/services.dart';
import 'package:flutter/widgets.dart';

typedef OrbitNode = ({
  String id,
  String name,
  IconData icon,
  String note,
  VoidCallback tap
});

/// The anchor (usually the icon center) stays on the map even if the
/// hit target also includes a label, status or a custom interaction.
class MapPoint {
  const MapPoint(
    this.node,
    this.position,
    this.child, {
    this.extent = const Size(90, 96),
    this.anchor = const Offset(45, 34),
    this.opacity = 1,
    this.disabled = false,
  });
  final OrbitNode node;
  final Offset position, anchor;
  final Widget child;
  final Size extent;
  final double opacity;
  final bool disabled;
}

Offset orbitPosition(int i, int count, double rx, double ry,
    {double start = -math.pi / 2}) {
  final a = start + i * math.pi * 2 / count;
  return Offset(rx * math.cos(a), ry * math.sin(a));
}

/// Shared map surface. The host provides a scene in logical pixels and owns
/// camera state so navigating back can restore the exact overview.
class NeuralMap extends StatefulWidget {
  const NeuralMap(
      {super.key,
      required this.points,
      required this.backdrop,
      required this.center,
      required this.pan,
      required this.zoom,
      required this.bounds,
      this.onViewport,
      this.onBackground,
      this.overlays = const [],
      this.minZoom = .75,
      this.maxZoom = 1.6,
      this.duration = const Duration(milliseconds: 480)});
  final List<MapPoint> points;
  final Widget backdrop;
  final List<Widget> overlays;
  final Offset center, pan, bounds;
  final double zoom, minZoom, maxZoom;
  final Duration duration;
  final void Function(Offset, double)? onViewport;
  final VoidCallback? onBackground;
  @override
  State<NeuralMap> createState() => _NeuralMapState();
}

class _NeuralMapState extends State<NeuralMap> {
  late Offset origin;
  late double initial;
  void move(Offset focal, Offset anchor, double scale) {
    final z = scale.clamp(widget.minZoom, widget.maxZoom);
    final p = focal - widget.center - anchor * z;
    final b = widget.bounds;
    widget.onViewport
        ?.call(Offset(p.dx.clamp(-b.dx, b.dx), p.dy.clamp(-b.dy, b.dy)), z);
  }

  Offset world(Offset position) =>
      (position - widget.pan - widget.center) / widget.zoom;

  @override
  Widget build(BuildContext context) =>
      Stack(clipBehavior: Clip.hardEdge, children: [
        Positioned.fill(
            child: Listener(
                onPointerSignal: (event) {
                  if (widget.onViewport == null || event is! PointerScrollEvent)
                    return;
                  final focal = event.localPosition;
                  final dy = event.scrollDelta.dy;
                  GestureBinding.instance.pointerSignalResolver.register(event,
                      (_) {
                    if (mounted)
                      move(focal, world(focal),
                          widget.zoom * math.exp(-dy * .0018));
                  });
                },
                child: Stack(fit: StackFit.expand, children: [
                  GestureDetector(
                      behavior: HitTestBehavior.opaque,
                      onTap: widget.onBackground,
                      onScaleStart: (d) {
                        origin = world(d.localFocalPoint);
                        initial = widget.zoom;
                      },
                      onScaleUpdate: (d) =>
                          move(d.localFocalPoint, origin, initial * d.scale),
                      child: RepaintBoundary(child: widget.backdrop)),
                  for (final p in widget.points)
                    AnimatedPositioned(
                        key: ValueKey(p.node.id),
                        duration: widget.duration,
                        curve: Curves.easeOutCubic,
                        left: p.position.dx - p.anchor.dx,
                        top: p.position.dy - p.anchor.dy,
                        width: p.extent.width,
                        height: p.extent.height,
                        child: ExcludeSemantics(
                            excluding: p.disabled,
                            child: IgnorePointer(
                                ignoring: p.disabled,
                                child: AnimatedOpacity(
                                    duration: const Duration(milliseconds: 240),
                                    opacity: p.opacity,
                                    child: _Target(p))))),
                ]))),
        ...widget.overlays,
      ]);
}

class _Target extends StatefulWidget {
  const _Target(this.point);
  final MapPoint point;
  @override
  State<_Target> createState() => _TargetState();
}

class _TargetState extends State<_Target> {
  bool hover = false, focus = false;
  @override
  Widget build(BuildContext context) {
    final p = widget.point;
    return FocusableActionDetector(
        enabled: !p.disabled,
        mouseCursor: SystemMouseCursors.click,
        onShowHoverHighlight: (v) => setState(() => hover = v),
        onShowFocusHighlight: (v) => setState(() => focus = v),
        shortcuts: const {
          SingleActivator(LogicalKeyboardKey.enter): ActivateIntent(),
          SingleActivator(LogicalKeyboardKey.space): ActivateIntent()
        },
        actions: {
          ActivateIntent: CallbackAction<ActivateIntent>(onInvoke: (_) {
            p.node.tap();
            return null;
          })
        },
        child: Semantics(
            button: true,
            child: GestureDetector(
                behavior: HitTestBehavior.opaque,
                onTap: p.node.tap,
                child: AnimatedScale(
                    scale: focus || hover ? 1.11 : 1,
                    duration: const Duration(milliseconds: 160),
                    child: p.child))));
  }
}
