import 'package:file_selector/file_selector.dart';
// ignore: deprecated_member_use
import 'package:flutter/cupertino.dart';
// ignore: deprecated_member_use
import 'package:flutter/material.dart' show Icons;

import '../map/sky.dart';
import 'deployment_protocol.dart';
import 'local_spinal.dart';

export 'deployment_protocol.dart' show supportsDeployment;

/// The source project and Pi's suggested package are hints. Only the package
/// selected from this profile's library can reach the install confirmation.
class DeploymentPanel extends StatefulWidget {
  const DeploymentPanel(
      {super.key,
      required this.client,
      required this.snapshot,
      required this.organ,
      required this.accent,
      this.candidate,
      this.requestedItemId,
      this.onResult,
      this.onBusy});
  final LocalSpinal client;
  final SpinalSnapshot snapshot;
  final SpinalOrgan organ;
  final Color accent;
  final SpinalProject? candidate;
  final String? requestedItemId;
  final void Function(String message, bool failed)? onResult;
  final ValueChanged<bool>? onBusy;
  @override
  State<DeploymentPanel> createState() => _DeploymentState();
}

class _DeploymentState extends State<DeploymentPanel> {
  late DeploymentSession session = _newSession();
  DeploymentSession _newSession() =>
      DeploymentSession(widget.client, widget.snapshot, widget.organ);
  BoardInventory? board;
  List<BoardRelease>? library;
  List<String>? sources;
  String? source, busy, message, highlight;
  List<BoardRelease>? remote;
  InstallPlan? plan;
  bool failed = false;

  @override
  void didUpdateWidget(DeploymentPanel old) {
    super.didUpdateWidget(old);
    if (old.client != widget.client ||
        old.snapshot.profile != widget.snapshot.profile ||
        old.snapshot.port != widget.snapshot.port ||
        old.organ.id != widget.organ.id ||
        old.organ.kind != widget.organ.kind ||
        old.organ.boardKind != widget.organ.boardKind ||
        old.organ.hostId != widget.organ.hostId ||
        old.organ.protocol != widget.organ.protocol ||
        old.organ.version != widget.organ.version ||
        old.organ.ready != widget.organ.ready ||
        old.candidate?.id != widget.candidate?.id ||
        old.requestedItemId != widget.requestedItemId) {
      session = _newSession();
      board = null;
      library = null;
      plan = null;
      highlight = null;
      message = null;
      busy = null;
      _clearSources();
    }
  }

  void _clearSources() {
    source = null;
    sources = null;
    remote = null;
  }

  Future<void> run(
      String progress, Future<void> Function(DeploymentSession) task,
      {required String fallback, bool writing = false}) async {
    if (busy != null) return;
    final started = session;
    final finish = widget.onBusy;
    setState(() {
      busy = progress;
      message = null;
      failed = false;
      plan = null;
    });
    if (writing) finish?.call(true);
    try {
      await task(started);
    } catch (error) {
      if (!mounted || started != session) return;
      failed = true;
      message = error is DeploymentError ? error.message : fallback;
    } finally {
      if (writing) finish?.call(false);
      if (mounted && started == session) {
        setState(() => busy = null);
        if (message != null) widget.onResult?.call(message!, failed);
      }
    }
  }

  void read() => run('读取器官和本机应用库', (s) async {
        _clearSources();
        board = null;
        library = null;
        highlight = widget.requestedItemId;
        if (s.organ.ready) {
          try {
            final observed = await s.report();
            if (!mounted || session != s) return;
            board = observed;
          } on Exception catch (e) {
            if (!mounted || session != s) return;
            failed = true;
            message = e is DeploymentError ? e.message : '未读到板端槽位，请检查连接';
          }
        }
        try {
          final entries = await s.library();
          if (mounted && session == s) library = entries;
        } on Exception {
          if (!mounted || session != s) return;
          failed = true;
          message =
              message == null ? '未读到本机应用库，请检查脊髓版本' : '未读到完整应用状态，请检查连接和脊髓版本';
        }
      }, fallback: '未读到完整应用状态，请检查连接和脊髓版本');

  void prepare(BoardRelease package) => run('核对目标、固件和签名', (s) async {
        final checked = await s.prepare(package);
        if (!mounted || session != s) return;
        board = checked.inventory;
        plan = checked;
      },
          fallback: package.thirdParty
              ? '检查未通过，请核对固件和设备所有者的授权。没有变更信任。'
              : '未通过检查，请核对固件版本、签名和槽位状态');

