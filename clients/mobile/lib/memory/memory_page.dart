import 'dart:async';
import 'dart:math' as math;
// ignore: deprecated_member_use
import 'package:flutter/cupertino.dart';
import 'package:flutter/services.dart';
// ignore: deprecated_member_use
import 'package:flutter/material.dart' show Icons;

import 'exchange.dart';
import 'link_web.dart' if (dart.library.io) 'link_io.dart';

const _muted = TextStyle(fontSize: 13, color: Color(0xffa9bacd), height: 1.55);
const _light = Color(0xfff0edff);
const _amber = Color(0xffffd199);

class MemoryPage extends StatefulWidget {
  const MemoryPage({super.key, this.abyss = false, this.pick = false});
  final bool abyss, pick;
  @override
  State<MemoryPage> createState() => _MemoryPageState();
}

class _MemoryPageState extends State<MemoryPage>
    with SingleTickerProviderStateMixin {
  static const _bridge = MethodChannel('spinal/hippocampus');
  late final exchange = MemoryExchange(
      exchangePost, (raw) => _bridge.invokeMethod<void>('write', raw));
  late final _pulse =
      AnimationController(vsync: this, duration: const Duration(seconds: 3))
        ..repeat();
  final title = TextEditingController(), note = TextEditingController();
  Timer? timer;
  String info = '';
  bool ready = false, busy = false, composing = false, paused = false;
  MemoryCopy? editing;
  Color get glow =>
      widget.abyss ? const Color(0xff9af3b9) : const Color(0xffc6b7ff);

  @override
  void initState() {
    super.initState();
    run(load);
    timer = Timer.periodic(const Duration(seconds: 2), (_) {
      if (!mounted || busy || exchange.profile == null) return;
      if (!exchange.paired) {
        setState(() {
          exchange.close();
          info = '本次连接已到期，已存副本仍可离线使用。';
        });
      } else if (!composing &&
          !paused &&
          exchange.copies.any(exchange.pending)) {
        run(exchange.refresh, silent: true);
      } else if (!composing) {
        setState(() {});
      }
    });
  }

  @override
  void dispose() {
    timer?.cancel();
    exchange.close();
    _pulse.dispose();
    title.dispose();
    note.dispose();
    super.dispose();
  }

  Future<void> load() async {
    exchange.copies =
        MemoryCopy.decode(await _bridge.invokeMethod<String>('read'));
    ready = true;
  }

  Future<void> run(Future<void> Function() task, {bool silent = false}) async {
    if (busy) return;
    if (silent) {
      busy = true;
    } else {
      setState(() {
        busy = true;
        info = '';
      });
    }
    try {
      await task();
      paused = false;
      if (silent && !exchange.copies.any(exchange.pending)) info = '已收到电脑处理结果。';
    } on PlatformException catch (e) {
      info = e.message ?? '请检查相机或本机存储权限。';
    } on FormatException catch (e) {
      if (silent) paused = true;
      info = e.source == null ? e.message : '请检查配对码。';
    } catch (_) {
      info = '操作未完成，手机副本仍然保留。请重试。';
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> scan() async {
    final qr = await _bridge.invokeMethod<String>('scan');
    if (!mounted || qr == null) return;
    await exchange.pair(qr);
    info = exchange.offered.isEmpty ? '已配对。' : '配对成功。选择要留在这台手机上的记忆。';
  }

  void compose([MemoryCopy? item]) {
    setState(() {
      info = '';
      editing = item;
      composing = true;
      title.text = item?.title ?? '';
      note.text = item?.note ?? '';
    });
  }

  Future<void> save() async {
    final item =
        editing?.edit(note.text) ?? MemoryCopy.local(title.text, note.text);
    await exchange.keep(item);
    composing = false;
    editing = null;
    info = '已保存到这台手机。';
  }

  Future<bool> confirm(String heading, String description, String verb,
          {bool destructive = false}) async =>
      await showCupertinoDialog<bool>(
          context: context,
          builder: (ctx) => CupertinoAlertDialog(
                  title: Text(heading),
                  content: Text(description),
                  actions: [
                    CupertinoDialogAction(
                        onPressed: () => Navigator.pop(ctx, false),
                        child: const Text('取消')),
                    CupertinoDialogAction(
                        isDestructiveAction: destructive,
                        onPressed: () => Navigator.pop(ctx, true),
                        child: Text(verb))
                  ])) ??
      false;

  Widget action(String label, VoidCallback tap,
          {Color? color, IconData? icon}) =>
      CupertinoButton(
          padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 9),
          onPressed: busy ? null : tap,
          child: Row(mainAxisSize: MainAxisSize.min, children: [
            if (icon != null) ...[
              Icon(icon, size: 18, color: color ?? glow),
              const SizedBox(width: 5)
            ],
            Flexible(
                child: Text(label,
                    style: TextStyle(
                        color: color ?? glow,
                        fontSize: 14,
                        fontWeight: FontWeight.w600)))
          ]));
  Widget heading(String text) => Padding(
      padding: const EdgeInsets.only(top: 22, bottom: 6),
      child: Text(text,
          style: TextStyle(
              color: glow,
              fontSize: 13,
              letterSpacing: 1.6,
              fontWeight: FontWeight.w600)));
  Widget record(MemoryCopy? mine, MemoryCopy? other) {
    final item = mine ?? other!;
    final waiting = mine != null && exchange.pending(mine);
    final different = mine != null && other != null && mine.note != other.note;
    final conflict = different && mine.edited && mine.changedSince(other);
    final canSend = mine != null &&
        exchange.paired &&
        (different || mine.profile == null && exchange.allowNew);
    final state = exchange.uncertain(item)
        ? '回执未确认'
        : waiting
            ? '等待电脑确认'
            : conflict
                ? '两端都改过'
                : mine == null
                    ? '仅电脑'
                    : other != null && !different
                        ? '两端一致'
                        : mine.profile == null
                            ? '仅手机'
                            : mine.edited
                                ? '手机已改'
                                : '本机副本';
    return Container(
        key: ValueKey(item.key),
        padding: const EdgeInsets.only(top: 14, bottom: 6),
        decoration: BoxDecoration(
            border:
                Border(top: BorderSide(color: glow.withValues(alpha: .18)))),
        child:
            Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Row(children: [
            Icon(Icons.blur_circular, color: glow, size: 19),
            const SizedBox(width: 8),
            Expanded(
                child: Text(item.title,
                    style: const TextStyle(
                        fontSize: 16,
                        fontWeight: FontWeight.w600,
                        color: _light))),
            const SizedBox(width: 8),
            Text(state,
                style: _muted.copyWith(
                    color: waiting || conflict ? _amber : glow)),
          ]),
          const SizedBox(height: 7),
          if (different) Text('手机 · 上次同步 v${mine.revision}', style: _muted),
          Text(item.note,
              style: const TextStyle(height: 1.5, color: _light, fontSize: 15)),
          if (different) ...[
            const SizedBox(height: 6),
            Text('电脑 · v${other.revision}', style: _muted),
            Text(other.note,
                style:
                    const TextStyle(color: _light, height: 1.5, fontSize: 15)),
          ],
          if (exchange.receipts[item.key] != null)
            Text(exchange.receipts[item.key]!, style: _muted),
          Wrap(children: [
            if (widget.pick && mine != null)
              action('附到本次任务', () => Navigator.pop(context, mine))
            else if (mine != null && exchange.uncertain(mine))
              action('重试同一请求',
                  () => run(() => exchange.propose(mine, reviewed: true)))
            else if (!waiting) ...[
              if (other != null && (mine == null || different))
                action(
                    mine == null ? '存到手机' : '用电脑版',
                    () => run(() async {
                          if (mine != null &&
                              mine.edited &&
                              !await confirm(
                                  '使用电脑版？', '将替换手机上的本地修改。电脑内容不会改变。', '替换',
                                  destructive: true)) return;
                          await exchange.keep(other);
                          info = '已保存到这台手机。';
                        })),
              if (canSend)
                action(
                    different ? '提交手机版' : '发给电脑',
                    () => run(() async {
                          if (!await confirm(
                              '把这条记忆发给电脑？',
                              '《${mine.title}》将交给本次扫码连接的电脑审阅，接受后才会写入。',
                              '提交')) return;
                          await exchange.propose(mine, reviewed: true);
                          info = '请在电脑上核对并接受，或拒绝。';
                        })),
              if (mine != null) ...[
                action('编辑', () => compose(mine)),
                action(
                    '移除',
                    () => run(() async {
                          if (await confirm('只从这台手机移除？', '电脑上的记忆会保留。', '移除',
                              destructive: true)) await exchange.forget(mine);
                        }),
                    color: _muted.color)
              ],
            ],
          ])
        ]));
  }

  Widget editor() {
    Widget field(TextEditingController c, String hint, int max) =>
        CupertinoTextField(
            controller: c,
            placeholder: hint,
            maxLength: max,
            maxLines: 1,
            readOnly: busy || c == title && editing != null,
            autocorrect: false,
            enableSuggestions: false,
            decoration: BoxDecoration(
                color: glow.withValues(alpha: .07),
                borderRadius: BorderRadius.circular(16)),
            style: const TextStyle(color: _light),
            placeholderStyle: _muted,
            padding: const EdgeInsets.all(14));
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      heading(editing == null ? '新建手机记忆' : '修改手机副本'),
      field(title, '标题，例如「电子纸偏好」', 64),
      const SizedBox(height: 10),
      field(note, '写一句偏好，例如「日历用大字」', 320),
      const SizedBox(height: 8),
      const Text('只保存到本机。请勿填写账号、密码或完整对话。', style: _muted),
      Wrap(alignment: WrapAlignment.spaceBetween, children: [
        action('取消', () => setState(() => composing = false),
            color: _muted.color),
        action('保存到手机', () => run(save))
      ])
    ]);
  }

  @override
  Widget build(BuildContext context) {
    final paired = exchange.paired;
    final offered = exchange.offered;
    final saved =
        exchange.copies.where((c) => exchange.remote(c) == null).toList();
    return CupertinoPageScaffold(
        backgroundColor:
            widget.abyss ? const Color(0xff071612) : const Color(0xff060d1e),
        child: SafeArea(
            child: Column(children: [
          Row(children: [
            action('返回', () => Navigator.maybePop(context),
                icon: Icons.chevron_left),
            const Expanded(
                child: Center(
                    child: Text('海马体',
                        style: TextStyle(
                            color: _light,
                            fontWeight: FontWeight.w600,
                            fontSize: 18)))),
            if (ready && !composing && !widget.pick)
              action('新建', () => compose(), icon: Icons.add)
            else
              const SizedBox(width: 65)
          ]),
          Expanded(
              child: ListView(
                  padding: const EdgeInsets.fromLTRB(20, 4, 20, 28),
                  children: [
                if (!composing) ...[
                  Center(
                      child: ConstrainedBox(
                          constraints: const BoxConstraints(maxWidth: 340),
                          child: SizedBox(
                              height: 128,
                              child: CustomPaint(
                                  painter: _MemoryOrbit(_pulse, glow, paired),
                                  child: Row(
                                      mainAxisAlignment:
                                          MainAxisAlignment.spaceAround,
                                      children: [
                                        Icon(Icons.phone_android,
                                            color: glow, size: 25),
                                        Icon(Icons.blur_on,
                                            color: glow, size: 43),
                                        Icon(Icons.laptop_mac,
                                            color: paired ? glow : _muted.color,
                                            size: 26)
                                      ]))))),
                  Center(
                      child: Text(
                          paired
                              ? '已配对 · 剩余 ${exchange.seconds} 秒'
                              : '手机已保存 ${exchange.copies.length} 条',
                          style: TextStyle(
                              fontSize: 17,
                              fontWeight: FontWeight.w600,
                              color: glow))),
                  const SizedBox(height: 8),
                  Text(
                      widget.pick
                          ? '只选一条附到本次任务。点执行时会随任务发给当前模型。'
                          : paired
                              ? '只有你选中的条目才会保存。结束后，未保存的电脑记忆会从手机页面消失。'
                              : '两端连入同一 Wi-Fi。在电脑神经地图点「海马体 → 与手机同步记忆」，生成配对码。',
                      style: _muted,
                      textAlign: TextAlign.center),
                  if (ready && !widget.pick)
                    Wrap(alignment: WrapAlignment.center, children: [
                      if (!paired)
                        action('扫码配对', () => run(scan),
                            icon: Icons.qr_code_scanner)
                      else ...[
                        action('刷新', () => run(exchange.refresh),
                            icon: Icons.sync),
                        action(
                            '断开手机',
                            () => setState(() {
                                  exchange.close();
                                  info = '手机已断开。请在电脑结束同步，未处理建议仍可在电脑审阅。';
                                }),
                            color: _muted.color)
                      ]
                    ])
                ],
                if (busy) const CupertinoActivityIndicator(color: _light),
                if (info.isNotEmpty)
                  Text(info, style: _muted.copyWith(color: _amber)),
                if (!ready && !busy) action('重新读取', () => run(load)),
                if (composing)
                  editor()
                else ...[
                  if (paired) ...[
                    heading('本次分享 · ${offered.length}'),
                    if (offered.isEmpty)
                      Text(
                          exchange.allowNew
                              ? '电脑已开启接收。新建或选择手机记忆，点「发给电脑」。'
                              : '本次没有可同步的记忆。',
                          style: _muted),
                    for (final other in offered)
                      record(exchange.local(other), other)
                  ],
                  if (saved.isNotEmpty) heading('留在手机 · ${saved.length}'),
                  for (final mine in saved) record(mine, null),
                  if (ready && !paired && saved.isEmpty)
                    const Padding(
                        padding: EdgeInsets.only(top: 24),
                        child: Text('还没有本地记忆。先试着记下一个常用的显示偏好。',
                            textAlign: TextAlign.center, style: _muted))
                ]
              ]))
        ])));
  }
}

