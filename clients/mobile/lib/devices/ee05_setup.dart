// Keep the bundled Cupertino widgets compatible with the app Flutter SDK.
// ignore: deprecated_member_use
import 'package:flutter/cupertino.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:shared_preferences/shared_preferences.dart';
// ignore: deprecated_member_use
import 'package:flutter/material.dart' show Icons;

import '../shared/body_ui.dart';

class Ee05SetupPage extends StatefulWidget {
  const Ee05SetupPage({super.key});

  static bool get supported =>
      !kIsWeb && defaultTargetPlatform == TargetPlatform.android;

  @override
  State<Ee05SetupPage> createState() => _Ee05SetupPageState();
}

class _Ee05SetupPageState extends State<Ee05SetupPage> {
  static const _channel = MethodChannel('body/ee05_setup');
  final _ssid = TextEditingController();
  final _password = TextEditingController();
  final _hotspotName = TextEditingController();
  final _hotspotKey = TextEditingController();
  bool _hotspot = false;
  bool _busy = false;
  bool _screenConfirmed = false;
  Map<String, Object?>? _board;
  List<Map<String, String>> _targets = const [];
  String? _status;
  Map<String, String>? _selected;

  @override
  void dispose() {
    _ssid.dispose();
    _password.dispose();
    _hotspotName.dispose();
    _hotspotKey.dispose();
    super.dispose();
  }