  void write(String progress,
          Future<DeploymentResult> Function(DeploymentSession) request) =>
      run(progress, (s) async {
        final result = await request(s);
        if (!mounted || session != s) return;
        board = result.board;
        failed = !result.verified;
        message = result.message;
      }, fallback: '结果未确认，请先读取板端状态。没有自动重试', writing: true);

  void add(String progress,
          Future<BoardRelease?> Function(DeploymentSession) load) =>
      run(progress, (s) async {
        final item = await load(s);
        if (item == null || !mounted || session != s) return;
        _clearSources();
        final entries = await s.library();
        if (session != s) return;
        library = entries;
        highlight = item.id;
        message = item.name + ' 已入本机库，尚未安装';
      }, fallback: '未确认入库，请重新读取本机库并核对分享包、来源和版本');

  Future<BoardRelease?> choose(DeploymentSession s) async {
    final file = await openFile(acceptedTypeGroups: const [
      XTypeGroup(label: 'Spinal', extensions: ['spinalapp'])
    ], confirmButtonText: '导入本机库');
    if (file == null || !mounted || s != session) return null;
    if (!file.name.toLowerCase().endsWith('.spinalapp') ||
        await file.length() > DeploymentSession.maxBytes) {
      throw const DeploymentError('请选择 128 KB 以内的 .spinalapp');
    }
    final bytes = await file.readAsBytes();
    if (!mounted || s != session) return null;
    return s.importBytes(bytes);
  }

  void browse() => run('读取已配置的发布源', (s) async {
        _clearSources();
        final list = await s.sources();
        if (s == session) sources = list;
      }, fallback: '未读到发布源，请核对本机配置');

  void releases(String id) => run('校验发布目录', (s) async {
        remote = null;
        source = null;
        final items = await s.releases(id);
        if (s != session) return;
        source = id;
        remote = items;
      }, fallback: '未读到签名目录，请检查来源连接或发布者指纹');

