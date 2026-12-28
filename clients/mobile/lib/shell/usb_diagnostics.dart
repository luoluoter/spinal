import 'dart:async';
import 'dart:convert';

import 'package:file_selector/file_selector.dart';
// ignore: deprecated_member_use
import 'package:flutter/cupertino.dart';
import 'package:flutter/foundation.dart';
// ignore: deprecated_member_use
import 'package:flutter/material.dart' show Icons;
import 'package:flutter/services.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../brain/pi_brain.dart';
import '../memory/memory_page.dart';
import '../devices/diagnostic_visuals.dart';
import '../devices/ee05_setup.dart';
import '../devices/usb_channel.dart';
import '../map/compact_orbit.dart';
import '../map/neural_map.dart';
import '../models/ink_agent.dart';
import '../preview/screen_preview_page.dart';
import '../shared/app_update.dart';
import '../shared/body_ui.dart';
import '../workshop/ink_studio.dart';
import '../workshop/lcd_panel.dart';

part 'orbit.dart';

class UsbDiagnosticsPage extends StatefulWidget {
  const UsbDiagnosticsPage(
      {super.key,
      this.starMap = false,
      this.nerve,
      this.openApps = false,
      this.advanced = false});

  final bool starMap;
  final Future<void> Function(bool)? nerve;
  final bool openApps;
  final bool advanced;

  static bool get supported =>
      !kIsWeb && defaultTargetPlatform == TargetPlatform.android;

  @override
  State<UsbDiagnosticsPage> createState() => _UsbDiagnosticsPageState();
}

