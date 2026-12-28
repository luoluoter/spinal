part of 'pi_brain.dart';

class PlanOrbit extends StatefulWidget {
  const PlanOrbit(this.profile, this.model, this.abyss, this.revision,
      {this.node});
  final Widget? node;
  final String profile, model;
  final bool abyss;
  final int revision;
  @override
  State<PlanOrbit> createState() => _PlanOrbitState();
}

class _PlanOrbitState extends State<PlanOrbit>
    with SingleTickerProviderStateMixin {
  late final pulse =
      AnimationController(vsync: this, duration: const Duration(seconds: 12))
        ..repeat();
  List<PlanWindow> windows = [];
  int selected = 0, sequence = 0;
  bool loading = false;
  String note = '';
  @override
  void initState() {
    super.initState();
    refresh();
  }

  @override
  void didUpdateWidget(PlanOrbit old) {
    super.didUpdateWidget(old);
    if (old.profile != widget.profile ||
        old.model != widget.model ||
        old.revision != widget.revision) refresh();
  }

  @override
  void dispose() {
    pulse.dispose();
    super.dispose();
  }

  Future<void> refresh() async {
    final id = ++sequence, p = widget.profile;
    final supported = ['codex', 'zai', 'zai-coding-cn'].contains(p);
    setState(() {
      selected = 0;
      windows = [];
      loading = supported;
      note = supported ? '正在读取套餐额度' : '按量接口 · 暂无套餐数据';
    });
    if (!supported) return;
    var text = '额度暂不可用 · 点中心重试';
    List<PlanWindow> list = [];
    try {
      final params = {'profile': p};
      final label = await inkModel.invokeMethod<String>('status', params);
      if (!mounted || id != sequence) return;
      if (label == null) {
        text = p == 'codex' ? '登录后查看额度' : '配置套餐 Key 后查看额度';
      } else {
        final raw = p == 'codex'
            ? await PhoneCodex.quota(widget.model)
            : jsonDecode(
                (await inkModel.invokeMethod<String>('quota', params))!);
        list = planWindows(p, raw);
        if (list.isNotEmpty) text = '点中心刷新 · ${clock(DateTime.now())} 更新';
      }
    } catch (_) {/* A missing usage endpoint must not block model requests. */}
    if (mounted && id == sequence)
      setState(() {
        windows = list;
        loading = false;
        note = text;
      });
  }

  String clock(DateTime t) =>
      '${t.hour.toString().padLeft(2, "0")}:${t.minute.toString().padLeft(2, "0")}';
  String percent(double v) => v > 0 && v < 1
      ? '<1%'
      : v < 100 && v > 99
          ? '>99%'
          : '${v.round()}%';
  @override
  Widget build(BuildContext context) {
    final glow =
        widget.abyss ? const Color(0xffa7f2bb) : const Color(0xff83eaff);
    final w = windows.elementAtOrNull(selected);
    final color = w != null && w.left <= 15 ? const Color(0xffffb579) : glow;
    if (widget.node != null) {
      final label = w == null
          ? (loading ? '读取额度…' : '额度 —')
          : '${w.label} · 余 ${percent(w.left)}';
      return Column(children: [
        CustomPaint(
            foregroundPainter: _ReserveArc(color, w?.left),
            child: widget.node!),
        SizedBox(
            height: 14,
            child: FittedBox(
                fit: BoxFit.scaleDown,
                child:
                    Text(label, style: TextStyle(color: color, fontSize: 11))))
      ]);
    }
    final time = w?.reset;
    return Column(children: [
      SizedBox(
          width: double.infinity,
          height: 161,
          child: LayoutBuilder(builder: (_, box) {
            final mid = Offset(box.maxWidth / 2, 81);
            return Stack(alignment: Alignment.center, children: [
              Positioned.fill(
                  child: ClipRect(
                      child: CustomPaint(
                          painter: OrbitSky(
                              pulse, glow, widget.abyss, mid, [], false)))),
              Semantics(
                  button: true,
                  label: '刷新剩余额度',
                  child: GestureDetector(
                      onTap: loading ? null : refresh,
                      child: SizedBox.square(
                          dimension: 130,
                          child: CustomPaint(
                              painter: _Meter(pulse, color, w?.left, loading),
                              child: Center(
                                  child: CustomPaint(
                                      painter:
                                          NodeSeal(color, widget.abyss, false),
                                      child: SizedBox.square(
                                          dimension: 91,
                                          child: Column(
                                              mainAxisAlignment:
                                                  MainAxisAlignment.center,
                                              children: [
                                                if (w == null)
                                                  Icon(Icons.psychology,
                                                      color: color, size: 30)
                                                else
                                                  Text(percent(w.left),
                                                      style: TextStyle(
                                                          fontSize: 23,
                                                          fontWeight:
                                                              FontWeight.w700,
                                                          color: color)),
                                                Text(
                                                    w == null
                                                        ? 'Pi 大脑'
                                                        : '剩余额度',
                                                    style: TextStyle(
                                                        fontSize: 11,
                                                        color: color))
                                              ])))))))),
              if (windows.length == 2)
                for (int i = 0; i < 2; i++)
                  Positioned(
                      left: i == 0 ? 0 : null,
                      right: i == 1 ? 0 : null,
                      top: i == 0 ? 31 : 76,
                      child: GestureDetector(
                          onTap: () => setState(() => selected = i),
                          child: CustomPaint(
                              painter: NodeSeal(
                                  i == selected
                                      ? glow
                                      : glow.withValues(alpha: .5),
                                  widget.abyss,
                                  false),
                              child: SizedBox.square(
                                  dimension: 60,
                                  child: Center(
                                      child: Column(
                                          mainAxisSize: MainAxisSize.min,
                                          children: [
                                        Text(windows[i].label,
                                            style: TextStyle(
                                                color: glow, fontSize: 11)),
                                        Text(percent(windows[i].left),
                                            style: const TextStyle(
                                                color: Color(0xfff4ffff),
                                                fontSize: 13))
                                      ])))))),
            ]);
          })),
      if (windows.length > 2)
        Wrap(children: [
          for (int i = 0; i < windows.length; i++)
            CupertinoButton(
                onPressed: () => setState(() => selected = i),
                child: Text('${windows[i].label} ${percent(windows[i].left)}',
                    style: TextStyle(color: glow)))
        ]),
      if (w != null)
        Text(
            '${w.label} · ${time == null ? "重置时间未知" : "${time.month} 月 ${time.day} 日 ${clock(time)} 重置"}',
            style: TextStyle(color: color, fontSize: 14)),
      Text(note, style: _note),
    ]);
  }
}