  @override
  Widget build(BuildContext context) {
    final inventory = board;
    final checked = plan;
    final entries = library;
    final chosen = highlight ?? widget.requestedItemId;
    final requested = entries?.where((e) => e.id == chosen).firstOrNull;
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      caption('板载应用'),
      if (busy != null)
        Padding(
            padding: const EdgeInsets.symmetric(vertical: 16),
            child: Row(children: [
              CupertinoActivityIndicator(color: widget.accent),
              const SizedBox(width: 9),
              Expanded(child: Text(busy!, style: const TextStyle(fontSize: 13)))
            ]))
      else if (checked != null)
        ...review(checked)
      else ...[
        if (message != null) hint(message!, color: failed ? gold : jade),
        if (widget.candidate != null)
          hint('源码候选 · ' + widget.candidate!.name + '。请选择对应的签名发布包。'),
        if (entries == null || (inventory == null && widget.organ.ready))
          action(Icons.layers_outlined,
              widget.organ.ready ? '读取槽位与发布包' : '浏览本机发布包', read),
        if (inventory != null) ...slots(inventory),
        if (entries != null) ...[
          if (!widget.organ.ready) hint('器官离线，连接后可安装'),
          if (sources == null) ...[
            caption('本机发布包 · ' + session.kind.toUpperCase()),
            if (entries.isEmpty) hint('本机还没有适配此板型的签名包。'),
            if (chosen != null && requested == null)
              hint('指定发布包不在本机库中', color: gold),
            if (requested != null)
              releaseRow(requested, inventory, priority: true),
            for (final e in entries)
              if (e != requested) releaseRow(e, inventory),
            action(Icons.cloud_download_outlined, '从发布源获取', browse),
            action(Icons.file_open_outlined, '导入 .spinalapp 到本机库',
                () => add('检查分享包', choose)),
            if (inventory != null || !widget.organ.ready)
              action(Icons.refresh_rounded, '刷新应用状态', read),
          ] else
            ...sourceRows()
        ]
      ]
    ]);
  }

  List<Widget> slots(BoardInventory state) => [
        if (state.blocked != null) hint(state.blocked!, color: gold),
        if (state.versions.isEmpty && state.blocked == null) hint('当前没有已安装应用'),
        for (final e in state.versions.entries)
          action(
              state.active == e.key
                  ? Icons.stop_circle_outlined
                  : Icons.play_circle_outline,
              slotTitle(e.key) + ' · ' + (e.value?.toString() ?? '版本未知'),
              state.blocked != null ||
                      state.active != null && state.active != e.key
                  ? null
                  : () => write(
                      '等待启停回执',
                      (s) =>
                          s.control(state, e.key, start: state.active == null)),
              note: state.active == e.key
                  ? '停止'
                  : state.active == null && state.blocked == null
                      ? '启动'
                      : '已安装'),
      ];

  Widget releaseRow(BoardRelease item, BoardInventory? installed,
      {bool priority = false}) {
    final reason = installed?.conflict(item);
    final version = installed?.versions[item.slot];
    return action(
        priority ? Icons.stars_outlined : Icons.extension_outlined,
        item.name + ' · ' + item.version.toString(),
        installed == null || reason != null ? null : () => prepare(item),
        detail: item.id +
            ' · ' +
            slotTitle(item.slot) +
            (item.thirdParty ? ' · 第三方' : ''),
        note: installed == null
            ? '本机'
            : reason == '已安装' || reason == '设备版本更高'
                ? reason
                : installed.active == item.slot
                    ? '先停止'
                    : reason != null
                        ? '不可用'
                        : version != null && version < item.version
                            ? '有更新'
                            : '检查');
  }

  List<Widget> review(InstallPlan checked) {
    final app = checked.package;
    final old = checked.inventory.versions[app.slot];
    final replaced = checked.replaces;
    final verb = checked.updating
        ? '更新'
        : replaced.isEmpty
            ? '安装'
            : '替换';
    return [
      hint(widget.organ.name + '  ·  ' + widget.organ.id, color: paper),
      hint(app.name + '  ·  ' + app.id, color: widget.accent),
      hint(slotTitle(app.slot) +
          ' 槽  ·  ' +
          (checked.updating ? (old?.toString() ?? '版本未知') + ' → ' : '') +
          app.version.toString()),
      if (replaced.isNotEmpty)
        hint(
            '将覆盖 ' +
                replaced.map(slotTitle).join('、') +
                (replaced.contains(checked.inventory.active)
                    ? '，并停止运行中的应用'
                    : ''),
            color: gold),
      if (checked.updating) hint('将替换当前槽位的内容', color: gold),
      hint('签名和固件已核对  ·  ' + checked.firmware),
      if (app.thirdParty && app.publisher != null)
        hint('发布者指纹  ' + app.publisher!),
      action(Icons.download_rounded, '确认' + verb,
          () => write('正在写入，完成后回读槽位', (s) => s.install(checked))),
      action(Icons.close_rounded, '取消', () => setState(() => plan = null)),
    ];
  }

  List<Widget> sourceRows() => [
        caption('发布源 · 仅获取到本机'),
        if (sources!.isEmpty) hint('尚未配置发布源，可改用签名分享包。'),
        for (final id in sources!)
          action(Icons.cloud_outlined, id, () => releases(id)),
        if (remote != null) ...[
          if (remote!.isEmpty) hint('该发布源没有适配此板型的应用'),
          for (final item in remote!)
            action(
                Icons.download_rounded,
                item.name + ' · ' + item.version.toString(),
                (item.localVersion ?? 0) >= item.version
                    ? null
                    : () => add('下载并校验签名', (s) => s.fetch(source!, item)),
                note: (item.localVersion ?? 0) >= item.version ? '本机已有' : '获取',
                detail: item.id +
                    (item.localVersion == null
                        ? ''
                        : ' · 本机 ' + item.localVersion.toString()))
        ],
        action(
            Icons.arrow_back_rounded, '返回本机库', () => setState(_clearSources)),
      ];

  Widget action(IconData icon, String title, VoidCallback? tap,
          {String? note, String? detail}) =>
      CupertinoButton(
          onPressed: tap,
          padding: const EdgeInsets.symmetric(vertical: 8),
          child: Row(children: [
            Icon(icon, color: tap == null ? mist : widget.accent, size: 18),
            const SizedBox(width: 8),
            Expanded(
                child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                  Text(title,
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: TextStyle(
                          fontSize: 14, color: tap == null ? mist : paper)),
                  if (detail != null)
                    Text(detail,
                        style: const TextStyle(fontSize: 11, color: mist),
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis)
                ])),
            if (note != null)
              Text(note,
                  style: TextStyle(
                      color: tap == null ? mist : widget.accent, fontSize: 12))
          ]));
  Widget caption(String value) => Padding(
      padding: const EdgeInsets.only(top: 13, bottom: 6),
      child: Text(value, style: TextStyle(fontSize: 12, color: widget.accent)));
  Widget hint(String value, {Color color = mist}) => Padding(
      padding: const EdgeInsets.symmetric(vertical: 5),
      child: Text(value,
          style: TextStyle(fontSize: 13, height: 1.45, color: color)));
}