class _MemoryOrbit extends CustomPainter {
  final Animation<double> phase;
  final Color color;
  final bool paired;
  _MemoryOrbit(this.phase, this.color, this.paired) : super(repaint: phase);
  @override
  void paint(Canvas canvas, Size size) {
    final center = size.center(Offset.zero);
    final paint = Paint()
      ..color = color.withValues(alpha: .22)
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1;
    canvas.drawOval(
        Rect.fromCenter(center: center, width: size.width * .78, height: 78),
        paint);
    for (final scale in [1 / 6, .5, 5 / 6]) {
      final p = Offset(size.width * scale, center.dy);
      final r = scale == .5 ? 38.0 : 26.0;
      canvas.drawCircle(p, r, paint);
      canvas.drawCircle(
          p, r + 6 + 2 * math.sin(phase.value * math.pi * 2), paint);
      canvas.drawCircle(
          p,
          r,
          Paint()
            ..shader = RadialGradient(colors: [
              color.withValues(alpha: .23),
              color.withValues(alpha: 0)
            ]).createShader(Rect.fromCircle(center: p, radius: r)));
    }
    if (paired) {
      final angle = 2 * math.pi * phase.value;
      canvas.drawCircle(
          center +
              Offset(size.width * .39 * math.cos(angle), 39 * math.sin(angle)),
          4,
          Paint()..color = color);
    }
  }

  @override
  bool shouldRepaint(_MemoryOrbit old) =>
      old.color != color || old.paired != paired;
}
