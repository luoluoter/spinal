import 'dart:async';
import 'dart:math' as math;
// ignore: deprecated_member_use
import 'package:flutter/cupertino.dart';
// ignore: deprecated_member_use
import 'package:flutter/material.dart' show Icons;
import 'package:flutter/services.dart';
import 'package:shared_preferences/shared_preferences.dart';
import '../map/wide_orbit.dart';
import '../map/sky.dart';
import 'atlas.dart';
import 'controls.dart';
import 'deployment.dart';
import 'embedded_service.dart';
import 'ink_deploy_panel.dart';
import 'pi_panel.dart';
import 'local_spinal.dart';
import 'signal_lab.dart';

part 'inspector.dart';

class DesktopHome extends StatefulWidget {
  const DesktopHome({super.key, this.client});
  final LocalSpinal? client;
  @override
  State<DesktopHome> createState() => _DesktopHomeState();
}

class _DesktopHomeState extends State<DesktopHome>
    with SingleTickerProviderStateMixin, WidgetsBindingObserver {
  late final LocalSpinal client = widget.client ?? LocalSpinal();
  late final flight = AnimationController(
      vsync: this, duration: const Duration(milliseconds: 950), value: 1);
  final service = EmbeddedService();
  PiSession pi = PiSession();
  Map? piTask;
  bool writing = false, starting = false, resumeService = false;
  final query = TextEditingController();
  final searchFocus = FocusNode();
  final mapFocus = FocusNode();
  Timer? poll, clearEvent, followUp;
  bool deep = false,
      apps = false,
      busy = false,
      probing = false,
      search = false,
      foreground = true;
  bool failed = false, inbound = false;
  int ticks = 0;
  SpinalSnapshot? snapshot;
  Atlas atlas = Atlas(examples);
  Group? focus;
  String? selected, candidate, error, trace, lastEvent;
  Offset pan = Offset.zero;
  double zoom = 1;
  int page = 0;
  Color get accent => deep ? jade : cyan;
  Color get panel => deep ? const Color(0xf50b211f) : const Color(0xf50d172c);
  bool get sample => snapshot == null;
  Entry? get picked => atlas.find(selected);
  Entry? get staged => atlas.find(candidate);
  List<Entry> get members => atlas.members(focus);
  bool get open => focus != null || search;
  static const _commands = MethodChannel('spinal/map');

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _commands.setMethodCallHandler((call) async {
      if (!mounted || writing || sample && busy && error == null) return;
      switch (call.method) {
        case 'search':
          startSearch();
        case 'refresh':
          await refresh();
        case 'reset':
          setState(reset);
      }
    });
    SharedPreferences.getInstance().then((p) {
      if (mounted && p.getBool('map.abyss') == true)
        setState(() => deep = true);
    });
    connect();
    poll = Timer.periodic(const Duration(seconds: 3), (_) => check());
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    foreground = state == AppLifecycleState.resumed;
    if (foreground && !probing) refresh(silent: true);
  }

  @override
  void dispose() {
    _commands.setMethodCallHandler(null);
    WidgetsBinding.instance.removeObserver(this);
    poll?.cancel();
    followUp?.cancel();
    clearEvent?.cancel();
    client.close();
    service.dispose();
    flight.dispose();
    searchFocus.dispose();
    mapFocus.dispose();
    query.dispose();
    super.dispose();
  }

  void pulse(String id, String message, {bool back = true, bool fail = false}) {
    followUp?.cancel();
    clearEvent?.cancel();
    clearEvent = Timer(
        const Duration(seconds: 6), () => setState(() => lastEvent = null));
    setState(() {
      trace = id;
      inbound = back;
      failed = fail;
      lastEvent = message;
      flight.forward(from: 0);
    });
  }

  Future<void> check() async {
    if (writing || starting || !foreground || busy || probing) return;
    if (++ticks % 10 == 0) {
      await refresh(silent: true);
      return;
    }
    if (apps || sample) return;
    probing = true;
    try {
      final events = await client.activity();
      if (!mounted || events.isEmpty || apps || sample) return;
      final event = events.last;
      // A fast round trip can fit inside one poll. Show both observed
      // directions for the latest organ, never invent a successful response.
      void show(SpinalActivity item) {
        if (!mounted || apps || sample) return;
        final entry = atlas.find('organ/' + item.organId);
        if (entry == null) return;
        final visible = members.skip(page * 6).take(6).contains(entry);
        pulse(visible ? entry.id : entry.group.name,
            entry.title + '  ·  ' + item.label,
            back: item.label.startsWith('↑'), fail: item.failed);
      }

      final previous = events.length > 1 ? events[events.length - 2] : null;
      if (previous != null &&
          previous.organId == event.organId &&
          previous.label.startsWith('↓') &&
          event.label.startsWith('↑')) {
        show(previous);
        followUp = Timer(flight.duration!, () => show(event));
      } else {
        show(event);
      }
    } on FormatException {
      if (mounted) await refresh(silent: true);
    } finally {
      probing = false;
    }
  }

  Future<void> refresh({bool silent = false}) async {
    if (busy || writing || starting) return;
    busy = true;
    if (!silent) setState(() {});
    SpinalSnapshot? next;
    String? reason;
    try {
      next = await client.snapshot();
    } on FormatException catch (e) {
      reason = e.message;
    }
    if (!mounted) return;
    setState(() {
      if (writing) {
        busy = false;
        return;
      }
      final changed =
          snapshot?.port != next?.port || snapshot?.profile != next?.profile;
      snapshot = next;
      error = reason;
      busy = false;
      atlas = Atlas(next ?? examples);
      if (changed) {
        followUp?.cancel();
        pi = PiSession();
        candidate = null;
        lastEvent = null;
        trace = null;
        reset();
      }
      if (staged == null) candidate = null;
      if (picked == null) selected = null;
      if (focus != Group.core && !atlas.groups(apps).contains(focus))
        focus = null;
      if (picked != null) {
        page = members.indexOf(picked!) ~/ 6;
      } else if (page * 6 >= members.length) {
        page = 0;
      }
    });
  }

  void lockDeployment(bool value) {
    if (mounted) setState(() => writing = value);
  }

  Future<void> connect() async {
    await refresh();
    if (!mounted || !sample || widget.client != null) return;
    final key = await client.servicePreference();
    if (key == null) return;
    final prefs = await SharedPreferences.getInstance();
    if (prefs.getBool(key) == true &&
        mounted &&
        sample &&
        !starting &&
        key == await client.servicePreference() &&
        mounted) {
      await startService(automatic: true);
    }
  }

  Future<void> remember(bool value) async {
    final current = snapshot;
    if (!service.running || current == null) return;
    final key = await client.servicePreference(expected: current);
    if (!mounted || key == null) return;
    final prefs = await SharedPreferences.getInstance();
    final ok = value ? await prefs.setBool(key, true) : await prefs.remove(key);
    if (ok && mounted) setState(() => resumeService = value);
  }

  Future<void> startService({bool automatic = false}) async {
    if (starting || writing || busy || !sample) return;
    setState(() => starting = true);
    try {
      if (!service.running) await service.start();
    } catch (e) {
      if (!mounted) return;
      setState(() {
        starting = false;
        error = e.toString().replaceFirst('Exception: ', '');
      });
      return;
    }
    if (!mounted) return;
    setState(() => starting = false);
    await refresh();
    if (mounted && !sample) {
      if (!automatic) goStatus();
      await remember(true);
    }
  }

  void plan(SpinalOrgan organ, Map task) {
    final e = atlas.find('organ/' + organ.id);
    if (writing ||
        e == null ||
        e.organ?.ready != true ||
        e.organ?.kind != organ.kind ||
        e.organ?.hostId != organ.hostId) {
      throw const FormatException('器官已变化，请重新查看地图');
    }
    visit(e.group, entry: e);
    setState(() {
      piTask = task;
      if (task['action'] == 'install') candidate = null;
    });
  }

  void reset() {
    close();
    pan = Offset.zero;
    zoom = 1;
  }

  void close() {
    piTask = null;
    focus = null;
    selected = null;
    page = 0;
    search = false;
    query.clear();
    mapFocus.requestFocus();
  }

  void dismiss() => setState(close);
  void updateSearch() => setState(() {});
  void back() => setState(() {
        piTask = null;
        if (selected != null) {
          selected = null;
        } else {
          close();
        }
      });
  void go(bool toApps) => setState(() {
        reset();
        apps = toApps;
      });
  void visit(Group g, {Entry? entry}) => setState(() {
        close();
        if (entry != null) apps = entry.project != null;
        focus = g;
        selected = entry?.id;
        if (entry != null && members.length > 6)
          page = members.indexOf(entry) ~/ 6;
      });
  void stage(Entry app, {Entry? device}) {
    if (device != null && !device.accepts(app)) return;
    setState(() {
      reset();
      apps = false;
      candidate = app.id;
      if (device != null) {
        focus = device.group;
        selected = device.id;
        page = members.indexOf(device) ~/ 6;
      }
    });
  }

  void startSearch() {
    setState(() {
      close();
      search = true;
    });
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted && search) searchFocus.requestFocus();
    });
  }

  void toggleTheme() async {
    setState(() => deep = !deep);
    final p = await SharedPreferences.getInstance();
    await p.setBool('map.abyss', deep);
  }

  void magnify(double factor) => setState(() {
        final z = (zoom * factor).clamp(.68, 2.1);
        pan = pan * (z / zoom);
        zoom = z;
      });

  String name(Group g) => g == Group.core
      ? apps
          ? '应用目录'
          : sample
              ? '本地试玩'
              : g.title
      : g.title;
  String note(Group g) {
    final list = atlas.members(g);
    if (g == Group.core) {
      if (apps) return atlas.projects.length.toString() + ' 个项目';
      return sample ? '离线体验' : '本机  ·  ' + snapshot!.port.toString();
    }
    if (g == Group.brain) return '对话与创作';
    if (g == Group.lab) return '发个信号';
    if (g == Group.memory)
      return sample
          ? '了解本地存储'
          : snapshot?.memoryCount == null
              ? '本机存储'
              : snapshot!.memoryCount.toString() + ' 条记忆';
    if (apps) return list.isEmpty ? '暂无项目' : list.length.toString() + ' 个项目';
    if (g == Group.links)
      return sample ? '了解连接' : snapshot!.hosts.length.toString() + ' 个宿主';
    if (sample) return list.length.toString() + ' 个示例';
    final n = list.where((e) => e.organ?.ready == true).length;
    if (staged != null && list.any((e) => e.accepts(staged!))) return '有匹配器官';
    return '$n / ' + list.length.toString() + ' 可调用';
  }

  Orb branch(Group g) {
    final list = atlas.members(g);
    final quiet = !sample &&
        !apps &&
        g != Group.links &&
        list.isNotEmpty &&
        !list.any((e) => e.organ?.ready == true);
    return Orb((
      id: g.name,
      name: name(g),
      note: note(g),
      icon: g.icon,
      tap: () {
        if (focus == g) {
          setState(close);
        } else {
          visit(g);
        }
      }
    ), deep ? Color.lerp(g.color, jade, .46)! : g.color,
        quiet: quiet,
        wrap: staged == null || apps ? null : (child) => drop(child, list));
  }

  Widget drop(Widget child, List<Entry> list) {
    return DragTarget<Entry>(
        onWillAcceptWithDetails: (d) => list.any((e) => e.accepts(d.data)),
        onAcceptWithDetails: (d) {
          final matches = list.where((e) => e.accepts(d.data));
          if (matches.length == 1) {
            stage(d.data, device: matches.single);
          } else if (matches.isNotEmpty) {
            visit(matches.first.group);
          }
        },
        builder: (_, accepted, __) => AnimatedScale(
            scale: accepted.isEmpty ? 1 : 1.17,
            duration: const Duration(milliseconds: 150),
            child: child));
  }

  List<Orb> satellites() {
    if (!open || search || focus == Group.core) return [];
    final items = members;
    final shown = items.skip(page * 6).take(6);
    return [
      for (final e in shown)
        Orb((
          id: e.id,
          name: e.title,
          icon: e.icon,
          note: staged != null && e.accepts(staged!)
              ? '型号匹配'
              : e.subtitle(sample),
          tap: () => setState(() {
                piTask = null;
                selected = e.id == selected ? null : e.id;
              })
        ), selected == e.id ? gold : e.group.color,
            quiet: !sample && e.organ != null && !e.organ!.ready,
            wrap: staged == null || apps ? null : (child) => drop(child, [e])),
      if (items.length > 6)
        Orb((
          id: 'next-ring',
          name: '下一圈',
          icon: Icons.rotate_right,
          note: (page + 1).toString() +
              ' / ' +
              ((items.length + 5) ~/ 6).toString(),
          tap: () => setState(() {
                piTask = null;
                selected = null;
                page = (page + 1) % ((items.length + 5) ~/ 6);
              })
        ), accent)
    ];
  }

  @override
  Widget build(BuildContext context) {
    return CupertinoTheme(
        data: CupertinoThemeData(
            brightness: Brightness.dark, primaryColor: accent),
        child: CallbackShortcuts(
            bindings: writing
                ? const {}
                : {
                    const SingleActivator(LogicalKeyboardKey.escape): back,
                    const SingleActivator(LogicalKeyboardKey.keyK, meta: true):
                        startSearch,
                    const SingleActivator(LogicalKeyboardKey.keyR, meta: true):
                        refresh,
                    const SingleActivator(LogicalKeyboardKey.digit0,
                        meta: true): () => setState(reset),
                  },
            child: ExcludeFocus(
                excluding: writing,
                child: AbsorbPointer(
                    absorbing: writing,
                    child: Focus(
                        focusNode: mapFocus,
                        autofocus: true,
                        child: DefaultTextStyle(
                            style: const TextStyle(
                                color: paper,
                                fontSize: 14,
                                height: 1.32,
                                fontFamilyFallback: ['PingFang SC']),
                            child: LayoutBuilder(builder: (context, box) {
                              final w = box.maxWidth;
                              final compact = w < 1020;
                              final sheet = math.min(w * .35, 344.0);
                              if (sample && busy && error == null) {
                                return ColoredBox(
                                    color: const Color(0xff060a18),
                                    child: Center(
                                        child: CupertinoActivityIndicator(
                                            color: accent)));
                              }
                              return Stack(fit: StackFit.expand, children: [
                                WideOrbit(
                                    core: branch(Group.core),
                                    branches:
                                        atlas.groups(apps).map(branch).toList(),
                                    satellites: satellites(),
                                    deep: deep,
                                    pan: pan,
                                    zoom: zoom,
                                    focus: focus?.name,
                                    selected: selected,
                                    panelWidth: sheet + 24,
                                    onViewport: (p, z) => setState(() {
                                          pan = p;
                                          zoom = z;
                                        }),
                                    back: back,
                                    flight: flight,
                                    trace: apps ? null : trace,
                                    inbound: inbound,
                                    failed: failed),
                                Positioned(
                                    top: 0,
                                    left: 0,
                                    right: 0,
                                    child: header(compact)),
                                Positioned(
                                    bottom: 0,
                                    left: 0,
                                    right: 0,
                                    child: footer(compact)),
                                if (open)
                                  Positioned(
                                      top: 78,
                                      bottom: 80,
                                      right: 18,
                                      width: sheet,
                                      child: Align(
                                          alignment: Alignment.centerRight,
                                          child: inspector())),
                              ]);
                            })))))));
  }

  Widget button(String label, IconData icon, VoidCallback action,
      {Color color = mist, double size = 19}) {
    return Semantics(
        label: label,
        child: CupertinoButton(
            padding: const EdgeInsets.all(8),
            minimumSize: const Size(34, 34),
            onPressed: action,
            child: Icon(icon, color: color, size: size)));
  }

  Widget tab(String text, bool explore) {
    final active = apps == explore;
    return CupertinoButton(
        padding: EdgeInsets.zero,
        onPressed: () => go(explore),
        child: Container(
            height: 64,
            padding: const EdgeInsets.symmetric(horizontal: 10),
            decoration: BoxDecoration(
                border: Border(
                    bottom: BorderSide(
                        width: 2,
                        color: active ? accent : const Color(0x00000000)))),
            child: Row(mainAxisSize: MainAxisSize.min, children: [
              Icon(
                  explore
                      ? Icons.auto_awesome_mosaic_outlined
                      : Icons.hub_outlined,
                  size: 17,
                  color: active ? accent : mist),
              const SizedBox(width: 8),
              Text(text,
                  style: TextStyle(
                      fontSize: 15,
                      fontWeight: FontWeight.w600,
                      color: active ? paper : mist))
            ])));
  }

  Widget header(bool compact) => Container(
      height: 66,
      padding: EdgeInsets.symmetric(horizontal: compact ? 17 : 29),
      decoration: const BoxDecoration(
          gradient: LinearGradient(
              begin: Alignment.topCenter,
              end: Alignment.bottomCenter,
              colors: [Color(0xaf060b16), Color(0x10060b16)]),
          border: Border(bottom: BorderSide(color: Color(0x1effffff)))),
      child: Row(children: [
        Expanded(
            child: Row(children: [
          CustomPaint(size: const Size(26, 30), painter: Helix(accent)),
          const SizedBox(width: 11),
          const Text('Spinal',
              style: TextStyle(
                  fontWeight: FontWeight.w700,
                  fontSize: 23,
                  letterSpacing: .3)),
        ])),
        tab('神经地图', false),
        SizedBox(width: compact ? 10 : 28),
        tab('应用星系', true),
        Expanded(
            child: Row(mainAxisAlignment: MainAxisAlignment.end, children: [
          CupertinoButton(
              padding: EdgeInsets.zero,
              onPressed: () => goStatus(),
              child: Row(children: [
                dot(sample ? gold : jade),
                const SizedBox(width: 8),
                Text(sample ? '离线体验' : '已连接脊髓',
                    style: const TextStyle(fontSize: 13, color: paper))
              ])),
          const SizedBox(width: 10),
          if (busy)
            const SizedBox(width: 36, child: CupertinoActivityIndicator())
          else
            button('刷新连接', Icons.refresh_rounded, refresh),
          const SizedBox(width: 5),
          button(deep ? '切换星系风格' : '切换克苏鲁风格',
              deep ? Icons.auto_awesome : Icons.waves_rounded, toggleTheme,
              color: accent),
        ]))
      ]));
  void goStatus() {
    go(false);
    visit(Group.core);
  }

  Widget dot(Color c) => DecoratedBox(
      decoration: BoxDecoration(color: c, shape: BoxShape.circle, boxShadow: [
        BoxShadow(color: c.withValues(alpha: .5), blurRadius: 7)
      ]),
      child: const SizedBox.square(dimension: 7));
  Widget glass(Widget child, {double radius = 24}) => DecoratedBox(
      decoration: BoxDecoration(
          color: panel,
          borderRadius: BorderRadius.circular(radius),
          border: Border.all(color: accent.withValues(alpha: .21)),
          boxShadow: const [
            BoxShadow(color: Color(0x33000000), blurRadius: 18)
          ]),
      child: child);

  Widget footer(bool compact) {
    final status = apps
        ? (sample
            ? '官方示例'
            : snapshot!.officialApps.length.toString() +
                ' 官方  ·  ' +
                snapshot!.personalApps.length.toString() +
                ' 私人')
        : sample
            ? '示例地图  ·  未连接设备'
            : lastEvent ??
                (snapshot!.readyCount.toString() +
                    ' 可调用  /  ' +
                    snapshot!.organs.length.toString() +
                    ' 个器官');
    final app = apps ? null : staged;
    final searchBox = glass(CupertinoButton(
        padding: const EdgeInsets.symmetric(horizontal: 16),
        onPressed: startSearch,
        child: Row(mainAxisSize: MainAxisSize.min, children: [
          Icon(Icons.search_rounded, color: accent, size: 20),
          const SizedBox(width: 9),
          Text(compact ? '搜索地图' : '搜索器官、应用或能力',
              style: const TextStyle(fontSize: 13.5, color: mist)),
          SizedBox(width: compact ? 14 : 38),
          Text('⌘ K', style: TextStyle(fontSize: 12, color: accent))
        ])));
    return Padding(
        padding:
            EdgeInsets.fromLTRB(compact ? 16 : 30, 0, compact ? 16 : 30, 19),
        child: Row(children: [
          Expanded(
              child: Row(children: [
            Icon(apps ? Icons.layers_outlined : Icons.monitor_heart_outlined,
                size: 21, color: accent),
            const SizedBox(width: 9),
            Expanded(
                child: Text(status,
                    style: const TextStyle(color: mist, fontSize: 13),
                    overflow: TextOverflow.ellipsis))
          ])),
          if (app == null)
            searchBox
          else
            glass(Row(mainAxisSize: MainAxisSize.min, children: [
              Draggable<Entry>(
                  data: app,
                  feedback: Icon(app.icon, color: gold, size: 40),
                  child: CupertinoButton(
                      padding: const EdgeInsets.only(left: 16),
                      onPressed: () => visit(app.group, entry: app),
                      child: Row(children: [
                        const Icon(Icons.drag_indicator, color: gold, size: 17),
                        ConstrainedBox(
                            constraints:
                                BoxConstraints(maxWidth: compact ? 150 : 230),
                            child: Text('候选  ·  ' + app.title,
                                style:
                                    const TextStyle(color: gold, fontSize: 13),
                                overflow: TextOverflow.ellipsis))
                      ]))),
              button(
                  '取消候选', Icons.close, () => setState(() => candidate = null))
            ])),
          Expanded(
              child: Row(mainAxisAlignment: MainAxisAlignment.end, children: [
            if (!open && sample && !apps)
              CupertinoButton(
                  padding: EdgeInsets.zero,
                  onPressed: starting || busy ? null : startService,
                  child: Text(starting ? '正在启动…' : '启动本机脊髓',
                      style: TextStyle(fontSize: 14, color: accent)))
            else if (open)
              CupertinoButton(
                  onPressed: () => setState(close),
                  padding: EdgeInsets.zero,
                  child: const Text('Esc   收起',
                      style: TextStyle(fontSize: 13, color: mist)))
            else ...[
              button('缩小', Icons.remove_rounded, () => magnify(.85)),
              CupertinoButton(
                  padding: EdgeInsets.zero,
                  onPressed: () => setState(reset),
                  child: Text((zoom * 100).round().toString() + '%',
                      style: const TextStyle(fontSize: 13, color: paper))),
              button('放大', Icons.add_rounded, () => magnify(1 / .85)),
              const SizedBox(width: 9),
              button('地图归位', Icons.my_location_rounded, () => setState(reset),
                  color: accent)
            ]
          ]))
        ]));
  }
}