class _Meter extends CustomPainter {
  _Meter(this.pulse, this.color, this.left, this.loading)
      : super(repaint: pulse);
  final Animation<double> pulse;
  final Color color;
  final double? left;
  final bool loading;
  @override
  void paint(Canvas canvas, Size size) {
    final center = size.center(Offset.zero);
    const tau = math.pi * 2;
    final pen = Paint()
      ..style = PaintingStyle.stroke
      ..strokeCap = StrokeCap.round;
    final orbit = Rect.fromCircle(center: center, radius: 55);
    canvas.drawCircle(
        center,
        55,
        pen
          ..color = color.withValues(alpha: .16)
          ..strokeWidth = 5);
    if (loading || left != null)
      canvas.drawArc(orbit, loading ? pulse.value * tau * 7 : -tau / 4,
          loading ? 1.25 : tau * left! / 100, false, pen..color = color);
    for (int i = 0; i < 60; i++) {
      final a = i * tau / 60 + pulse.value * tau;
      canvas.drawLine(
          center + Offset.fromDirection(a, 62),
          center + Offset.fromDirection(a, i % 5 == 0 ? 68 : 64),
          pen
            ..color = color.withValues(alpha: i % 5 == 0 ? .76 : .26)
            ..strokeWidth = 1);
    }
  }

  @override
  bool shouldRepaint(_Meter old) => true;
}

class _Trace extends StatelessWidget {
  const _Trace(this.events, this.watch, this.color, this.abyss, this.failed);
  final List<({String label, int start})> events;
  final Stopwatch watch;
  final Color color;
  final bool abyss, failed;
  @override
  Widget build(BuildContext context) {
    return StreamBuilder<int>(
        stream: watch.isRunning
            ? Stream.periodic(const Duration(milliseconds: 250), (n) => n)
            : null,
        builder: (_, snapshot) {
          final now = watch.elapsedMilliseconds;
          return Column(children: [
            Row(children: [
              Text('调用轨迹', style: TextStyle(color: color, fontSize: 14)),
              const Spacer(),
              Text('${(now / 1000).toStringAsFixed(1)} s', style: _note)
            ]),
            for (final (i, event) in events.indexed)
              Builder(builder: (_) {
                final last = i == events.length - 1;
                final current = last && watch.isRunning;
                final tint = last && failed ? const Color(0xffffb579) : color;
                final elapsed =
                    (last ? now : events[i + 1].start) - event.start;
                return Row(children: [
                  SizedBox(
                      width: 34,
                      height: 38,
                      child: Stack(alignment: Alignment.center, children: [
                        if (!last)
                          Positioned(
                              bottom: 0,
                              child: Container(
                                  width: 1,
                                  height: 15,
                                  color: tint.withValues(alpha: .4))),
                        if (i > 0)
                          Positioned(
                              top: 0,
                              child: Container(
                                  width: 1,
                                  height: 15,
                                  color: tint.withValues(alpha: .4))),
                        if (current)
                          CupertinoActivityIndicator(color: tint, radius: 8)
                        else
                          CustomPaint(
                              painter: NodeSeal(tint, abyss, true),
                              child: const SizedBox.square(dimension: 10))
                      ])),
                  Expanded(
                      child: Text(event.label,
                          style: TextStyle(color: tint, fontSize: 13))),
                  Text(
                      elapsed < 100
                          ? ' <0.1 s'
                          : '${(elapsed / 1000).toStringAsFixed(1)} s',
                      style: _note)
                ]);
              })
          ]);
        });
  }
}

class _ReserveArc extends CustomPainter {
  const _ReserveArc(this.color, this.left);
  final Color color;
  final double? left;
  @override
  void paint(Canvas canvas, Size size) {
    final rect =
        Rect.fromCircle(center: Offset(size.width / 2, 33), radius: 32);
    final pen = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 2
      ..strokeCap = StrokeCap.round;
    canvas.drawOval(rect, pen..color = color.withValues(alpha: .18));
    if (left != null && left! > 0)
      canvas.drawArc(rect, -math.pi / 2, math.pi * 2 * left! / 100, false,
          pen..color = color);
  }

  @override
  bool shouldRepaint(_ReserveArc old) => old.left != left || old.color != color;
}
