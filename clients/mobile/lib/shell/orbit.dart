part of 'usb_diagnostics.dart';

class _Orbit extends StatefulWidget {
  const _Orbit(this.usb, this.update);
  final UpdateView update;
  final _UsbDiagnosticsPageState usb;
  @override
  State<_Orbit> createState() => _OrbitState();
}

typedef _Star = OrbitNode;

class _OrbitState extends State<_Orbit>
    with TickerProviderStateMixin
    implements BrainSignals {
  _UsbDiagnosticsPageState get usb => widget.usb;
  late final AnimationController pulse =
      AnimationController(vsync: this, duration: const Duration(seconds: 14))
        ..repeat();
  List<String> kinds = const [];
  final catalogs = <String, List<Map>>{};
  final loading = <String>{};
  final failed = <String>{};
  final picks = <String>{};
  SharedPreferences? prefs;
  String? focus, selected, notice;
  Map? owner;
  bool get signals => focus == 'usb' && selected == 'live-signals';
  bool get ownership => focus == 'usb' && selected == 'ownership';
  bool get claimed => owner?['owned'] == true;
  static const _device = _UsbDiagnosticsPageState._channel;

  Future<void> ownerFlow(int action) async {
    if (locked || !usb._connected) return;
    setState(() {
      testing = true;
      notice = '正在读取 EE05 归属';
    });
    try {
      final info = await _device.invokeMapMethod('ownerStatus');
      if (!mounted || info == null) return;
      if (action != 0 &&
          (owner?['device'] != info['device'] ||
              owner?['epoch'] != info['epoch'] ||
              owner?['boot'] != info['boot'])) {
        owner = info;
        throw const FormatException('器官或归属发生变化，请重新选择');
      }
      owner = info;
      if (action == 0) {
        notice = null;
        return;
      }
      if (info['active'] != 0) throw const FormatException('请先停止运行中的应用');
      final args = <String, Object?>{
        'action': action,
        'boot': info['boot'],
        'epoch': info['epoch'],
        'device': info['device']
      };
      String prompt =
          action == 2 ? '只抹除血契，保留 Wi-Fi、壁纸和书页' : '恢复出厂会清除 Wi-Fi、应用、壁纸和书页';
      if (action == 1 || action == 4) {
        setState(() => notice = action == 1 ? '选自己 Agent 签发的应用包' : '选要安装的应用包');
        final file = await openFile(acceptedTypeGroups: [
          const XTypeGroup(
              label: 'Body',
              extensions: ['spinalapp'],
              mimeTypes: ['application/json', 'application/octet-stream'])
        ]);
        if (file == null) {
          notice = null;
          return;
        }
        if (await file.length() > 12288) throw const FormatException('分享包过大');
        final package = jsonDecode(await file.readAsString()) as Map;
        final metadata = package['metadata'] as Map;
        final slot = usb._slots
            .where(
                (s) => s['key'] == metadata['app'] && s['installable'] == true)
            .firstOrNull;
        if (slot == null ||
            metadata['kind'] != 'ee05' ||
            package['format'] != 'spinal-app-v1')
          throw const FormatException('请选择 EE05 签名应用');
        if (action == 4 && metadata['firmware'] != usb._report['firmware'])
          throw const FormatException('应用与当前固件不匹配');
        args.addAll({
          'app': slot['id'],
          'metadata': metadata,
          'id': package['id'],
          'key': base64Decode(package['publisher']),
          'elf': base64Decode(package['elf']),
          'manifest': base64Decode(package['manifest']),
          'signature': base64Decode(package['signature'])
        });
        final verified = await _device.invokeMapMethod('checkPublisher', args);
        final hash = verified!['fingerprint'] as String;
        final code = hash.substring(0, 8).toUpperCase();
        prompt = action == 1
            ? '认主 · 只信任自己的 Agent，核对 $code'
            : hash == info['fingerprint']
                ? '同主应用，正在安装'
                : '异主应用 · 仅本次 · 核对 $code';
      }
      if (!mounted) return;
      setState(() => notice = prompt.startsWith('同主')
          ? prompt
          : '$prompt。EE05 长按 B2 ${action == 3 ? 5 : 2} 秒，B1 取消');
      final result = await _device.invokeMapMethod('ownerAction', args);
      if (!mounted) return;
      if (action == 3) {
        notice = result?['resetPending'] == true
            ? '已收到清除请求，保持供电，重启后重新连接核对'
            : '未收到清除回执';
        owner = null;
        return;
      }
      if (action == 1 || action == 2) owner = result;
      notice = switch (action) {
        1 => '已认主，后续同主应用可直接安装',
        2 => '已抹除血契，保留本机内容',
        _ => result?['alreadyInstalled'] == true ? '已安装' : '已收到板端安装回执'
      };
      await usb._elf('elfVersions');
    } on PlatformException catch (e) {
      notice = e.message ?? '请重新连接 EE05 读取状态';
    } on FormatException catch (e) {
      notice = e.message;
    } catch (_) {
      notice = '无法读取签名应用，请检查分享包和连接';
    } finally {
      if (mounted) setState(() => testing = false);
    }
  }

  bool cloud = false, abyss = false, testing = false;
  Offset pan = Offset.zero;
  double zoom = 1;
  int page = 0;
  bool get asking => focus == 'brain' && selected == 'ask';
  bool thinking = false;
  int quotaRevision = 0;
  String? remote;
  String phase = '';
  late final flight = AnimationController(
      vsync: this, duration: const Duration(milliseconds: 730));
  @override
  void beginTask() {
    flight.reset();
    setState(() {
      thinking = true;
      remote = null;
      phase = '';
    });
  }

  @override
  void sendSignal(String? id) {
    if (!mounted) return;
    setState(() {
      remote = id;
      phase = '等待回执';
    });
    flight.forward(from: 0);
  }

  @override
  void endTask(bool failed, bool queried) {
    if (!mounted) return;
    setState(() {
      thinking = false;
      if (queried) quotaRevision++;
      if (phase.isNotEmpty) {
        phase = failed ? '未确认' : '收到回执';
        if (!failed && flight.isCompleted) flight.reverse();
      }
    });
  }

  Widget reserve(Widget child) {
    final id = prefs?.getString('ink.profile');
    final profile = inkProviders.containsKey(id) ? id! : 'codex';
    final model =
        prefs?.getString('ink.model.$profile') ?? inkProviders[profile]!.$2;
    return PlanOrbit(profile, model, abyss, quotaRevision, node: child);
  }

  bool get locked => thinking || usb._busy || testing || widget.update.busy;
  int trialPalette = 0;
  bool trialSmile = false;
  bool get previewing => focus == 'phone' && selected == 'lcd-preview';
  bool get updating => focus == 'phone' && selected == 'body-update';
  String get kind => usb._descriptor['kind']?.toString() ?? '';
  Map get elf => usb._report['elf'] as Map? ?? const {};
  String get board => usb._descriptor['name']?.toString() ?? 'USB 器官';
  String get target => cloud ? focus ?? '' : kind;
  String get token => '$target/$selected';
  bool get saved =>
      prefs?.getString('ee05.lastIp') != null &&
      prefs?.getString('ee05.lastDeviceId') != null;
  Color get light => abyss ? const Color(0xffa7f2bb) : const Color(0xff83eaff);
  Color get gold => abyss ? const Color(0xffffb889) : const Color(0xffffcf80);

  @override
  void initState() {
    super.initState();
    flight.addStatusListener((status) {
      if (status == AnimationStatus.completed && phase == '收到回执')
        flight.reverse();
    });
    restore();
  }

  Future<void> restore() async {
    final store = await SharedPreferences.getInstance();
    List<String>? targets;
    try {
      targets = await _UsbDiagnosticsPageState._catalogChannel
          .invokeListMethod<String>('targets');
    } on MissingPluginException {
      // USB catalogs are available only on Android.
    }
    if (!mounted) return;
    setState(() {
      kinds = targets ?? const [];
      prefs = store;
      abyss = store.getBool('map.abyss') ?? false;
      picks.addAll(store.getStringList('map.picks') ?? []);
    });
  }

  @override
  void didUpdateWidget(_Orbit old) {
    super.didUpdateWidget(old);
    if (focus == 'usb' && !usb._connected && !usb._busy) {
      focus = null;
      selected = null;
      page = 0;
    }
  }

  @override
  void dispose() {
    flight.dispose();
    pulse.dispose();
    super.dispose();
  }

  Future<void> load(String k) async {
    if (!kinds.contains(k) || !loading.add(k)) return;
    setState(() => failed.remove(k));
    try {
      final items = await _UsbDiagnosticsPageState._catalogChannel
          .invokeListMethod<Map>('list', {'kind': k});
      catalogs[k] = (items ?? []).where((a) => a['kind'] == k).toList();
    } on PlatformException {
      failed.add(k);
    } finally {
      if (mounted) setState(() => loading.remove(k));
    }
  }

  Map<String, Map> get apps {
    final result = <String, Map>{};
    final build = usb._compatibility;
    for (final a in catalogs[target] ?? const <Map>[]) {
      if (!cloud && a['firmware'] != build) continue;
      final key = a['app'] as String;
      if ((result[key]?['release'] ?? -1) < a['release']) result[key] = a;
    }
    return result;
  }

  void change(String? value, {bool? explore}) {
    setState(() {
      cloud = explore ?? cloud;
      focus = value;
      selected = null;
      notice = null;
      page = 0;
    });
    if (value != null && (cloud || value == 'usb')) load(target);
  }

  void back() {
    if (locked) return;
    usb.clearStatus();
    if (asking) {
      flight.reset();
      remote = null;
      phase = '';
    }
    if (selected != null) {
      setState(() {
        selected = null;
        notice = null;
      });
    } else if (focus != null) {
      change(null);
    } else if (cloud) {
      change(null, explore: false);
    } else {
      setState(() {
        pan = Offset.zero;
        zoom = 1;
      });
    }
  }

  Future<void> route(Widget view, {bool maintenance = false}) async {
    if (maintenance && usb._connected) await usb._stop();
    if (!mounted) return;
    await Navigator.of(context)
        .push(CupertinoPageRoute<dynamic>(builder: (_) => view));
    if (!mounted) return;
    if (maintenance) {
      change(null);
      await usb._scan(connectSingle: true);
    } else {
      setState(() {});
    }
  }

  Future<void> testScreen() async {
    setState(() {
      testing = true;
      notice = '等待墨水屏刷新';
    });
    try {
      await const MethodChannel('body/ee05_setup').invokeMethod('screenTest', {
        'ip': prefs!.getString('ee05.lastIp'),
        'deviceId': prefs!.getString('ee05.lastDeviceId')
      });
      notice = '已收到刷新回执，请看墨水屏';
    } on PlatformException catch (e) {
      notice = e.message ?? '检查已保存的 Wi-Fi 连接';
    } finally {
      if (mounted) setState(() => testing = false);
    }
  }

  void pick(String id, bool on) {
    setState(() {
      if (on) {
        picks.add(id);
      } else {
        picks.remove(id);
      }
    });
    prefs?.setStringList('map.picks', picks.toList());
  }

  Future<void> deploy(Map slot, Map app) async {
    final id = token;
    await usb._officialApps(onlySlot: slot['id'], chosen: app);
    if (!mounted) return;
    if ((elf['releases'] as Map?)?['${slot['id']}'] == app['release'] ||
        usb._elfMessage == '板端已确认安装，已重读清单' ||
        usb._elfMessage == '已安装') pick(id, false);
  }

  _Star node(String id, String name, IconData icon, VoidCallback tap,
          [String note = '']) =>
      (id: id, name: name, icon: icon, tap: tap, note: note);
  void maintenance() =>
      route(const UsbDiagnosticsPage(advanced: true), maintenance: true);
  void setup() => route(const Ee05SetupPage());
  Future<void> scan() async {
    change(null);
    await usb._scan(connectSingle: true);
    if (mounted && !usb._connected && usb._devices.length > 1) maintenance();
  }

  List<_Star> get roots => cloud
      ? [
          node('cloud', '云固件管理', Icons.cloud_outlined,
              () => change(null, explore: false), '返回设备星系'),
          for (final k in kinds)
            node(
                k,
                k.toUpperCase(),
                k == 'ee05'
                    ? Icons.chrome_reader_mode_outlined
                    : Icons.watch_outlined,
                () => change(k),
                picks.any((p) => p.startsWith('$k/')) ? '已选候选' : '官方应用'),
        ]
      : [
          node('phone', '这台手机', Icons.phone_android, () => change('phone'),
              usb._connected ? '设置' : '试玩 · 设置'),
          if (usb._connected)
            node(
                'usb',
                board,
                Icons.memory,
                () => change('usb'),
                picks.any((p) => p.startsWith('$kind/'))
                    ? '有候选'
                    : 'USB · ${usb._report['firmware'] ?? '已连接'}')
          else
            node('scan', 'USB 接入', Icons.usb_rounded, scan,
                usb._devices.isEmpty ? '插线后轻触' : '重新识别'),
          node(
              'explore',
              '云应用',
              Icons.blur_circular,
              () => change(null, explore: true),
              picks.isEmpty ? '探索' : '${picks.length} 个候选'),
          node('brain', 'Pi 大脑', Icons.psychology, () => change('brain'),
              '特异器官'),
          node('add', '无线配网', Icons.wifi_tethering, setup, 'EE05 配网'),
          if (saved)
            node('saved', 'EE05 · Wi-Fi', Icons.wifi, () => change('saved'),
                '已保存'),
        ];
  String slotStatus(Map s) {
    final id = s['id'], key = s['key'];
    final now = (elf['releases'] as Map?)?['$id'];
    final latest = apps[key]?['release'];
    if (latest is int && now is int && latest > now) return '有更新';
    if (picks.contains('$kind/$key') && latest != null) return '候选';
    if (elf['active'] == id) return '运行中';
    if (elf['installed']?.contains(id) == true) return '已安装';
    return elf['boot'] == null ? '未读取' : '空闲';
  }

  IconData glyph(String key) => switch (key) {
        'calendar' => Icons.calendar_month,
        'today' => Icons.today,
        'reader' => Icons.menu_book,
        'wallpaper' => Icons.landscape,
        'pointer' => Icons.mouse_outlined,
        _ => Icons.apps_outlined
      };
  _Star appNode(String key, String title, String sub) => node(
      'app/$key',
      title,
      glyph(key),
      () => setState(() {
            selected = key;
            notice = null;
          }),
      sub);
  List<_Star> get children {
    if (cloud)
      return [
        for (final a in apps.values)
          appNode(a['app'], a['name'],
              picks.contains("$target/${a['app']}") ? '候选' : ''),
        if (!loading.contains(target))
          node('retry', '刷新目录', Icons.refresh, () => load(target)),
      ];
    switch (focus) {
      case 'brain':
        return [
          node('ask', '交给 Pi', Icons.auto_awesome,
              () => setState(() => selected = 'ask')),
          node('usage', '套餐额度', Icons.donut_large,
              () => route(PiBrain(usb, usage: true))),
          node('models', '模型与登录', Icons.hub,
              () => route(const InkStudio(modelsOnly: true))),
          node('memory', '海马体', Icons.blur_circular,
              () => route(MemoryPage(abyss: abyss)), '扫码同步'),
          node('spinal', '脊髓 MCP', Icons.settings_input_antenna,
              () => route(PiBrain(usb, connection: true))),
          node('dev', '开发应用', Icons.developer_mode,
              () => route(PiBrain(usb, develop: true))),
          node(
              'library', '应用部署', Icons.apps, () => change(null, explore: true)),
        ];
      case 'phone':
        return [
          node('app/lcd-preview', 'LCD147 试玩', Icons.palette_outlined, () {
            setState(() {
              selected = 'lcd-preview';
              trialPalette = 0;
              trialSmile = false;
              notice = null;
            });
          }, '无需设备'),
          node('app/body-update', '应用更新', Icons.system_update, () {
            setState(() => selected = 'body-update');
            if (!widget.update.available) widget.update.request();
          }),
          node('theme', abyss ? '切换星系' : '克苏鲁',
              abyss ? Icons.auto_awesome : Icons.visibility_outlined, () {
            setState(() => abyss = !abyss);
            prefs?.setBool('map.abyss', abyss);
          }),
          node('nerve', '神经链路', Icons.hub_outlined,
              () => usb.widget.nerve?.call(false)),
          node('organ', '手机器官', Icons.sensors,
              () => usb.widget.nerve?.call(true)),
          node('repair', 'USB 维护', Icons.build_outlined, maintenance),
          node('cast', 'LCD147 图传', Icons.cast,
              () => route(const ScreenPreviewPage())),
        ];
      case 'saved':
        return [
          node('test', '测试刷屏', Icons.gradient, testScreen),
          node('wifi', '重新配网', Icons.wifi, setup)
        ];
      case 'usb':
        return [
          for (final s in usb._slots)
            if (!usb._buildMatched ||
                apps.containsKey(s['key']) ||
                elf['installed']?.contains(s['id']) == true)
              appNode(s['key'], s['name'], slotStatus(s)),
          if (usb._has('imu'))
            node(
                'app/live-signals',
                '实时感知',
                Icons.explore_outlined,
                () => setState(() {
                      selected = 'live-signals';
                      notice = null;
                    })),
          if (usb._feature('firmware.usb'))
            node('firmware', '固件更新', Icons.system_update_alt,
                usb._officialEe05Firmware),
          if (usb._feature('canvas.project'))
            node('cast', '图传', Icons.cast,
                () => route(const ScreenPreviewPage())),
          if (usb._feature('owner.buttons'))
            node('app/ownership', '血契', Icons.fingerprint, () {
              setState(() {
                selected = 'ownership';
                owner = null;
                notice = null;
              });
              ownerFlow(0);
            })
          else
            node('repair', '维护', Icons.build_outlined, maintenance),
          if (usb._feature('panel.rgb565'))
            node('panel', '光栅工坊', Icons.palette_outlined,
                () => route(const PanelStudio())),
          if (usb._feature('ink'))
            node('ink', 'AI 墨水工坊', Icons.auto_awesome,
                () => route(const InkStudio(ai: true))),
          node('refresh', '刷新', Icons.refresh, () {
            load(kind);
            usb._elf('elfVersions');
          }),
        ];
    }
    return [];
  }

  Map? get slot => usb._slots.where((s) => s['key'] == selected).firstOrNull;
  List<_Star> get actions {
    if (previewing)
      return [
        node('tint', '换配色', Icons.palette_outlined,
            () => setState(() => trialPalette++)),
        node('expression', '换表情', Icons.tag_faces,
            () => setState(() => trialSmile = !trialSmile)),
        node(
            'restore',
            '还原',
            Icons.refresh,
            () => setState(() {
                  trialPalette = 0;
                  trialSmile = false;
                })),
      ];
    if (signals)
      return [
        if (usb._has('canvas.input-test'))
          node('touch', usb._touchTesting ? '结束测试' : '触摸测试',
              Icons.touch_app_outlined, usb._toggleTouchTest),
      ];
    if (ownership) {
      if (owner == null)
        return [
          node('retry-owner', '重试', Icons.refresh, () => ownerFlow(0)),
          node('maintenance', '维护', Icons.build_outlined, maintenance)
        ];
      if ((elf['active'] ?? 0) != 0)
        return [
          node('stop', '停止应用', Icons.stop, () async {
            await usb._elf('elfStop');
            if (mounted) await ownerFlow(0);
          })
        ];
      return [
        if (!claimed)
          node('claim', '滴血认主', Icons.fingerprint, () => ownerFlow(1))
        else
          node('local', '安装分享包', Icons.download, () => ownerFlow(4)),
        if (claimed) node('unbind', '抹除血契', Icons.link_off, () => ownerFlow(2)),
        node('reset', '恢复出厂', Icons.restart_alt, () => ownerFlow(3)),
      ];
    }
    if (updating)
      return [
        if (!widget.update.busy)
          node('request', widget.update.available ? '下载并安装' : '重新检查',
              Icons.system_update, widget.update.request)
      ];
    final a = apps[selected], s = slot;
    if (cloud)
      return [
        node(
            'pick',
            picks.contains(token) ? '移出候选' : '加入候选',
            picks.contains(token) ? Icons.remove : Icons.add,
            () => pick(token, !picks.contains(token))),
        node('return', '设备星系', Icons.home_outlined,
            () => change(null, explore: false)),
      ];
    if (s == null) return [];
    final id = s['id'] as int;
    final present = elf['installed']?.contains(id) == true;
    final current = (elf['releases'] as Map?)?['$id'];
    final active = elf['active'] == id;
    return [
      if (a != null &&
          !active &&
          !loading.contains(target) &&
          !failed.contains(target) &&
          s['installable'] == true &&
          elf['boot'] != null &&
          (!present || current is int && current < a['release']))
        node(
            'deploy',
            present
                ? '更新'
                : picks.contains(token)
                    ? '部署'
                    : '安装',
            Icons.download_rounded,
            () => deploy(s, a)),
      if (present)
        node(
            'run',
            active ? '停止' : '运行',
            active ? Icons.stop : Icons.play_arrow,
            () => active
                ? usb._elf('elfStop')
                : usb._elf('elfStart', {'app': id})),
      if (present && !active && elf['canRemove'] == true)
        node('remove', '卸载', Icons.delete_outline,
            () => usb._confirmUninstall(id)),
      if (picks.contains(token) &&
          (!present || a == null || current == a['release']))
        node('dismiss', '移出候选', Icons.remove, () => pick(token, false)),
    ];
  }

  String get status {
    if (previewing) return '只在手机预览 · 不写入设备或草稿';
    if (updating)
      return widget.update.current == null
          ? 'Body'
          : 'Body · 当前版本 ${widget.update.current}';
    final d = usb._firmwareDownload;
    if (d != null) {
      final bytes = d['total'];
      final size = bytes is int && bytes > 0
          ? ' · ${((d['received'] as int? ?? 0) / 1024).round()} / ${(bytes / 1024).round()} KiB'
          : '';
      return '${d['transfer'] == 1 ? '差分' : d['transfer'] == 2 ? '转全量' : '全量'}下载 ${d['percent']}%$size';
    }
    if (notice != null) return notice!;
    if (signals)
      return usb._touchTesting
          ? '在设备上触摸或按键 · 结束测试将释放 USB 会话'
          : '转动设备，核对姿态是否跟随 · 开启触摸测试会暂停当前应用';
    if (ownership) return '只有在 EE05 上长按确认后才会更改归属';
    if (focus == 'usb' && usb._elfMessage != null) return usb._elfMessage!;
    if (focus != null && (cloud || focus == 'usb')) {
      if (loading.contains(target)) return '正在验证官方目录…';
      if (failed.contains(target)) return '目录暂不可用，点刷新重试';
      if (cloud) return '点选应用加入候选，回设备星系部署';
      if (elf['locked'] == true) return '设备童锁已开启';
      if (usb._buildMatched && apps.isEmpty) return '当前构建暂无匹配应用 · 可使用图传与维护';
      return '${elf['installed']?.length ?? 0} / ${usb._slots.length} 槽位已用 · ${usb._report['firmware'] ?? ''}';
    }
    if (cloud && kinds.isEmpty) return '此版本未配置云应用 · 点中心返回设备星系';
    if (cloud) return '选择硬件，展开官方应用';
    if (focus == 'brain') return '特异大脑器官 · 开发、编译、部署与调用';
    if (focus == 'phone')
      return usb._connected ? '轻触手机收起设置' : '点「LCD147 试玩」立即体验，无需联网或登录';
    if (focus == 'saved') return '已保存 · ${prefs?.getString('ee05.lastIp')}';
    if (!usb._connected) {
      if (!locked && usb._devices.isEmpty) {
        if (usb._message?.startsWith('未检测到') == true)
          return '点「这台手机」试玩 LCD147 · 插线后点「USB 接入」';
        if (usb._message?.contains('USB Host') == true)
          return '未检测到 USB 主机功能 · 点「这台手机」试玩 LCD147';
      }
      return usb._message ?? '等待连接';
    }
    return '轻触器官展开 · 双指缩放';
  }

  Widget details(double width, double height) {
    if (previewing)
      return SizedBox(
          width: width * .9,
          height: height * .29,
          child: PanelTrial(palette: trialPalette, smile: trialSmile));

    if (signals) {
      final data = usb._report;
      final imu = (data['imu'] as List?)?.cast<int>();
      final battery = data['battery'] as List?;
      final touch = data['touch'] as List?;
      final age = (data['sampleAgeMs'] as Map?)?['imu'];
      return SizedBox(
          width: width * .85,
          height: height * .29,
          child: Column(mainAxisAlignment: MainAxisAlignment.center, children: [
            if (imu != null && imu.length >= 3)
              Flexible(child: BoardAttitude(acceleration: imu))
            else
              const Text('等待姿态回报'),
            if (usb._touchTesting)
              Text(
                  '触点 ${touch == null ? "—" : touch.take(2).join(", ")}   按键 ${data["pressedKeys"] ?? "—"}')
            else
              Text(
                  [
                    if (battery != null) '${battery[0]} mV',
                    if (data['sound'] != null) '声音 ${data["sound"]}',
                    if (age is int) '姿态 ${age}ms 前'
                  ].join(' · '),
                  style: TextStyle(color: light, fontSize: 12))
          ]));
    }
    if (ownership) {
      final code = claimed
          ? (owner!['fingerprint'] as String).substring(0, 8).toUpperCase()
          : '';
      return SizedBox(
          width: width * .9,
          height: height * .29,
          child: Center(
              child: Column(mainAxisSize: MainAxisSize.min, children: [
            Text(
                owner == null
                    ? '等待读取'
                    : claimed
                        ? '已认主 · $code'
                        : '尚未认主',
                style: TextStyle(color: light, fontSize: 19)),
            const SizedBox(height: 12),
            Flexible(
                child: Text(
                    owner == null
                        ? '需要支持认主的 EE05 基座，如 0.5.36 或 0.5.36-rc1'
                        : claimed
                            ? '同主应用直接安装，异主应用仅授权一次。抹除血契保留网络和内容，恢复出厂会清除个人数据。'
                            : '从自己的 Agent 签发的 .spinalapp 认主。不会安装应用。恢复出厂会清除个人数据。',
                    textAlign: TextAlign.center,
                    style: const TextStyle(height: 1.5))),
          ])));
    }
    if (updating) {
      final update = widget.update;
      return SizedBox(
          width: width * .9,
          height: height * .29,
          child: Column(mainAxisAlignment: MainAxisAlignment.center, children: [
            Text(update.message,
                textAlign: TextAlign.center,
                style: TextStyle(color: light, fontSize: 16)),
            if (update.progress != null) ...[
              const SizedBox(height: 12),
              FractionallySizedBox(
                  widthFactor: update.progress,
                  child: Container(height: 3, color: light)),
              Text('${(update.progress! * 100).floor()}% · ${update.amount}'),
            ]
          ]));
    }
    final a = apps[selected], s = slot;
    final now = (elf['releases'] as Map?)?['${s?['id']}'];
    final present = elf['installed']?.contains(s?['id']) == true;
    final latest = a?['release'];
    final label = cloud
        ? '官方 $latest · ${target.toUpperCase()}'
        : "已装 ${now ?? (present ? '版本未知' : '无')}   →   官方 ${latest ?? '暂无匹配'}";
    return SizedBox(
        width: width * .9,
        height: height * .29,
        child: Column(mainAxisAlignment: MainAxisAlignment.center, children: [
          if ((cloud || kind == 'ee05') &&
              (selected == 'today' || selected == 'calendar'))
            Flexible(
                child: Image.asset(
                    selected == 'today'
                        ? 'assets/ee05-daily.png'
                        : 'assets/ee05-monthly.png',
                    fit: BoxFit.contain))
          else if (a != null)
            Flexible(
                child: Text(a['description'],
                    maxLines: 3,
                    textAlign: TextAlign.center,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(
                        fontSize: 13, color: Color(0xffc3d5dd)))),
          const SizedBox(height: 10),
          FittedBox(
              fit: BoxFit.scaleDown,
              child: Text(label,
                  style: TextStyle(
                      color: light,
                      fontSize: 15,
                      fontWeight: FontWeight.w600))),
          if (!cloud && s != null)
            Text(
                usb._buildMatched
                    ? '应用 ${s['id']} · ${slotStatus(s)}'
                    : '槽位 ${usb._slots.indexOf(s) + 1} · ${slotStatus(s)}',
                style: TextStyle(color: gold, fontSize: 13)),
        ]));
  }

  @override
  Widget build(BuildContext context) {
    final root = roots;
    if (asking) {
      final target = remote;
      final device = root[1];
      root.replaceRange(0, root.length, [
        node('phone', '这台手机', Icons.phone_android, back,
            target == null ? 'USB' : '脊髓 MCP'),
        root.firstWhere((e) => e.id == 'brain'),
        if (target != null)
          node('mcp-target', target, Icons.sensors, back, '远程器官')
        else
          device
      ]);
    }
    final index = root.indexWhere((n) => n.id == focus);
    final expanded = index >= 0 && !asking;
    final satellites = expanded ? children : <_Star>[];
    final visible =
        satellites.skip(page * 6).take(satellites.length > 7 ? 6 : 7).toList();
    if (satellites.length > 7)
      visible.add(node(
          'more',
          '下一圈',
          Icons.rotate_right,
          () => setState(
              () => page = (page + 1) % ((satellites.length + 5) ~/ 6))));
    final which = visible.indexWhere((s) => s.id == 'app/$selected');
    final detail = which >= 0;
    final commands = detail ? actions : <_Star>[];
    final ink = abyss ? const Color(0xff071512) : const Color(0xff050b19);
    return PopScope(
        canPop: !locked && focus == null && !cloud,
        onPopInvokedWithResult: (ok, _) {
          if (!ok) back();
        },
        child: CupertinoPageScaffold(
            backgroundColor: ink,
            child: SafeArea(
                child: DefaultTextStyle(
                    style:
                        const TextStyle(color: Color(0xffeffaff), fontSize: 14),
                    child: LayoutBuilder(builder: (context, box) {
                      return CompactOrbit(
                          size: box.biggest,
                          root: root,
                          visible: visible,
                          commands: commands,
                          index: index,
                          which: which,
                          asking: asking,
                          cloud: cloud,
                          locked: locked,
                          abyss: abyss,
                          pulse: pulse,
                          flight: flight,
                          phase: phase,
                          light: light,
                          gold: gold,
                          ink: ink,
                          pan: pan,
                          zoom: zoom,
                          onViewport: (p, z) => setState(() {
                                pan = p;
                                zoom = z;
                              }),
                          back: back,
                          details: details,
                          reserve: prefs != null ? reserve : null,
                          hud: (mapHeight) => [
                                Positioned(
                                    top: 4,
                                    left: 16,
                                    right: 12,
                                    child: Row(children: [
                                      Expanded(
                                          child: Column(
                                              crossAxisAlignment:
                                                  CrossAxisAlignment.start,
                                              children: [
                                            Text(
                                                abyss
                                                    ? 'B O D Y    /    潜 渊'
                                                    : 'B O D Y    /    N E X U S',
                                                style: TextStyle(
                                                    color: light,
                                                    fontSize: 10,
                                                    letterSpacing: 1)),
                                            Text(
                                                asking
                                                    ? '交给 Pi'
                                                    : cloud
                                                        ? '应用星系'
                                                        : abyss
                                                            ? '深海神经网'
                                                            : '设备星系',
                                                style: const TextStyle(
                                                    fontWeight: FontWeight.bold,
                                                    fontSize: 21)),
                                          ])),
                                      CupertinoButton(
                                          padding: EdgeInsets.zero,
                                          onPressed: locked ? null : back,
                                          child: Icon(
                                              asking || expanded || cloud
                                                  ? Icons.arrow_back
                                                  : Icons.my_location,
                                              color: light)),
                                    ])),
                                if (asking) ...[
                                  if (phase.isNotEmpty)
                                    Positioned(
                                        top: mapHeight - 15,
                                        left: 8,
                                        right: 8,
                                        child: Text(
                                            '${remote ?? board} · $phase',
                                            key: ValueKey(phase),
                                            textAlign: TextAlign.center,
                                            maxLines: 1,
                                            overflow: TextOverflow.ellipsis,
                                            style: TextStyle(
                                                color: phase == '未确认'
                                                    ? gold
                                                    : light))),
                                  Positioned(
                                      key: const ValueKey(
                                          "inline-brain-overlay"),
                                      top: mapHeight + 4,
                                      left: 0,
                                      right: 0,
                                      bottom: 0,
                                      child: PiBrain(usb,
                                          key: const ValueKey('inline-pi'),
                                          link: this))
                                ] else
                                  Positioned(
                                      bottom: 8,
                                      left: 18,
                                      right: 18,
                                      child: Semantics(
                                          liveRegion: true,
                                          child: Column(children: [
                                            if (locked)
                                              CupertinoActivityIndicator(
                                                  color: light),
                                            if (usb._firmwareDownload != null)
                                              FractionallySizedBox(
                                                  widthFactor:
                                                      ((usb._firmwareDownload?[
                                                                          'percent']
                                                                      as int? ??
                                                                  0) /
                                                              100)
                                                          .clamp(0.0, 1.0),
                                                  child: Container(
                                                      height: 3, color: light)),
                                            Text(status,
                                                style: TextStyle(
                                                    color: light, fontSize: 13),
                                                maxLines: 3,
                                                overflow: TextOverflow.ellipsis,
                                                textAlign: TextAlign.center)
                                          ]))),
                              ]);
                    })))));
  }
}
