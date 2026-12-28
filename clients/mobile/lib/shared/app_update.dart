import 'dart:async';

// Keep the bundled Cupertino widgets compatible with the app Flutter SDK.
// ignore: deprecated_member_use
import 'package:flutter/cupertino.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';

import 'body_ui.dart';

typedef UpdateView = ({
  bool busy,
  bool available,
  String message,
  String? current,
  double? progress,
  String amount,
  VoidCallback request
});

class AppUpdatePage extends StatefulWidget {
  const AppUpdatePage({super.key, this.mapBuilder});
  final Widget Function(UpdateView)? mapBuilder;

  static bool get supported =>
      !kIsWeb && defaultTargetPlatform == TargetPlatform.android;

  @override
  State<AppUpdatePage> createState() => _AppUpdatePageState();
}

class _AppUpdatePageState extends State<AppUpdatePage> {
  static const _channel = MethodChannel('body/app_update');

  bool _busy = false;
  int? _candidate;
  int _received = 0;
  int _total = 0;
  bool _verifying = false;
  String? _current;
  String _message = '检查是否有新版 Body App。';

  Future<void> _request({bool install = false}) async {
    final code = _candidate;
    if (_busy || (install && code == null)) return;
    setState(() {
      _busy = true;
      _received = 0;
      _total = 0;
      _verifying = false;
      if (!install) _candidate = null;
      _message = install ? '正在准备下载…' : '正在检查更新…';
    });
    final progressTimer = install
        ? Timer.periodic(
            const Duration(milliseconds: 350), (_) => _pollProgress())
        : null;
    try {
      final response = await _channel.invokeMapMethod<String, Object?>(
        install ? 'install' : 'check',
        install ? {'code': code} : null,
      );
      if (!mounted) return;
      setState(() {
        _current = response?['current'] as String? ?? _current;
        switch (response?['status']) {
          case 'available':
            _candidate = response?['code'] as int?;
            _message = '发现新版本 ${response?['version']}。';
          case 'current':
            _candidate = null;
            _message = '当前已是最新版本。';
          case 'unconfigured':
            _candidate = null;
            _message = '此版本尚未配置更新渠道。';
          case 'permission':
            _message = '在系统设置允许 Body 安装更新，然后返回重试。';
          case 'installer':
            _message = '请在 Android 安装界面确认覆盖更新。';
          default:
            _message = '无法读取更新状态，请重试。';
        }
      });
    } on PlatformException catch (error) {
      if (mounted) {
        setState(() => _message = error.message ?? '无法更新应用，请重试。');
      }
    } finally {
      progressTimer?.cancel();
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _pollProgress() async {
    try {
      final value = await _channel.invokeMapMethod<String, Object?>('progress');
      if (!mounted || !_busy || value == null) return;
      final received = value['received'] as int?;
      final total = value['total'] as int?;
      if (received == null || total == null || total <= 0) return;
      setState(() {
        _received = received.clamp(0, total);
        _total = total;
        _verifying = value['stage'] == 'verifying';
        _message = switch (value['stage']) {
          'delta' => '正在下载差分更新…',
          'patching' => '正在合成安装包…',
          'fallback' => '正在下载完整安装包…',
          'verifying' => '正在校验安装包…',
          _ => '正在下载更新…',
        };
      });
    } on PlatformException {
      // The active install request reports any terminal error.
    }
  }

  String _mib(int bytes) => (bytes / (1024 * 1024)).toStringAsFixed(1);

  Widget _downloadProgress() {
    final fraction = _received / _total;
    final percent = (fraction * 100).floor();
    return Semantics(
      label: _verifying ? '正在校验安装包' : '应用下载进度',
      value: '$percent%',
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          ClipRRect(
            borderRadius: BorderRadius.circular(4),
            child: SizedBox(
              height: 8,
              child: ColoredBox(
                color: bodyLine,
                child: Align(
                  alignment: Alignment.centerLeft,
                  child: FractionallySizedBox(
                    widthFactor: fraction,
                    heightFactor: 1,
                    child: ColoredBox(color: bodyAccent),
                  ),
                ),
              ),
            ),
          ),
          const SizedBox(height: 8),
          Text('$percent% · ${_mib(_received)} / ${_mib(_total)} MiB'),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    if (widget.mapBuilder != null) {
      final show = _busy && _total > 0;
      return widget.mapBuilder!((
        busy: _busy,
        available: _candidate != null,
        message: _message,
        current: _current,
        progress: show ? _received / _total : null,
        amount: show ? '${_mib(_received)} / ${_mib(_total)} MiB' : '',
        request: () => _request(install: _candidate != null),
      ));
    }
    return PopScope(
      canPop: !_busy,
      child: BodyPage(
        title: '应用更新',
        children: [
          BodyHeading('更新 Body',
              description: _current == null ? null : '当前版本  $_current'),
          const SizedBox(height: 26),
          BodyStatus(_message, busy: _busy && _total == 0),
          if (_busy && _total > 0) ...[
            const SizedBox(height: 18),
            _downloadProgress(),
          ],
          if (!_busy) ...[
            const SizedBox(height: 18),
            BodyAction(_candidate == null ? '检查更新' : '下载并安装',
                onPressed: () => _request(install: _candidate != null)),
            if (_candidate != null)
              CupertinoButton(
                onPressed: _request,
                child: const Text('重新检查'),
              ),
          ],
        ],
      ),
    );
  }
}