  Future<void> _scan() async {
    setState(() {
      _busy = true;
      _targets = const [];
      _status = '正在寻找处于配网模式的 EE05…';
    });
    try {
      final targets =
          await _channel.invokeListMethod<Map<Object?, Object?>>('scan');
      if (!mounted) return;
      setState(() {
        _targets = (targets ?? [])
            .map((row) => {
                  'name': row['name'] as String,
                  'address': row['address'] as String,
                })
            .toList();
        _status =
            _targets.isEmpty ? '未发现配网中的 EE05，请检查器官屏幕并重新扫描。' : '点选与器官屏幕名称一致的设备。';
      });
    } on PlatformException catch (error) {
      if (mounted) setState(() => _status = error.message ?? '扫描失败，请重试。');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _provision([String? address]) async {
    setState(() {
      _board = null;
      _screenConfirmed = false;
      _busy = true;
      _status = _hotspot ? '请确认 Android 的热点连接提示。' : '请按系统提示输入 EE05 屏幕上的配对码。';
    });
    try {
      final board =
          await _channel.invokeMapMethod<String, Object?>('provision', {
        'hotspot': _hotspot,
        'address': address,
        'ssid': _ssid.text,
        'password': _password.text,
        'deviceSsid': _hotspotName.text.trim(),
        'deviceKey': _hotspotKey.text.trim(),
      });
      if (!mounted) return;
      _password.clear();
      _hotspotKey.clear();
      setState(() {
        _board = board;
        _status = 'EE05 已连上 Wi-Fi，正在重启应用配置。';
      });
    } on PlatformException catch (error) {
      if (mounted) setState(() => _status = error.message ?? '配网失败，请重试。');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _testScreen() async {
    setState(() {
      _busy = true;
      _status = '正在发送画面并等待 EE05 刷新。';
    });
    try {
      await _channel.invokeMethod('screenTest', _board);
      if (mounted)
        setState(() {
          _status = 'EE05 回报刷新完成。请核对屏幕上的黑白条纹。';
          _screenConfirmed = true;
        });
    } on PlatformException catch (error) {
      if (mounted) setState(() => _status = error.message ?? '测试未完成。');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _finish() async {
    final board = _board;
    final device = board?['deviceId'];
    final ip = board?['ip'];
    if (device is! String || ip is! String) return;
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString('ee05.lastIp', ip);
    await prefs.setString('ee05.lastDeviceId', device);
    if (mounted) Navigator.of(context).pop(board);
  }

  Widget _field(
    String label,
    TextEditingController controller, {
    bool secret = false,
    String? hint,
  }) =>
      Padding(
        padding: const EdgeInsets.only(bottom: 13),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(label, style: const TextStyle(color: bodyMuted, fontSize: 13)),
            const SizedBox(height: 7),
            CupertinoTextField(
              controller: controller,
              enabled: !_busy,
              obscureText: secret,
              autocorrect: !secret,
              enableSuggestions: !secret,
              placeholder: hint,
              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 14),
              decoration: BoxDecoration(
                color: bodySurface,
                border: Border.all(color: bodyLine),
                borderRadius: BorderRadius.circular(12),
              ),
            ),
          ],
        ),
      );

  @override
  Widget build(BuildContext context) {
    final linked = _board != null;
    final enteringNetwork = _hotspot || _selected != null;
    return PopScope(
      canPop: !_busy,
      child: BodyPage(
        title: '添加 EE05',
        children: [
          BodyHeading(
            linked
                ? 'EE05 已联网'
                : enteringNetwork
                    ? '连接 Wi-Fi'
                    : '找到你的 EE05',
            description: linked
                ? '用一张测试图确认屏幕能正常刷新。'
                : enteringNetwork
                    ? '输入 EE05 要加入的 2.4 GHz 网络。'
                    : '在器官的「设备管理 → WI-FI」打开蓝牙配网。',
          ),
          if (linked) ...[
            const SizedBox(height: 24),
            BodyAction('测试刷屏', onPressed: _busy ? null : _testScreen),
            if (_screenConfirmed) ...[
              const SizedBox(height: 12),
              BodyAction('看到条纹，完成连接', onPressed: _busy ? null : _finish),
            ],
          ] else ...[
            const BodySection('连接方式'),
            CupertinoSlidingSegmentedControl<bool>(
              groupValue: _hotspot,
              children: const {
                false: Text('蓝牙'),
                true: Text('设备热点'),
              },
              onValueChanged: (value) {
                if (_busy || value == null || value == _hotspot) return;
                setState(() {
                  _hotspot = value;
                  _selected = null;
                  _targets = const [];
                  _status = null;
                });
              },
            ),
            if (_hotspot) ...[
              const BodySection('器官热点'),
              const Padding(
                padding: EdgeInsets.only(bottom: 12),
                child: Text('在 EE05 上选择 PHONE HOTSPOT SETUP。',
                    style: TextStyle(color: bodyMuted, fontSize: 14)),
              ),
              _field('热点名称', _hotspotName, hint: 'EE05-XXXX'),
              _field('热点密码', _hotspotKey, secret: true, hint: '器官屏幕上的密码'),
            ] else if (_selected == null) ...[
              const BodySection('可连接的器官'),
              for (final target in _targets)
                BodyRow(
                  icon: Icons.developer_board_outlined,
                  title: target['name']!,
                  description: '处于配网模式',
                  onPressed: _busy
                      ? null
                      : () => setState(() {
                            _selected = target;
                            _status = null;
                          }),
                ),
              const SizedBox(height: 12),
              BodyAction(_targets.isEmpty ? '扫描附近的 EE05' : '重新扫描',
                  onPressed: _busy ? null : _scan),
            ] else
              BodyRow(
                icon: Icons.developer_board_outlined,
                title: _selected!['name']!,
                description: '点按可更换设备',
                onPressed: _busy
                    ? null
                    : () => setState(() {
                          _selected = null;
                          _status = null;
                        }),
              ),
            if (enteringNetwork) ...[
              const BodySection('目标网络'),
              _field('Wi-Fi 名称', _ssid),
              _field('Wi-Fi 密码', _password, secret: true, hint: '开放网络可留空'),
              const SizedBox(height: 4),
              BodyAction('连接 Wi-Fi',
                  onPressed:
                      _busy ? null : () => _provision(_selected?['address'])),
            ],
          ],
          if (_status != null) ...[
            const SizedBox(height: 16),
            BodyStatus(_status!, busy: _busy),
          ],
          if (linked && !_busy)
            CupertinoButton(
              onPressed: () => setState(() {
                _board = null;
                _screenConfirmed = false;
                _targets = const [];
                _selected = null;
                _status = null;
              }),
              child: const Text('返回配网'),
            ),
        ],
      ),
    );
  }
}
