part of 'desktop_home.dart';

extension _Inspector on _DesktopHomeState {
  Widget inspector() {
    final g = focus;
    final chosen = picked;
    final tone = deep ? accent : g?.color ?? accent;
    final heading = search ? '搜索地图' : chosen?.title ?? name(g!);
    return glass(
        Padding(
            padding: const EdgeInsets.fromLTRB(20, 16, 16, 19),
            child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Row(children: [
                    if (chosen != null)
                      button('返回上层', Icons.arrow_back_rounded, back,
                          color: tone)
                    else
                      Icon(g?.icon ?? Icons.search_rounded,
                          size: 21, color: tone),
                    const SizedBox(width: 9),
                    Expanded(
                        child: Text(heading,
                            maxLines: 2,
                            overflow: TextOverflow.ellipsis,
                            style: const TextStyle(
                                fontSize: 18, fontWeight: FontWeight.w600))),
                    button('收起详情', Icons.close_rounded, dismiss),
                  ]),
                  const SizedBox(height: 12),
                  if (search)
                    CupertinoTextField(
                        controller: query,
                        focusNode: searchFocus,
                        autofocus: true,
                        placeholder: '输入器官、应用或能力',
                        padding: const EdgeInsets.all(11),
                        style: const TextStyle(fontSize: 14, color: paper),
                        onChanged: (_) => updateSearch(),
                        onSubmitted: (_) {
                          final hit = results.firstOrNull;
                          if (hit != null) visit(hit.group, entry: hit);
                        }),
                  Flexible(
                      child: SingleChildScrollView(
                          key: ValueKey((g, selected, search, query.text)),
                          child: Padding(
                              padding: const EdgeInsets.only(right: 4),
                              child: Column(
                                  crossAxisAlignment:
                                      CrossAxisAlignment.stretch,
                                  children: [
                                    if (search) ...[
                                      caption('在两张地图中查找'),
                                      if (results.isEmpty)
                                        paragraph('没有匹配项，试试设备型号或能力名称。'),
                                      for (final e in results) row(e)
                                    ] else if (chosen != null)
                                      ...entryInfo(chosen)
                                    else if (g == Group.brain)
                                      PiPanel(
                                          locked: writing,
                                          deploymentBuilder: (_, elf) =>
                                              InkDeployPanel(
                                                  client: client,
                                                  snapshot: snapshot,
                                                  elf: elf,
                                                  accent: tone,
                                                  onBusy: lockDeployment,
                                                  onSignal:
                                                      (text, back, failed) {
                                                    if (mounted)
                                                      pulse(Group.brain.name,
                                                          text,
                                                          back: back,
                                                          fail: failed);
                                                  }),
                                          session: pi,
                                          snapshot: snapshot,
                                          client: client,
                                          accent: tone,
                                          onPlan: plan)
                                    else if (g == Group.lab)
                                      SignalLab(
                                          key: ValueKey(snapshot?.port),
                                          accent: tone,
                                          send: sample
                                              ? null
                                              : (mood) => client.firstSignal(
                                                  mood: mood),
                                          onResult: (ok) => pulse(
                                              Group.lab.name,
                                              sample
                                                  ? '本地表情预览'
                                                  : ok
                                                      ? '虚拟屏幕  ·  已收到回执'
                                                      : '虚拟屏幕  ·  未收到回执',
                                              fail: !ok))
                                    else if (g == Group.memory) ...[
                                      if (sample)
                                        paragraph(
                                            '海马体把你的记忆、私人应用和备份保存在本机。连接自己的脊髓后，这里只显示统计。')
                                      else ...[
                                        metric('记忆',
                                            snapshot!.memoryCount?.toString()),
                                        metric(
                                            '私人应用',
                                            snapshot!.personalApps.length
                                                .toString()),
                                        metric('备份',
                                            snapshot!.backupCount?.toString()),
                                        if (snapshot!.storageBytes
                                            case final bytes?)
                                          metric(
                                              '本地占用',
                                              (bytes / 1048576)
                                                      .toStringAsFixed(1) +
                                                  ' MB'),
                                        paragraph('这里只显示本机统计，不读取记忆正文。'),
                                        action(
                                            '查看我的应用', Icons.folder_open_rounded,
                                            () {
                                          go(true);
                                          visit(Group.personal);
                                        })
                                      ]
                                    ] else if (g == Group.core) ...[
                                      if (apps) ...[
                                        paragraph(sample
                                            ? '体验官方应用示例。'
                                            : '本机脊髓提供的源码项目，按主要器官分类。'),
                                        for (final group in atlas.groups(true))
                                          action(group.title, group.icon,
                                              () => visit(group),
                                              note: note(group))
                                      ] else ...[
                                        if (sample) ...[
                                          paragraph(error ?? '尚未连接本机脊髓。'),
                                          paragraph(
                                              '首次启动会在本机创建海马体。保留已有配置，随 App 启停。'),
                                          if (starting)
                                            const CupertinoActivityIndicator()
                                          else
                                            action(
                                                '启动本机脊髓',
                                                Icons
                                                    .power_settings_new_rounded,
                                                startService),
                                        ] else ...[
                                          paragraph(service.running
                                              ? '由 App 托管 · 随 App 退出'
                                              : '复用本机服务 · 退出 App 后继续运行'),
                                          if (service.running)
                                            action(
                                                '随 App 启动',
                                                Icons
                                                    .power_settings_new_rounded,
                                                () => remember(!resumeService),
                                                note: resumeService
                                                    ? '已开启'
                                                    : '已关闭'),
                                          metric('本机端口',
                                              snapshot!.port.toString()),
                                          metric(
                                              '器官与适配器',
                                              snapshot!.organs.length
                                                  .toString()),
                                          metric('当前可调用',
                                              snapshot!.readyCount.toString()),
                                          metric(
                                              '已登记链路',
                                              snapshot!.links.length
                                                  .toString()),
                                          paragraph('地图按能力归类。点击分类查看具体器官和连接路径。')
                                        ],
                                        action('刷新连接', Icons.refresh_rounded,
                                            refresh),
                                        action(
                                            '向虚拟屏幕发信号',
                                            Icons.favorite_border_rounded,
                                            () => visit(Group.lab)),
                                      ]
                                    ] else ...[
                                      if (g == Group.links)
                                        paragraph(
                                            '神经节把不同宿主上的器官接入脊髓。点击宿主查看它连接的器官。'),
                                      if (members.isEmpty)
                                        paragraph(g == Group.personal
                                            ? '还没有私人项目。个人应用只在你的海马体里登记。'
                                            : '当前没有登记项目。')
                                      else ...[
                                        caption(apps
                                            ? g == Group.personal
                                                ? '私人项目  ·  仅本机'
                                                : '官方源码  ·  按用途分类'
                                            : sample
                                                ? '示例  ·  未连接设备'
                                                : '点击节点查看详情'),
                                        for (final e in members) row(e)
                                      ]
                                    ]
                                  ]))))
                ])),
        radius: 22);
  }

  Iterable<Entry> get results {
    final q = query.text.trim().toLowerCase();
    return [...atlas.devices, ...atlas.projects].where((e) => e.matches(q));
  }

  List<Widget> entryInfo(Entry e) {
    final o = e.organ, h = e.host;
    if (o != null) {
      final host =
          atlas.devices.where((v) => v.host?.id == o.hostId).firstOrNull;
      return [
        metric('状态', e.subtitle(sample)),
        if (o.kind.isNotEmpty) metric('类型', o.kind),
        if (o.protocol.isNotEmpty) metric('连接', o.protocol),
        if (o.version != null) metric('固件', o.version),
        if (host != null)
          action(host.title, host.icon, () => visit(host.group, entry: host),
              note: '宿主')
        else if (!sample && o.hostId == snapshot!.localHostId)
          metric('宿主', '这台 Mac'),
        if (staged != null) ...[
          caption('当前候选'),
          paragraph(staged!.title +
              (e.accepts(staged!) ? '  ·  型号匹配，尚未部署' : '  ·  未确认适配')),
        ],
        if (!sample && o.ready) ...[
          if (piTask != null && piTask?['action'] != 'open')
            paragraph('Pi 已准备好建议，请核对目标和参数后再执行。'),
          if (supportsDeployment(o))
            DeploymentPanel(
                key: ValueKey((snapshot!.profile, o.id, 'deploy')),
                client: client,
                snapshot: snapshot!,
                organ: o,
                accent: accent,
                candidate: staged != null && e.accepts(staged!)
                    ? staged!.project
                    : null,
                requestedItemId: piTask?['item_id'],
                onBusy: lockDeployment,
                onResult: (text, failed) {
                  if (mounted) pulse(e.id, text, fail: failed);
                }),
          if (controlActions(o).isNotEmpty)
            OrganControls(
                key: ValueKey((snapshot!.profile, o.id, 'controls')),
                organ: o,
                accent: accent,
                call: (tool, args) =>
                    client.tool(snapshot!, tool, args, organ: o),
                plan: piTask?['action'] == 'invoke' ? piTask : null,
                onDispatch: (text) {
                  if (mounted) pulse(e.id, text, back: false);
                },
                onResult: (text, ok) {
                  if (mounted) pulse(e.id, text, fail: !ok);
                }),
        ],
        if (o.capabilities.isNotEmpty) ...[
          caption(sample ? '示例能力' : '能力  ·  亮点表示可调用'),
          for (final c in o.capabilities)
            Padding(
                padding: const EdgeInsets.symmetric(vertical: 5),
                child: Row(children: [
                  dot(o.ready && o.availableCapabilities.contains(c)
                      ? jade
                      : mist.withValues(alpha: .35)),
                  const SizedBox(width: 10),
                  Expanded(child: Text(c, style: const TextStyle(fontSize: 13)))
                ]))
        ],
        if (atlas.projects.any(e.accepts)) ...[
          caption('相关应用源码'),
          for (final a in atlas.projects.where(e.accepts)) row(a)
        ],
      ];
    }
    if (h != null) {
      final attached = atlas.devices.where((v) =>
          v.organ?.hostId == h.id ||
          snapshot!.links.any((l) => l.from == h.id && l.to == v.organ?.id));
      return [
        metric('状态', e.subtitle(sample)),
        caption('登记的器官'),
        if (attached.isEmpty) paragraph('暂未查到此宿主下的器官。'),
        for (final v in attached) row(v)
      ];
    }
    final matches = atlas.devices.where((d) => d.accepts(e));
    return [
      metric('来源', e.subtitle(sample)),
      if (e.project!.id == 'official:ee05-calendar')
        Padding(
            padding: const EdgeInsets.symmetric(vertical: 12),
            child: Image.asset('assets/ee05-monthly.png',
                height: 148, fit: BoxFit.contain)),
      if (e.group.target != null || matches.isNotEmpty) ...[
        if (e.group.target != null) metric('关联型号', e.group.title),
        paragraph('选为候选后可拖到匹配的器官上。打开槽位，选择签名发布包并确认安装。'),
        action('带回神经地图', Icons.hub_outlined, () => stage(e)),
        caption(sample ? '匹配示例' : '匹配的器官'),
        if (matches.isEmpty) paragraph('此机体暂未登记对应器官。'),
        for (final d in matches)
          action(d.title, d.icon, () => stage(e, device: d),
              note: d.subtitle(sample))
      ] else
        paragraph(e.group == Group.personal
            ? '项目保存在本机海马体，未读取源码。'
            : '此源码项目未标明单一目标型号。请按项目说明核对运行环境。'),
    ];
  }

  Widget row(Entry e) => action(e.title, e.icon, () => visit(e.group, entry: e),
      note: e.subtitle(sample));
  Widget action(String text, IconData icon, VoidCallback onTap,
          {String? note}) =>
      CupertinoButton(
          padding: const EdgeInsets.symmetric(vertical: 10),
          onPressed: onTap,
          child: Row(children: [
            Icon(icon, size: 18, color: accent),
            const SizedBox(width: 10),
            Expanded(
                child: Text(text,
                    style: const TextStyle(color: paper, fontSize: 14),
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis)),
            if (note != null)
              Text(note,
                  style: TextStyle(
                      color: note == '可调用' ? jade : mist, fontSize: 12)),
            const SizedBox(width: 4),
            const Icon(Icons.chevron_right, size: 16, color: mist)
          ]));
  Widget caption(String text) => Padding(
      padding: const EdgeInsets.only(top: 14, bottom: 5),
      child: Text(text,
          style: TextStyle(fontSize: 12, color: accent, letterSpacing: .4)));
  Widget paragraph(String text) => Padding(
      padding: const EdgeInsets.only(top: 6, bottom: 9),
      child: Text(text,
          style: const TextStyle(fontSize: 13.5, height: 1.6, color: mist)));
  Widget metric(String label, String? value) => Padding(
      padding: const EdgeInsets.symmetric(vertical: 7),
      child: Row(children: [
        Text(label, style: const TextStyle(color: mist, fontSize: 13)),
        const SizedBox(width: 12),
        Expanded(
            child: Text(value ?? '暂无数据',
                textAlign: TextAlign.right,
                style: const TextStyle(color: paper, fontSize: 14)))
      ]));
}
