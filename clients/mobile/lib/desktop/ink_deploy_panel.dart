import 'dart:typed_data';
// ignore: deprecated_member_use
import 'package:flutter/cupertino.dart';
import '../map/sky.dart';
import 'deployment_protocol.dart';
import 'ink_delivery.dart';
import 'ink_firmware.dart';
import 'local_spinal.dart';

/// A drawing owns its own review. An edit, reconnect or target change invalidates it.
class InkDeployPanel extends StatefulWidget {
  const InkDeployPanel(
      {super.key,
      required this.snapshot,
      required this.client,
      required this.elf,
      required this.accent,
      required this.onBusy,
      required this.onSignal,
      this.signer = signInProfile});
  final LocalSpinal client;
  final SpinalSnapshot? snapshot;
  final Uint8List elf;
  final Color accent;
  final ValueChanged<bool> onBusy;
  final void Function(String message, bool response, bool failed) onSignal;
  final InkSigner signer;
  @override
  State<InkDeployPanel> createState() => _InkDeployState();
}

class _InkDeployState extends State<InkDeployPanel> {
  InkReview? review;
  InkFirmware? update;
  bool waiting = false, writing = false, failed = false;
  String? message, slot;
  int request = 0;
  List<SpinalOrgan> get available => [
        for (final o in widget.snapshot?.organs ?? const <SpinalOrgan>[])
          if (o.kind == 'ee05' && o.ready) o
      ];
  final anchor = GlobalKey();
  void reveal() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      final node = anchor.currentContext;
      if (node != null)
        Scrollable.ensureVisible(node,
            alignment: .75, duration: const Duration(milliseconds: 230));
    });
  }

  @override
  void didUpdateWidget(InkDeployPanel old) {
    super.didUpdateWidget(old);
    final target = review?.delivery.organ;
    if (!writing &&
        (old.elf != widget.elf ||
            old.snapshot?.profile != widget.snapshot?.profile ||
            old.snapshot?.port != widget.snapshot?.port ||
            target != null &&
                !available.any(
                    (o) => o.id == target.id && o.hostId == target.hostId))) {
      request++;
      waiting = false;
      review = null;
      update = null;
      slot = null;
      message = null;
    }
  }

  void progress(String value) {
    if (!mounted) return;
    setState(() => message = value);
    reveal();
  }

  Future<void> read(SpinalOrgan organ) async {
    if (waiting || writing) return;
    final id = ++request;
    final session = InkDelivery(
        widget.client, widget.snapshot!, organ, widget.elf,
        signer: widget.signer);
    setState(() {
      waiting = true;
      failed = false;
      update = null;
      message = '正在核对 EE05 的主人和槽位…';
      slot = null;
      review = null;
    });
    widget.onSignal(message!, false, false);
    try {
      final result = await session.review();
      if (!mounted || id != request) return;
      if (!available.any((v) => v.id == organ.id && v.hostId == organ.hostId))
        throw const DeploymentError('设备已离线，请重新连接');
      review = result;
      // Never preselect an occupied slot.
      slot = InkDelivery.slots
          .where((s) => !result.slots.containsKey(s))
          .firstOrNull;
      message = null;
    } catch (e) {
      if (!mounted || id != request) return;
      failed = true;
      if (e is FormatException && e.message.contains('未回报主人身份')) {
        update = InkFirmware(widget.client, widget.snapshot!, organ);
      }
      message = switch (e) {
        DeploymentError() => e.message,
        FormatException() => e.message,
        _ => '未读到 EE05 的状态，请检查连接'
      };
    } finally {
      if (mounted && id == request) {
        setState(() => waiting = false);
        widget.onSignal(message ?? '已读回 EE05 槽位', true, failed);
        reveal();
      }
    }
  }

  Future<void> firmware(InkFirmware task, {bool apply = false}) async {
    if (waiting || writing || task != update) return;
    final unlock = widget.onBusy;
    setState(() {
      writing = true;
      failed = false;
      message = apply ? '已请求更新，请保持供电…' : '正在查询 EE05 官方固件…';
    });
    unlock(true);
    reveal();
    try {
      message = apply ? await task.apply(progress) : await task.check();
    } catch (e) {
      failed = true;
      message = e is FormatException ? e.message : '暂时无法确认固件状态';
    } finally {
      unlock(false);
      if (mounted) {
        setState(() {
          writing = false;
          if (apply) update = null;
        });
        reveal();
      }
    }
  }

  Future<void> install(InkReview target, String app, int release) async {
    if (waiting || writing || target != review || slot != app || target.used)
      return;
    final unlock = widget.onBusy;
    setState(() {
      writing = true;
      failed = false;
    });
    unlock(true);
    widget.onSignal('Pi · 正在部署画稿', false, false);
    try {
      message = await target.delivery.install(target, app, release, progress);
    } catch (e) {
      failed = true;
      message = e is DeploymentError ? e.message : '未能完成签名和部署，请先核对本机库与槽位';
    } finally {
      unlock(false);
      if (mounted) {
        setState(() {
          writing = false;
          review = null;
          slot = null;
        });
        widget.onSignal(message!, true, failed);
        reveal();
      }
    }
  }

  Widget label(String text, {Color color = mist}) => Padding(
      padding: const EdgeInsets.symmetric(vertical: 4),
      child: Text(text,
          style: TextStyle(fontSize: 13, color: color, height: 1.45)));
  Widget pick(String text, VoidCallback tap,
          {bool primary = false, bool selected = false}) =>
      Padding(
          padding: const EdgeInsets.only(top: 6),
          child: CupertinoButton(
              padding: const EdgeInsets.symmetric(horizontal: 11, vertical: 9),
              borderRadius: BorderRadius.circular(14),
              onPressed: tap,
              color: primary
                  ? widget.accent
                  : widget.accent.withValues(alpha: selected ? .2 : .065),
              child: Row(children: [
                Icon(
                    primary
                        ? CupertinoIcons.arrow_up_circle_fill
                        : selected
                            ? CupertinoIcons.checkmark_circle_fill
                            : CupertinoIcons.circle,
                    size: 17,
                    color: primary ? const Color(0xff0b1726) : widget.accent),
                const SizedBox(width: 7),
                Expanded(
                    child: Text(text,
                        style: TextStyle(
                            fontSize: 13,
                            fontWeight: FontWeight.w600,
                            color: primary ? const Color(0xff0b1726) : paper)))
              ])));

  @override
  Widget build(BuildContext context) {
    final item = review, selected = slot;
    final chosen = selected != null ? item?.next(selected) : null;
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      if (waiting || writing) CupertinoActivityIndicator(color: widget.accent),
      if (message != null) label(message!, color: failed ? gold : paper),
      if (!waiting && !writing)
        if (item == null) ...[
          if (update case final task?
              when available.any((o) =>
                  o.id == task.organ.id && o.hostId == task.organ.hostId)) ...[
            if (task.target == null)
              pick('检查基座更新', () => firmware(task))
            else ...[
              label(
                  task.organ.name +
                      ' · ' +
                      task.running! +
                      ' → ' +
                      task.target!,
                  color: paper),
              label('设备将通过 Wi-Fi 下载、验签并重启。请先接好稳定电源，保持 USB 连接。', color: gold),
              pick('更新基座至 ' + task.target!, () => firmware(task, apply: true),
                  primary: true),
            ]
          ],
          if (available.isEmpty)
            label('连接一台支持认主的 EE05 后，可在这里直接部署。')
          else
            for (final o in available)
              pick('部署到 ' + (o.name.isEmpty ? 'EE05' : o.name), () => read(o),
                  primary: available.length == 1),
          if (available.isNotEmpty) label('先读设备和槽位。签名身份只保存在本机。')
        ] else ...[
          label(
              item.delivery.organ.name +
                  ' · 固件 ' +
                  item.state['firmware'] +
                  ' · 尾号 ' +
                  item.state['hardware_id'].substring(8),
              color: paper),
          label(
              switch (item.mode) {
                'owner' => '同主 · 部署时自动签名，无需按键。',
                'bind' =>
                  '首次认主 · 这台 Mac 将成为主人。请在 EE05 核对 ' + item.code + ' 后长按中键 2 秒。',
                _ => '其他主人 · 仅允许本次安装。请核对 ' + item.code + ' 后长按中键 2 秒，原主人不变。'
              },
              color: item.mode == 'owner' ? jade : gold),
          for (final name in InkDelivery.slots)
            pick(
                slotTitle(name) +
                    '槽 · ' +
                    (item.slots[name]?.toString() ?? '空闲'), () {
              setState(() => slot = name);
              reveal();
            }, selected: name == slot),
          if (selected == null)
            label('可用的两个画稿槽都已占用，请选择要替换的应用。')
          else if (chosen != null && chosen <= 0xffffffff) ...[
            if (item.active != null)
              label('将先停止' +
                  slotTitle(item.active!) +
                  '。' +
                  (item.mode == 'owner' ? '' : '取消认主或授权后需手动恢复。')),
            if (item.slots.containsKey(selected))
              label('将覆盖' + slotTitle(selected) + '槽现有应用，无法直接撤销。', color: gold),
            label('画稿版本 ' + chosen.toString() + ' · 部署后自动运行'),
            pick(
                switch (item.mode) {
                  'owner' => '部署并运行',
                  'bind' => '认主、部署并运行',
                  _ => '申请单次安装并运行'
                },
                () => install(item, selected, chosen),
                primary: true)
          ] else
            label('此槽位的版本号已用尽，请选择其他槽位。'),
          CupertinoButton(
              padding: EdgeInsets.zero,
              onPressed: () => setState(() {
                    review = null;
                    slot = null;
                  }),
              child: const Text('重新选择设备', style: TextStyle(fontSize: 12)))
        ],
      SizedBox(key: anchor, height: 1)
    ]);
  }
}