class _UsbDiagnosticsPageState extends State<UsbDiagnosticsPage>
    implements BrainDevice {
  static const _channel = usbChannel;

  @override
  bool get connected => _connected;
  @override
  bool get busy => _busy;
  @override
  bool get lcdPanel => connected && _feature('panel.rgb565');
  @override
  String get deviceLabel =>
      "${_descriptor['name'] ?? 'USB'} · ${_report['firmware'] ?? '已接入'}";
  @override
  Object? get bootId => (_report['elf'] as Map?)?['boot'];
  @override
  List<Map> get installed {
    final elf = _report['elf'] as Map?;
    return [
      if (_connected && elf != null)
        for (final s in _slots)
          if (elf['installed']?.contains(s['id']) == true)
            {
              'name': s['name'],
              'slot': s['id'],
              'running': elf['active'] == s['id']
            }
    ];
  }

  @override
  Future<String?> setRunning(int slot, bool running) async {
    final ack = await _elf(
        running ? 'elfStart' : 'elfStop', running ? {'app': slot} : null);
    return ack ? null : _elfMessage ?? '未收到器官回执';
  }

  static const _catalogChannel = MethodChannel('body/official_apps');
  Map get _descriptor => _report['descriptor'] as Map? ?? const {};
  List<Map> get _slots =>
      (_descriptor['slots'] as List? ?? const []).cast<Map>();
  bool get _buildMatched => _descriptor['compatibility'] == 'build';
  bool _feature(String feature) =>
      (_descriptor['features'] as List? ?? const []).contains(feature);
  Object? get _compatibility => _buildMatched
      ? ((_report['elf'] as Map?)?['firmwareBuild'])
      : _report['firmware'];
  String _name(int? id) =>
      _slots
          .where((slot) => slot['id'] == id)
          .map((slot) => slot['name'] as String)
          .firstOrNull ??
      'App $id';
  bool _has(String id) =>
      (_descriptor['diagnostics'] as List? ?? const []).contains(id);

  var _devices = <Map<Object?, Object?>>[];
  var _report = <Object?, Object?>{};
  var _busy = false;
  var _section = 'device';
  int? _selectedEe05Slot;
  var _polling = false;
  Timer? _timer;
  String? _message;
  String? _elfMessage;
  Map<Object?, Object?>? _firmwareDownload;
  String? _watcherRequest;
  int? _watcherStage;
  final _watcherSignature = TextEditingController();
  final _signerEndpoint = TextEditingController();
  final _signerToken = TextEditingController();

  bool get _isEe05 => _report['board'] == 'xiaoee05';

  static const _ee05Names = {34: '月历', 35: '壁纸', 36: '电子书', 37: '今日大字日历'};

  bool get _touchTesting => _report['touchTest'] == true;

  bool get _connected => _report['connected'] == true;

  @override
  void initState() {
    super.initState();
    _section =
        widget.advanced ? 'diagnostics' : (widget.openApps ? 'apps' : 'device');
    _scan(connectSingle: widget.openApps || widget.starMap);
  }

  @override
  void dispose() {
    _timer?.cancel();
    _watcherSignature.dispose();
    _signerEndpoint.dispose();
    _signerToken.dispose();
    unawaited(_channel.invokeMethod<void>('stop'));
    super.dispose();
  }

  void clearStatus() {
    if (!_busy && _elfMessage != null) setState(() => _elfMessage = null);
  }

  Future<void> _scan({bool connectSingle = false}) async {
    setState(() {
      _busy = true;
      _devices = [];
      _message = '正在读取 USB 设备…';
    });
    try {
      final result = await _channel.invokeMapMethod<Object?, Object?>('list');
      if (!mounted) return;
      final devices =
          (result?['devices'] as List).cast<Map<Object?, Object?>>();
      setState(() {
        _devices = devices;
        _message = result?['hostSupported'] != true
            ? '此手机没有报告 USB Host 支持'
            : devices.isEmpty
                ? '未检测到 USB 设备。请连接器官后重新检测。'
                : '发现 ${devices.length} 台 USB 设备';
      });
    } on PlatformException catch (error) {
      if (mounted) setState(() => _message = error.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
    final candidates =
        _devices.where((device) => device['probeSupported'] == true);
    if (mounted && connectSingle && candidates.length == 1) {
      await _probe(candidates.single);
    }
  }

  Future<void> _probe(Map<Object?, Object?> device) async {
    setState(() {
      _busy = true;

      _message = '正在等待 USB 授权和器官应答…';
    });
    try {
      final result = await _channel.invokeMapMethod<Object?, Object?>(
        'probe',
        {'id': device['id']},
      );
      if (!mounted) return;
      setState(() {
        _report = result ?? {};
        _selectedEe05Slot = null;
        _elfMessage = null;
        _message = _isEe05 ? 'EE05 已连接' : '${_descriptor['name'] ?? '器官'}已连接';
      });
      _timer?.cancel();
      _timer =
          Timer.periodic(const Duration(milliseconds: 300), (_) => _refresh());
    } on PlatformException catch (error) {
      if (mounted) setState(() => _message = error.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
    if (mounted &&
        _connected &&
        (_section == 'apps' || widget.starMap && _slots.isNotEmpty))
      await _elf('elfVersions');
  }

  Future<void> _refresh() async {
    if (_polling) return;
    _polling = true;
    try {
      final update =
          await _channel.invokeMapMethod<Object?, Object?>('snapshot');
      if (!mounted || update == null) return;
      setState(() => _report = update);
      if (!_connected) {
        _timer?.cancel();
        setState(() => _message = update['error'] as String? ?? '器官已断开');
      }
    } finally {
      _polling = false;
    }
  }

  Future<void> _stop() async {
    await _channel.invokeMethod<void>('stop');
    await _refresh();
  }

  Future<void> _confirmUninstall(int slot) async {
    final name = _ee05Names[slot] ?? 'App $slot';
    final confirmed = await showCupertinoDialog<bool>(
      context: context,
      builder: (context) => CupertinoAlertDialog(
        title: Text('从 EE05 卸载$name？'),
        content: const Text('只移除板上的 ELF 应用。'),
        actions: [
          CupertinoDialogAction(
            isDefaultAction: true,
            onPressed: () => Navigator.of(context).pop(false),
            child: const Text('取消'),
          ),
          CupertinoDialogAction(
            isDestructiveAction: true,
            onPressed: () => Navigator.of(context).pop(true),
            child: const Text('卸载'),
          ),
        ],
      ),
    );
    if (confirmed == true && mounted && _isEe05) {
      await _elf('elfRemove', {'app': slot});
    }
  }

  Future<bool> _elf(String method, [Map<String, Object>? args]) async {
    if (_busy || !_connected) return false;
    setState(() {
      _busy = true;
      _elfMessage = '正在等待器官回执…';
    });
    try {
      final reply =
          await _channel.invokeMapMethod<Object?, Object?>(method, args);
      if (!mounted || reply == null) return false;
      var details = reply;
      if (const {'elfInstall', 'elfRemove', 'elfStart', 'elfStop'}
          .contains(method)) {
        try {
          details =
              await _channel.invokeMapMethod<Object?, Object?>('elfVersions') ??
                  reply;
        } on PlatformException {
          // The operation already completed. Keep its acknowledgement visible.
        }
      }
      if (!mounted) return false;
      setState(() {
        _report = {..._report, 'elf': details};
        _elfMessage = switch (method) {
          'elfInstall' =>
            reply['alreadyInstalled'] == true ? '已安装' : '板端已确认安装，已重读清单',
          'elfRemove' => '板端已确认卸载，已重读清单',
          _ => null,
        };
      });
      return true;
    } on PlatformException catch (error) {
      if (mounted) setState(() => _elfMessage = error.message);
      return false;
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<bool> _configureWatcherSigner({bool canClear = false}) async {
    _signerToken.clear();
    try {
      final endpoint = await _channel.invokeMethod<String>('watcherSignerDefault');
      if (!mounted) return false;
      _signerEndpoint.text = endpoint ?? '';
      final action = await showCupertinoDialog<String>(
        context: context,
        builder: (context) => CupertinoAlertDialog(
          title: const Text('Watcher 签名服务'),
          content: Column(children: [
            const SizedBox(height: 12),
            CupertinoTextField(
              controller: _signerEndpoint,
              placeholder: 'HTTPS 签名服务完整地址',
              keyboardType: TextInputType.url,
              autocorrect: false,
            ),
            const SizedBox(height: 8),
            CupertinoTextField(
              controller: _signerToken,
              placeholder: '签名服务访问令牌',
              obscureText: true,
              autocorrect: false,
            ),
          ]),
          actions: [
            CupertinoDialogAction(
              onPressed: () => Navigator.pop(context),
              child: const Text('取消'),
            ),
            if (canClear)
              CupertinoDialogAction(
                onPressed: () => Navigator.pop(context, 'clear'),
                child: const Text('清除设置'),
              ),
            CupertinoDialogAction(
              onPressed: () => Navigator.pop(context, 'save'),
              child: const Text('保存'),
            ),
          ],
        ),
      );
      if (action == null) return false;
      final saved = await _channel.invokeMethod<bool>(
        action == 'save' ? 'watcherSignerSave' : 'watcherSignerClear',
        {
          'endpoint': _signerEndpoint.text.trim(),
          'token': _signerToken.text.trim()
        },
      );
      if (mounted)
        setState(() => _message = saved == true ? '签名服务已保存' : '已清除签名服务设置');
      return saved == true;
    } on PlatformException catch (error) {
      if (mounted) setState(() => _message = error.message);
      return false;
    } finally {
      if (mounted) _signerToken.clear();
    }
  }

  Future<void> _prepareWatcher(Map<Object?, Object?> device,
      {bool automatic = true}) async {
    try {
      if (automatic &&
          await _channel.invokeMethod<bool>('watcherSignerConfigured') !=
              true) {
        if (!mounted || !await _configureWatcherSigner()) return;
      }
      if (!mounted) return;
      if (automatic) {
        final confirmed = await showCupertinoDialog<bool>(
          context: context,
          builder: (context) => CupertinoAlertDialog(
            title: const Text('升级 Watcher？'),
            content: const Text('手机会下载已批准的固件并写入备用槽。请保持 USB 连接，直到手机确认新版已启动。'),
            actions: [
              CupertinoDialogAction(
                  onPressed: () => Navigator.pop(context, false),
                  child: const Text('取消')),
              CupertinoDialogAction(
                  onPressed: () => Navigator.pop(context, true),
                  isDefaultAction: true,
                  child: const Text('升级')),
            ],
          ),
        );
        if (confirmed != true || !mounted) return;
        await _watcherStep('watcherUpgradePrepare', {
          'automatic': true,
          'id': device['id'],
        });
        return;
      }

      final file = await openFile(acceptedTypeGroups: [
        const XTypeGroup(
            label: 'Watcher 固件',
            extensions: ['bin'],
            mimeTypes: ['application/octet-stream']),
      ]);
      if (file == null || !mounted) return;
      if (await file.length() > 0xc00000) {
        if (mounted) setState(() => _message = '固件超过 Watcher 备用槽大小');
        return;
      }
      if (!mounted) return;
      await _watcherStep('watcherUpgradePrepare', {
        'id': device['id'],
        'image': await file.readAsBytes(),
      });
    } on Exception catch (error) {
      if (mounted) setState(() => _message = '无法读取固件：$error');
    }
  }

  Future<void> _watcherStep(String method, Map<String, Object?> args) async {
    if (!mounted || _busy) return;
    setState(() {
      _busy = true;
      _message = args['automatic'] == true
          ? '正在下载并升级 Watcher，请保持 USB 连接…'
          : '正在检查或写入 Watcher 固件，请保持 USB 连接…';
    });
    try {
      final result =
          await _channel.invokeMapMethod<String, Object?>(method, args);
      if (!mounted) return;
      _watcherSignature.clear();
      setState(() {
        _watcherStage = result?['stage'] as int?;
        _watcherRequest = result?['request'] as String?;
        _message = switch (_watcherStage) {
          2 => '等待写入授权',
          5 => '备用槽已写入，等待重启授权',
          6 => '新版已启动，等待确认授权',
          0 => '升级完成，Watcher 已启动新版固件',
          _ => '未收到设备结果',
        };
      });
    } on PlatformException catch (error) {
      if (!mounted) return;
      setState(() {
        _watcherRequest = null;
        _message = error.message;
      });
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  List<Widget> _watcherAuthorization() => [
        CupertinoButton(
          onPressed: _busy
              ? null
              : () async {
                  await Clipboard.setData(
                      ClipboardData(text: _watcherRequest!));
                  if (mounted) setState(() => _message = '授权码已复制，请交给发布者签名');
                },
          child: Text('复制${switch (_watcherStage) {
            2 => '写入',
            5 => '重启',
            6 => '确认',
            _ => ''
          }}授权码'),
        ),
        CupertinoTextField(
          controller: _watcherSignature,
          placeholder: '粘贴发布者返回的签名',
          autocorrect: false,
          enableSuggestions: false,
          enabled: !_busy,
        ),
        CupertinoButton(
          onPressed: _busy
              ? null
              : () => _watcherStep('watcherUpgradeAdvance', {
                    'signature': _watcherSignature.text.trim(),
                  }),
          child: const Text('应用签名'),
        ),
      ];

  Future<Map> _ee05Firmware(int op, [String? version]) async =>
      await _channel.invokeMapMethod('ee05OfficialFirmware', {
        'op': op,
        if (version != null) 'version': version,
      }) ??
      const {};

  Future<void> _reconnectEe05() async {
    final result = await _channel.invokeMapMethod('list');
    final devices = (result?['devices'] as List? ?? const [])
        .whereType<Map>()
        .where((device) => device['probeSupported'] == true)
        .toList();
    if (devices.length != 1) return;
    final report = await _channel.invokeMapMethod<Object?, Object?>(
        'probe', {'id': devices.single['id']});
    if (!mounted || report == null) return;
    setState(() => _report = report);
    _timer?.cancel();
    _timer =
        Timer.periodic(const Duration(milliseconds: 300), (_) => _refresh());
  }

  Future<void> _officialEe05Firmware() async {
    if (_busy || !_connected || !_isEe05) return;
    setState(() {
      _busy = true;
      _elfMessage = '正在检查官方固件…';
    });
    try {
      var status = await _ee05Firmware(1);
      if (status['accepted'] != true) {
        throw const FormatException('设备暂时无法检查更新，请稍后重试');
      }
      final checkDeadline = DateTime.now().add(const Duration(seconds: 35));
      while (mounted &&
          status['stage'] == 'checking' &&
          DateTime.now().isBefore(checkDeadline)) {
        await Future<void>.delayed(const Duration(milliseconds: 900));
        if (mounted) status = await _ee05Firmware(0);
      }
      if (!mounted) return;
      if (status['stage'] == 'current') {
        setState(() => _elfMessage = '当前已是最新版本');
        return;
      }
      if (status['stage'] == 'offline') {
        throw const FormatException('EE05 未连上 Wi‑Fi，请联网后重试');
      }
      final target = status['version'] as String?;
      final hardware = status['hardware'];
      if (status['stage'] != 'available' || target == null || target.isEmpty) {
        throw const FormatException('未能检查官方固件，请稍后重试');
      }
      setState(() => _elfMessage = '发现官方固件 $target');
      final confirmed = await showCupertinoDialog<bool>(
        context: context,
        builder: (context) => CupertinoAlertDialog(
          title: Text('更新 EE05 到 $target？'),
          content: const Text('EE05 将通过现有 Wi‑Fi 下载、验签并重启。请保持设备供电。'),
          actions: [
            CupertinoDialogAction(
                onPressed: () => Navigator.pop(context, false),
                child: const Text('取消')),
            CupertinoDialogAction(
                onPressed: () => Navigator.pop(context, true),
                child: const Text('更新')),
          ],
        ),
      );
      if (confirmed != true || !mounted || !_connected) return;
      status = await _ee05Firmware(2, target);
      if (status['accepted'] != true || status['hardware'] != hardware) {
        throw const FormatException('更新未启动，请重新检查版本');
      }
      final deadline = DateTime.now().add(const Duration(minutes: 7));
      while (mounted && DateTime.now().isBefore(deadline)) {
        if (status['hardware'] != hardware) {
          throw const FormatException('连接的器官已更换，请核对原设备');
        }
        final stage = status['stage'];
        final running = status['running'];
        setState(() {
          _firmwareDownload = stage == 'downloading' ? status : null;
          _elfMessage = switch (stage) {
            'downloading' => null,
            'verifying' => '正在验证固件完整性和签名…',
            'restarting' => '固件已写入，等待 EE05 重启…',
            'trial' => '新版已启动，正在等待设备确认…',
            'confirmed' when running == target => '新版 $target 已启动并确认',
            'rolled_back' => '升级未完成，EE05 已回到 $running',
            'offline' => 'EE05 已离线，检查 Wi‑Fi 后可重试',
            'busy' || 'failed' => '升级未完成，请重新检查版本',
            _ => '等待 EE05 重启并确认新版…',
          };
        });
        if ((stage == 'confirmed' && running == target) ||
            const {'rolled_back', 'offline', 'busy', 'failed'}
                .contains(stage)) {
          return;
        }
        await Future<void>.delayed(const Duration(seconds: 2));
        if (!mounted) return;
        try {
          if (!_connected) await _reconnectEe05();
          if (!mounted) return;
          status = await _ee05Firmware(0);
        } on PlatformException {
          if (mounted) {
            setState(() {
              _firmwareDownload = null;
              _elfMessage = '等待重新连接 EE05…';
            });
          }
        }
      }
      if (mounted) setState(() => _elfMessage = '尚未收到新版确认，请重新连接核对固件版本');
    } on PlatformException catch (error) {
      if (mounted) setState(() => _elfMessage = error.message);
    } on FormatException catch (error) {
      if (mounted) setState(() => _elfMessage = error.message);
    } finally {
      if (mounted)
        setState(() {
          _busy = false;
          _firmwareDownload = null;
        });
    }
  }

  Future<void> _upgradeEe05() async {
    if (_busy || !_connected || !_isEe05) return;
    XFile? image;
    try {
      image = await openFile(acceptedTypeGroups: [
        const XTypeGroup(
          label: 'EE05 固件',
          extensions: ['bin'],
          mimeTypes: ['application/octet-stream'],
        ),
      ]);
      if (!mounted || image == null) return;
      final length = await image.length();
      if (!mounted || !_connected || !_isEe05) return;
      if (!image.name.toLowerCase().endsWith('.bin') || length > 0x320000) {
        setState(() => _elfMessage = '请选择 EE05 的 .bin 应用固件');
        return;
      }
    } on PlatformException catch (error) {
      if (mounted) setState(() => _elfMessage = error.message);
      return;
    }
    final imageName = image.name;
    final confirmed = await showCupertinoDialog<bool>(
      context: context,
      builder: (context) => CupertinoAlertDialog(
        title: const Text('更新 EE05 固件？'),
        content: Text('$imageName 将写入备用槽。保持 Type-C 连接，等手机确认新版已启动。'),
        actions: [
          CupertinoDialogAction(
            onPressed: () => Navigator.of(context).pop(false),
            child: const Text('取消'),
          ),
          CupertinoDialogAction(
            isDefaultAction: true,
            onPressed: () => Navigator.of(context).pop(true),
            child: const Text('更新'),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted || !_connected || !_isEe05) return;
    setState(() {
      _busy = true;
      _elfMessage = '正在校验和更新 EE05，请保持 USB 连接…';
    });
    try {
      final result = await _channel.invokeMapMethod<String, Object?>(
        'ee05FirmwareUpgrade',
        {'image': await image.readAsBytes()},
      );
      if (!mounted) return;
      final version = result?['firmware'];
      setState(() => _elfMessage = switch (result?['status']) {
            'applied' => '新版 $version 已启动，ELF 清单已更新',
            'rolled_back' => '升级未完成，EE05 已回到 $version',
            _ => '没有收到升级结果',
          });
    } on PlatformException catch (error) {
      if (mounted) setState(() => _elfMessage = error.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _import() async {
    try {
      final file = await openFile(acceptedTypeGroups: [
        const XTypeGroup(
            label: 'Body ELF 签名分享包',
            extensions: ['spinalapp'],
            mimeTypes: ['application/json', 'application/octet-stream']),
      ]);
      if (file == null || !mounted) return;
      final maxBytes = _descriptor['maxBytes'] as int;
      if (await file.length() > ((maxBytes + 2) ~/ 3) * 4 + 4096) {
        throw const FormatException('分享包超出器官容量');
      }
      await _installBundle(await file.readAsString());
    } on FormatException catch (error) {
      if (mounted) setState(() => _elfMessage = error.message);
    } catch (_) {
      if (mounted) setState(() => _elfMessage = '无法读取签名安装包');
    }
  }

  Future<void> _officialApps({int? onlySlot, Map? chosen}) async {
    if (_busy || !_connected) return;
    final before = _report['elf'] as Map?;
    await _elf('elfVersions');
    if (!mounted || !_connected || _elfMessage != null) return;
    final refreshed = _report['elf'] as Map?;
    if (chosen != null &&
        (before?['boot'] != refreshed?['boot'] ||
            before?['generation'] != refreshed?['generation'])) {
      setState(() => _elfMessage = '设备或槽位已变化，请重新选择');
      return;
    }
    if (chosen != null && onlySlot != null) {
      final info = _report['elf'] as Map?;
      final current = (info?['releases'] as Map?)?['$onlySlot'];
      if (current is int &&
          current >= chosen['release'] &&
          info?['installed']?.contains(onlySlot) == true) {
        setState(() => _elfMessage = '已安装');
        return;
      }
    }
    final boot = (_report['elf'] as Map?)?['boot'] as int?;
    if (boot == null) return;
    final kind = _descriptor['kind'];
    if (kind is! String) return;
    final firmware = _report['firmware'];
    final elf = _report['elf'] as Map?;
    final compatibility = _compatibility;
    final generation = elf?['generation'] as int?;
    final releases = elf?['releases'] as Map?;
    String installedLabel(Map app) {
      final slot = _slots.where((slot) => slot['key'] == app['app']).first;
      final installed = releases?['${slot['id']}'];
      if (installed is! int) {
        return (elf?['installed'] as List?)?.contains(slot['id']) == true
            ? '已安装'
            : '未安装';
      }
      final official = app['release'];
      if (official == installed) return '已安装 · $installed';
      if (official is int && official > installed) return '有更新 · 已装 $installed';
      return '已安装 · $installed';
    }

    setState(() {
      _busy = true;
      _elfMessage = '正在获取官方应用…';
    });
    Uint8List? bytes;
    try {
      final entries =
          await _catalogChannel.invokeListMethod<Map>('list', {'kind': kind});
      if (!mounted || !_connected) return;
      final apps = (entries ?? [])
          .where((entry) =>
              entry['kind'] == kind &&
              entry['firmware'] == compatibility &&
              _slots.any((slot) =>
                  slot['installable'] == true &&
                  (onlySlot == null || slot['id'] == onlySlot) &&
                  slot['key'] == entry['app']))
          .toList();
      if (apps.isEmpty) {
        setState(() => _elfMessage = '当前固件没有可安装的官方应用');
        return;
      }
      final item = chosen != null
          ? apps
              .where((a) =>
                  a['id'] == chosen['id'] &&
                  a['package_sha256'] == chosen['package_sha256'] &&
                  a['release'] == chosen['release'])
              .firstOrNull
          : await Navigator.of(context).push<Map>(
              CupertinoPageRoute(
                builder: (catalogContext) => BodyPage(
                  title: '官方应用',
                  children: [
                    BodyHeading('${_descriptor['name']} 应用',
                        description: '兼容当前固件 $firmware'),
                    const SizedBox(height: 16),
                    for (final app in apps)
                      BodyRow(
                        icon: Icons.apps_outlined,
                        title: app['name'] as String,
                        description: installedLabel(app),
                        onPressed: () async {
                          final selected =
                              await Navigator.of(catalogContext).push<bool>(
                            CupertinoPageRoute(
                                builder: (detailsContext) => BodyPage(
                                      title: '应用详情',
                                      children: [
                                        BodyHeading(app['name'] as String,
                                            description:
                                                app['description'] as String),
                                        const SizedBox(height: 20),
                                        if (app['app'] == 'calendar' ||
                                            app['app'] == 'today')
                                          ClipRRect(
                                            borderRadius:
                                                BorderRadius.circular(12),
                                            child: Image.asset(app['app'] ==
                                                    'today'
                                                ? 'assets/ee05-daily.png'
                                                : 'assets/ee05-monthly.png'),
                                          ),
                                        const SizedBox(height: 14),
                                        Text('官方发布序号 ${app['release']}'),
                                        Text(installedLabel(app)),
                                        const SizedBox(height: 20),
                                        BodyAction(
                                            installedLabel(app)
                                                    .startsWith('有更新')
                                                ? '更新应用'
                                                : '获取安装包',
                                            onPressed: () => Navigator.pop(
                                                detailsContext, true)),
                                      ],
                                    )),
                          );
                          if (selected == true && catalogContext.mounted) {
                            Navigator.pop(catalogContext, app);
                          }
                        },
                      ),
                  ],
                ),
              ),
            );
      if (!mounted || item == null || !_connected) {
        if (mounted)
          setState(() => _elfMessage = chosen == null ? null : '官方版本已变动，请刷新目录');
        return;
      }
      setState(() => _elfMessage = '正在下载并校验应用…');
      bytes = await _catalogChannel.invokeMethod<Uint8List>('download', {
        'kind': kind,
        'id': item['id'],
        'release': item['release'],
        'sha256': item['package_sha256'],
      });
      if (mounted) setState(() => _elfMessage = null);
    } on PlatformException catch (error) {
      if (mounted) setState(() => _elfMessage = error.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
    if (bytes == null || !mounted) return;
    try {
      await _installBundle(utf8.decode(bytes),
          boot: boot, generation: generation, chosen: chosen);
    } on FormatException catch (error) {
      if (mounted) setState(() => _elfMessage = error.message);
    }
  }

  Future<void> _installBundle(String text,
      {int? boot, int? generation, Map? chosen}) async {
    final maxBytes = _descriptor['maxBytes'] as int?;
    if (!_connected || maxBytes == null) {
      throw const FormatException('器官已断开，请重新连接');
    }
    if (text.length > ((maxBytes + 2) ~/ 3) * 4 + 4096) {
      throw const FormatException('分享包超出器官容量');
    }
    final bundle = jsonDecode(text);
    if (bundle is! Map ||
        bundle['format'] != 'spinal-app-v1' ||
        bundle['metadata'] is! Map ||
        bundle['metadata']['kind'] != _descriptor['kind']) {
      throw const FormatException('请选择适用于当前器官的签名 .spinalapp 分享包');
    }
    final metadata = bundle['metadata'] as Map;
    final state = _report['elf'] as Map?;
    boot ??= state?['boot'] as int?;
    generation ??= state?['generation'] as int?;
    if (boot == null ||
        generation == null ||
        generation != state?['generation'] ||
        boot != state?['boot']) {
      throw const FormatException('设备或槽位已变化，请重新读取');
    }
    if (_compatibility == null || metadata['firmware'] != _compatibility) {
      throw const FormatException('应用目标固件与设备不匹配');
    }
    final slot = _slots
        .where((slot) =>
            slot['key'] == metadata['app'] && slot['installable'] == true)
        .map((slot) => slot['id'] as int)
        .firstOrNull;
    if (slot == null) throw const FormatException('此分享包的槽位暂不支持');
    final elf = base64Decode(bundle['elf'] as String);
    final manifest = base64Decode(bundle['manifest'] as String);
    if (elf.length < 52 ||
        elf.length > maxBytes ||
        manifest.length <= 40 ||
        manifest.length > 120 ||
        ByteData.sublistView(manifest).getUint32(0, Endian.little) !=
            elf.length ||
        ByteData.sublistView(manifest).getUint32(4, Endian.little) !=
            metadata['release']) {
      throw const FormatException('ELF 与签名清单不匹配');
    }
    if (!mounted || !_connected) return;
    if (chosen != null &&
        (chosen['app'] != metadata['app'] ||
            chosen['release'] != metadata['release']))
      throw const FormatException('应用包与选中版本不符');
    final confirmed = chosen != null ||
        (await showCupertinoDialog<bool>(
              context: context,
              builder: (context) => CupertinoAlertDialog(
                title: Text(
                    '安装 ${metadata['name'] is String ? metadata['name'] : _name(slot)}？'),
                content: const Text('板端会验证签名和发布序号，同槽旧版本可能被替换。'),
                actions: [
                  CupertinoDialogAction(
                      onPressed: () => Navigator.pop(context, false),
                      child: const Text('取消')),
                  CupertinoDialogAction(
                      onPressed: () => Navigator.pop(context, true),
                      child: const Text('安装')),
                ],
              ),
            ) ==
            true);
    if (confirmed && mounted) {
      await _elf('elfInstall', {
        'app': slot,
        'elf': elf,
        'manifest': manifest,
        'boot': boot,
        'generation': generation,
        'kind': metadata['kind'] as String
      });
    }
  }

  String _age(String key) {
    final age = (_report['sampleAgeMs'] as Map?)?[key] as int?;
    return age == null
        ? '等待板端上报'
        : age < 1000
            ? '刚收到'
            : '${age ~/ 1000} 秒前';
  }

  Widget _sensor(String name, String key, String value, [Widget? child]) =>
      Container(
        margin: const EdgeInsets.only(bottom: 12),
        padding: const EdgeInsets.all(14),
        decoration: BoxDecoration(
          color: const Color(0xff142629),
          borderRadius: BorderRadius.circular(12),
        ),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text('$name · ${_age(key)}',
              style: const TextStyle(fontSize: 13, color: Color(0xffadf4cc))),
          const SizedBox(height: 6),
          Text(value),
          if (child != null) child,
        ]),
      );

  Future<void> _toggleTouchTest() async {
    if (!_touchTesting) {
      final allowed = await showCupertinoDialog<bool>(
        context: context,
        builder: (context) => CupertinoAlertDialog(
          title: const Text('开始触摸与按键测试？'),
          content: const Text('手机会暂时停止当前 ELF，接管 LCD147 的画布。结束测试时恢复原 ELF。'),
          actions: [
            CupertinoDialogAction(
                onPressed: () => Navigator.pop(context, false),
                child: const Text('取消')),
            CupertinoDialogAction(
                onPressed: () => Navigator.pop(context, true),
                child: const Text('开始测试')),
          ],
        ),
      );
      if (allowed != true || !mounted) return;
    }
    setState(() => _busy = true);
    try {
      await _channel.invokeMethod<void>(
          _touchTesting ? 'touchTestEnd' : 'touchTestStart');
      await _refresh();
    } on PlatformException catch (error) {
      if (mounted) setState(() => _message = error.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  List<Widget> _diagnostics() {
    final imu = (_report['imu'] as List?)?.cast<int>();
    final history = (_report['imuHistory'] as List?) ?? const [];
    final battery = _report['battery'] as List?;
    final touch = _report['touch'] as List?;
    final sound = _report['sound'] as int?;
    final soundAge = (_report['sampleAgeMs'] as Map?)?['sound'] as int?;
    final buttons = (_report['buttons'] as List?) ?? const [];
    final keys = (_report['pressedKeys'] as List?) ?? const [];
    final touchActive = touch != null && touch[2] != 2;
    const mint = Color(0xffadf4cc);
    const amber = Color(0xffefbb70);
    return [
      if (_has('display.refresh')) const Text('墨水屏刷新请在设备上核对，ELF 回执只确认运行状态。'),
      if (_has('canvas.input-test'))
        CupertinoButton(
          onPressed: _busy ? null : _toggleTouchTest,
          child: Text(_touchTesting ? '结束输入测试' : '开始触摸与按键测试'),
        ),
      if (_touchTesting)
        _sensor(
            '触摸',
            'touch',
            touch == null
                ? '请触摸 LCD147 屏幕'
                : '${touchActive ? '触摸中' : '已松开'} · ${touch[0]}, ${touch[1]}',
            SizedBox(
                height: 92,
                width: 172,
                child: CustomPaint(
                    painter:
                        _SensorPainter(const [], touchActive ? touch : null)))),
      if (_touchTesting)
        _sensor(
            '实体按键',
            'button',
            '键 1 ${keys.contains(1) ? '按下' : '松开'} · 键 2 ${keys.contains(2) ? '按下' : '松开'}',
            Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              if (buttons.isEmpty) const Text('等待板端按键事件'),
              for (final event in buttons.reversed.take(5))
                Text(
                    '+${((event[2] as int) / 1000).toStringAsFixed(2)}s  键 ${event[0]} ${event[1] == 1 ? '按下' : '松开'}'),
            ])),
      if (_has('imu'))
        _sensor(
          'IMU 三维姿态',
          'imu',
          imu == null
              ? '暂无样本'
              : '加速度 ${imu.take(3).join(' / ')} mg\n角速度 ${imu.skip(3).join(' / ')}',
          _imuVisual(imu, history),
        ),
      if (_has('battery'))
        _sensor(
          '电池',
          'battery',
          battery == null || battery[0] == 0
              ? '暂无有效电压'
              : '${((battery[0] as int) / 1000).toStringAsFixed(3)} V · ${battery[1]}%',
          battery == null || battery[0] == 0
              ? null
              : DiagnosticMeter(
                  fraction: (battery[1] as int) / 100,
                  color: (battery[1] as int) <= 20 ? amber : mint),
        ),
      if (_has('sound'))
        _sensor(
          '麦克风声强',
          'sound',
          sound == null ? '等待达到板端上报阈值' : '最近一次 RMS $sound',
          DiagnosticMeter(
            fraction: sound == null || soundAge == null || soundAge >= 2500
                ? 0
                : (sound / 12000) * (1 - soundAge / 2500),
            color: mint,
          ),
        ),
    ];
  }

  Widget? _imuVisual(List<int>? imu, List history) {
    if (imu == null) return null;
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      BoardAttitude(acceleration: imu),
      const Text('重力倾角 · 按板端样本更新', style: TextStyle(fontSize: 12)),
      if (history.length >= 2)
        SizedBox(
            height: 40,
            width: double.infinity,
            child: CustomPaint(painter: _SensorPainter(history, null))),
    ]);
  }

  List<Widget> _ee05AppControls() {
    final elf = _report['elf'] as Map?;
    final installed =
        (elf?['installed'] as List?)?.cast<int>() ?? const <int>[];
    final active = elf?['active'] as int?;
    final ids = _slots.map((slot) => slot['id'] as int).toList();
    final selected = ids.contains(_selectedEe05Slot)
        ? _selectedEe05Slot
        : ids.contains(active)
            ? active
            : ids.firstOrNull;
    final ready = elf?['boot'] is int && selected != null;
    final present = installed.contains(selected);
    final running = selected != null && active == selected;
    final release = (elf?['releases'] as Map?)?['$selected'];
    final preview = switch (selected) {
      34 => 'assets/ee05-monthly.png',
      37 => 'assets/ee05-daily.png',
      _ => null,
    };
    return [
      const SizedBox(height: 8),
      BodyHeading('器官应用',
          description:
              ready ? '${installed.length} / ${ids.length} 槽位已用' : '正在读取板端应用'),
      const SizedBox(height: 22),
      if (ready) ...[
        Container(
          padding: const EdgeInsets.all(16),
          decoration: BoxDecoration(
            color: bodySurface,
            borderRadius: BorderRadius.circular(20),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              if (preview != null) ...[
                ClipRRect(
                  borderRadius: BorderRadius.circular(10),
                  child: Image.asset(preview,
                      width: double.infinity,
                      fit: BoxFit.contain,
                      semanticLabel: '${_name(selected)}显示预览'),
                ),
                const SizedBox(height: 12),
                const Text('显示预览',
                    style: TextStyle(color: bodyMuted, fontSize: 12)),
                const SizedBox(height: 6),
              ],
              Text(_name(selected),
                  style: const TextStyle(
                      color: bodyInk,
                      fontSize: 24,
                      fontWeight: FontWeight.w700)),
              const SizedBox(height: 4),
              Text(
                  [
                    '槽位 ${ids.indexOf(selected) + 1}',
                    if (running) '运行中' else if (present) '已安装' else '未安装',
                    if (release is int) '版本 $release',
                  ].join(' · '),
                  style: const TextStyle(color: bodyMuted, fontSize: 13)),
              const SizedBox(height: 15),
              BodyAction(present ? '查看官方版本' : '从官方目录安装',
                  onPressed:
                      _busy ? null : () => _officialApps(onlySlot: selected)),
              if (present)
                Wrap(children: [
                  CupertinoButton(
                    onPressed: _busy
                        ? null
                        : () => running
                            ? _elf('elfStop')
                            : _elf('elfStart', {'app': selected}),
                    child: Text(running ? '停止运行' : '运行'),
                  ),
                  if (!running && elf?['canRemove'] == true)
                    CupertinoButton(
                      onPressed:
                          _busy ? null : () => _confirmUninstall(selected),
                      child: const Text('卸载'),
                    ),
                ]),
            ],
          ),
        ),
        const BodySection('应用槽位'),
        LayoutBuilder(builder: (context, constraints) {
          final width = MediaQuery.textScalerOf(context).scale(16) > 22
              ? constraints.maxWidth
              : (constraints.maxWidth - 10) / 2;
          return Wrap(spacing: 10, runSpacing: 10, children: [
            for (final slot in ids)
              SizedBox(
                width: width,
                child: Semantics(
                  selected: selected == slot,
                  child: CupertinoButton(
                    padding: EdgeInsets.zero,
                    onPressed: _busy
                        ? null
                        : () => setState(() => _selectedEe05Slot = slot),
                    child: AnimatedContainer(
                      duration: const Duration(milliseconds: 150),
                      width: double.infinity,
                      constraints: const BoxConstraints(minHeight: 94),
                      padding: const EdgeInsets.all(12),
                      decoration: BoxDecoration(
                        color: selected == slot
                            ? const Color(0xffedf4eb)
                            : bodyBackground,
                        border: Border.all(
                            color: selected == slot ? bodyAccent : bodyLine),
                        borderRadius: BorderRadius.circular(12),
                      ),
                      child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text('槽位 ${ids.indexOf(slot) + 1}',
                                style: const TextStyle(
                                    color: bodyMuted, fontSize: 12)),
                            const SizedBox(height: 3),
                            Text(_name(slot),
                                style: const TextStyle(
                                    color: bodyInk,
                                    fontSize: 15,
                                    fontWeight: FontWeight.w600)),
                            const SizedBox(height: 5),
                            Text(
                                active == slot
                                    ? '运行中'
                                    : installed.contains(slot)
                                        ? '已安装'
                                        : '空闲',
                                style: TextStyle(
                                    color:
                                        active == slot ? bodyAccent : bodyMuted,
                                    fontSize: 12)),
                          ]),
                    ),
                  ),
                ),
              ),
          ]);
        }),
      ],
      if (elf?['locked'] == true) const BodyStatus('板端童锁开启'),
      if (_elfMessage != null) BodyStatus(_elfMessage!, busy: _busy),
      CupertinoButton(
          onPressed: _busy ? null : () => _elf('elfVersions'),
          child: const Text('刷新应用清单')),
    ];
  }

  List<Widget> _elfControls() {
    final elf = _report['elf'] as Map?;
    final active = elf?['active'] as int?;
    final slots = (elf?['installed'] as List?)?.cast<int>() ?? [];
    final unlisted = (elf?['count'] as int? ?? slots.length) - slots.length;
    return [
      Text(active == null
          ? '尚未读取清单'
          : '正在运行  ${active == 0 ? '共享模式' : _isEe05 ? _ee05Names[active] ?? 'App $active' : _name(active)}'),
      if (_isEe05 && elf?['count'] != null)
        Text('应用槽位 ${elf!['count']} / ${elf['slotCount'] ?? _slots.length}')
      else if (elf?['count'] != null)
        Text('板端回报 ${elf!['count']} 个安装项'),
      if (unlisted > 0) Text('另有 $unlisted 项，当前板端清单未返回槽位'),
      if (elf?['locked'] == true) const Text('板端童锁开启'),
      if (_elfMessage != null) Text(_elfMessage!),
      for (final slot in (_isEe05 && elf?['count'] != null
          ? (List<int>.generate(elf?['slotCount'] as int? ?? 3, (i) => 34 + i))
          : slots))
        Row(mainAxisAlignment: MainAxisAlignment.spaceBetween, children: [
          Expanded(
              child: Text(
                  _isEe05 ? _ee05Names[slot] ?? 'App $slot' : _name(slot))),
          if (!slots.contains(slot)) const Text('未安装'),
          if (slots.contains(slot))
            CupertinoButton(
              onPressed: _busy || active == slot
                  ? null
                  : () => _elf('elfStart', {'app': slot}),
              child: Text(active == slot ? '运行中' : '启动'),
            ),
          if (_isEe05 && slots.contains(slot) && elf?['canRemove'] == true)
            CupertinoButton(
              onPressed: _busy || active == slot
                  ? null
                  : () => _confirmUninstall(slot),
              child: const Text('卸载'),
            ),
        ]),
      Wrap(children: [
        CupertinoButton(
            onPressed: _busy ? null : () => _elf('elfVersions'),
            child: const Text('刷新 ELF 清单')),
        if (active != null && active != 0)
          CupertinoButton(
              onPressed: _busy ? null : () => _elf('elfStop'),
              child: const Text('停止当前 ELF')),
        CupertinoButton(
            onPressed: _busy ? null : _officialApps, child: const Text('官方应用')),
        if (!_isEe05)
          CupertinoButton(
              onPressed: _busy ? null : _import, child: const Text('打开签名安装包')),
      ]),
    ];
  }

  void _showSection(String section) {
    setState(() {
      _section = section;
      _elfMessage = null;
    });
    if (section == 'apps') _elf('elfVersions');
  }

  Widget _firmwareMeter(Map<Object?, Object?> download) {
    final percent = (download['percent'] as int? ?? 0).clamp(0, 100);
    final title = switch (download['transfer']) {
      1 => '正在下载差分固件',
      2 => '差分未完成，改为下载完整固件',
      _ => '正在下载完整固件',
    };
    final received = download['received'];
    final total = download['total'];
    String kib(int bytes) => '${(bytes / 1024).toStringAsFixed(1)} KiB';
    final amount = received is int && total is int && total > 0
        ? '${kib(received.clamp(0, total))} / ${kib(total)}'
        : '当前固件仅回报百分比';
    return Semantics(
      label: title,
      value: '$percent%，$amount',
      excludeSemantics: true,
      child: Container(
        padding: const EdgeInsets.all(16),
        decoration: BoxDecoration(
          color: bodySurface,
          borderRadius: BorderRadius.circular(14),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(title,
                style: const TextStyle(
                    color: bodyInk, fontWeight: FontWeight.w600)),
            const SizedBox(height: 10),
            Text('$percent%',
                style: const TextStyle(
                    color: bodyAccent,
                    fontSize: 30,
                    fontWeight: FontWeight.w700)),
            const SizedBox(height: 8),
            ClipRRect(
              borderRadius: BorderRadius.circular(4),
              child: SizedBox(
                height: 8,
                child: ColoredBox(
                  color: bodyLine,
                  child: Align(
                    alignment: Alignment.centerLeft,
                    child: FractionallySizedBox(
                      widthFactor: percent / 100,
                      heightFactor: 1,
                      child: const ColoredBox(color: bodyAccent),
                    ),
                  ),
                ),
              ),
            ),
            const SizedBox(height: 10),
            Text(amount,
                style: const TextStyle(color: bodyMuted, fontSize: 14)),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) => widget.starMap
      ? AppUpdatePage(mapBuilder: (update) => _Orbit(this, update))
      : CupertinoPageScaffold(
          navigationBar: CupertinoNavigationBar(
            automaticallyImplyLeading: false,
            leading: CupertinoButton(
              padding: EdgeInsets.zero,
              onPressed: () => Navigator.of(context).pop(),
              child: const Text('‹ 返回'),
            ),
            middle: Text(widget.advanced ? 'USB 维护' : '器官详情'),
          ),
          child: SafeArea(
            child: ListView(
              padding: const EdgeInsets.all(20),
              children: [
                if (!_connected && _message != null)
                  BodyStatus(_message!, busy: _busy),
                if (_connected) ...[
                  const SizedBox(height: 12),
                  BodyHeading(_descriptor['name'] as String? ?? '器官',
                      description:
                          'USB 已连接 · 固件 ${_report['firmware'] ?? '未知'}'),
                  const SizedBox(height: 16),
                  if (_section != 'device')
                    CupertinoButton(
                      onPressed: _busy || _touchTesting
                          ? null
                          : () => _showSection('device'),
                      child: const Text('返回设备详情'),
                    ),
                  if (_section == 'device') ...[
                    if (_isEe05)
                      ClipRRect(
                        borderRadius: BorderRadius.circular(14),
                        child: Image.asset('assets/ee05-daily.png'),
                      ),
                    const SizedBox(height: 8),
                    BodyRow(
                        icon: Icons.apps_outlined,
                        title: '应用与槽位',
                        description: '安装、启动和管理官方应用',
                        onPressed: _busy ? null : () => _showSection('apps')),
                    if (_isEe05)
                      BodyRow(
                          icon: Icons.system_update_outlined,
                          title: '固件更新',
                          description: '检查 EE05 官方固件',
                          onPressed:
                              _busy ? null : () => _showSection('firmware')),
                    BodyRow(
                        icon: Icons.usb_rounded,
                        title: '连接诊断',
                        description: '核对 USB 接口、固件和设备状态',
                        onPressed:
                            _busy ? null : () => _showSection('diagnostics')),
                  ],
                  if (_section == 'apps')
                    ...(_isEe05 ? _ee05AppControls() : _elfControls()),
                  if (_section == 'firmware') ...[
                    const BodySection('EE05 固件更新'),
                    if (_elfMessage != null)
                      BodyStatus(_elfMessage!, busy: _busy),
                    if (_firmwareDownload case final download?)
                      _firmwareMeter(download),
                    const SizedBox(height: 12),
                    BodyAction('检查官方固件',
                        onPressed: _busy ? null : _officialEe05Firmware),
                  ],
                  if (_section == 'diagnostics') ...[
                    Text(
                        '板型 ${_report['board']} · 协议 ${_report['protocol'] ?? '未知'}'),
                    if (!_isEe05) ..._diagnostics(),
                    if (_isEe05)
                      BodyRow(
                          icon: Icons.usb_rounded,
                          title: '从文件刷录固件',
                          description: '用于独立 USB 通信模式下的维护',
                          onPressed: _busy ? null : _upgradeEe05),
                    if (_elfMessage != null) BodyStatus(_elfMessage!),
                  ],
                  CupertinoButton(
                      onPressed: _busy ? null : _stop,
                      child: const Text('断开 USB 会话')),
                ] else ...[
                  if (_busy && _elfMessage != null) Text(_elfMessage!),
                  CupertinoButton(
                      onPressed:
                          _busy || _watcherRequest != null ? null : _scan,
                      child: const Text('重新检测 USB')),
                  if (_watcherRequest != null) ..._watcherAuthorization(),
                  if (_watcherRequest == null)
                    for (final device in _devices) ...[
                      Text(
                          '${device['name']} · ${device['vid']}:${device['pid']}'),
                      if (device['watcherUpgradeSupported'] == true) ...[
                        CupertinoButton(
                            onPressed:
                                _busy ? null : () => _prepareWatcher(device),
                            child: const Text('更新 Watcher 固件')),
                        CupertinoButton(
                            onPressed: _busy
                                ? null
                                : () => _configureWatcherSigner(canClear: true),
                            child: const Text('签名服务设置')),
                        CupertinoButton(
                            onPressed: _busy
                                ? null
                                : () =>
                                    _prepareWatcher(device, automatic: false),
                            child: const Text('手动授权升级')),
                      ] else if (device['probeSupported'] == true)
                        CupertinoButton(
                            onPressed: _busy ? null : () => _probe(device),
                            child: const Text('连接器官'))
                      else
                        const Text('此 USB 接口暂无 Body 协议探测'),
                    ],
                ],
              ],
            ),
          ),
        );
}

class _SensorPainter extends CustomPainter {
  const _SensorPainter(this.history, this.touch);
  final List history;
  final List? touch;

  @override
  void paint(Canvas canvas, Size size) {
    final pen = Paint()
      ..strokeWidth = 1.5
      ..style = PaintingStyle.stroke;
    if (history.isEmpty) {
      pen.color = const Color(0xff426459);
      canvas.drawRect(Offset.zero & size, pen);
      if (touch != null) {
        pen.color = const Color(0xffadf4cc);
        canvas.drawCircle(
            Offset((touch![0] as int) / 320 * size.width,
                (touch![1] as int) / 172 * size.height),
            4,
            pen);
      }
      return;
    }
    const colors = [Color(0xffadf4cc), Color(0xff91b6e8), Color(0xffe4b87a)];
    for (var axis = 0; axis < 3; axis++) {
      pen.color = colors[axis];
      final path = Path();
      for (var i = 0; i < history.length; i++) {
        final x = size.width * i / (history.length - 1);
        final y = size.height *
            (1 - (history[i][axis] as int).clamp(-2000, 2000) / 2000) /
            2;
        if (i == 0) {
          path.moveTo(x, y);
        } else {
          path.lineTo(x, y);
        }
      }
      canvas.drawPath(path, pen);
    }
  }

  @override
  bool shouldRepaint(_SensorPainter oldDelegate) => true;
}
