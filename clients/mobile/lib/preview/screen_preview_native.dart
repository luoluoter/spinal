import 'dart:async';
import 'dart:collection';
import 'dart:io';

// ignore: deprecated_member_use
import 'package:flutter/cupertino.dart';
import 'package:flutter/services.dart';

import 'screen_preview_source.dart';

class ScreenPreviewContents extends StatefulWidget {
  const ScreenPreviewContents({super.key});

  @override
  State<ScreenPreviewContents> createState() => _ScreenPreviewContentsState();
}

class _ScreenPreviewContentsState extends State<ScreenPreviewContents> {
  static const _usb = MethodChannel('body/usb_diagnostics');
  static const _media = MethodChannel('body/mobile_media');

  final _token = TextEditingController();
  bool _useUsb = true;
  bool _fullScreen = true;
  bool _projectionActive = false;
  Timer? _projectionWatch;
  bool _portrait = false;
  bool _speed = true;
  bool _touchControl = false;
  final _rollingFrames = Queue<int>();
  final _clock = Stopwatch()..start();
  int? _lastBytes;

  double get _framesPerSecond {
    if (_rollingFrames.length < 2) return 0;
    final interval = _rollingFrames.last - _rollingFrames.first;
    return interval <= 0 ? 0 : (_rollingFrames.length - 1) * 1000 / interval;
  }

  bool _fill = false;
  Map<String, bool> _layout() => {'portrait': _portrait, 'fill': _fill};
  bool _usbRunning = false;
  bool _pushingFrame = false;
  Timer? _usbFrames;
  late final AppLifecycleListener _lifecycle;
  ScreenPreviewSource? _source;
  String? _address;
  String? _error;
  var _frames = 0;
  var _connected = false;
  var _busy = false;

  @override
  void initState() {
    super.initState();
    _lifecycle = AppLifecycleListener(
      onPause: _onBackground,
      onHide: _onBackground,
    );
    unawaited(_findAddress());
  }

  void _onBackground() {
    if (!_fullScreen) unawaited(_stop());
  }

  Future<void> _startProjection() async {
    final allowed = await _media.invokeMethod<bool>('requestProjection');
    if (allowed != true) throw StateError('系统未授权屏幕共享');
    if (!mounted) {
      await _media.invokeMethod<void>('stopProjection');
      return;
    }
    _projectionActive = true;
    _projectionWatch = Timer.periodic(const Duration(seconds: 1), (_) async {
      final active = await _media.invokeMethod<bool>('projectionActive');
      if (active != true && mounted && _projectionActive) {
        setState(() => _error = '系统已停止整屏投影');
        unawaited(_stop());
      }
    });
  }

  Future<void> _findAddress() async {
    final interfaces =
        await NetworkInterface.list(type: InternetAddressType.IPv4);
    if (!mounted) return;
    final wifi = interfaces.where((link) => link.name.startsWith('wlan'));
    setState(() =>
        _address = wifi.isEmpty ? null : wifi.first.addresses.first.address);
  }

  Future<void> _start() async {
    FocusScope.of(context).unfocus();
    setState(() {
      _busy = true;
      _error = null;
      _frames = 0;
      _lastBytes = null;
      _rollingFrames.clear();
    });
    try {
      if (_useUsb &&
          _fullScreen &&
          _touchControl &&
          await _media.invokeMethod<bool>('lcdTouchReady') != true) {
        if (!mounted) return;
        setState(() => _error = '请在安卓无障碍设置中启用「Body LCD147 触摸回控」，然后返回开始投影。');
        await _media.invokeMethod<void>('openLcdTouchSettings');
        return;
      }
      if (_fullScreen) await _startProjection();
      if (!mounted) return;
      if (_useUsb) {
        await _startUsb();
        return;
      }
      await _findAddress();
      final address = _address;
      if (!mounted || address == null) throw StateError('请先连接 Wi‑Fi');
      final source = ScreenPreviewSource(
        _token.text,
        (frames) {
          if (mounted) setState(() => _frames = frames);
        },
        (connected) {
          if (mounted) setState(() => _connected = connected);
        },
        _layout,
        fullScreen: _fullScreen,
      );
      _source = source;
      await source.start(InternetAddress(address));
      if (!mounted) return;
      setState(() => _frames = 0);
    } catch (error) {
      await _stop();
      if (mounted) setState(() => _error = error.toString());
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _startUsb() async {
    final devices = await _usb.invokeMapMethod<String, dynamic>('list');
    if (!mounted) return;
    final candidates = (devices?['devices'] as List? ?? [])
        .where((device) => device['probeSupported'] == true)
        .toList();
    if (candidates.length != 1) {
      throw StateError(
          candidates.isEmpty ? '请把 LCD147 接到手机 Type-C 口' : '请只连接一块 LCD147');
    }
    _usbRunning = true;
    await _usb.invokeMethod<void>('probe', {'id': candidates.single['id']});
    if (!mounted || !_usbRunning) return;
    await _usb.invokeMethod<void>('touchTestStart');
    if (!mounted || !_usbRunning) return;
    setState(() => _connected = true);
    _usbFrames = Timer.periodic(
        const Duration(milliseconds: 65), (_) => _pushUsbFrame());
    unawaited(_pushUsbFrame());
  }

  Future<void> _pushUsbFrame() async {
    if (!_usbRunning || _pushingFrame || !mounted) return;
    _pushingFrame = true;
    try {
      final layout = _layout();
      final capture = await _media.invokeMapMethod<String, dynamic>(
          _fullScreen ? 'captureProjection' : 'captureScreen',
          {'usbPreview': true, 'speed': _speed, ...layout});
      if (!mounted || !_usbRunning) return;
      final jpeg = capture?['bytes'] as Uint8List?;
      if (jpeg == null) return;
      final receipt =
          await _usb.invokeMapMethod<String, dynamic>('projectImage', {
        'jpeg': jpeg,
        if (_fullScreen && _touchControl) ...{
          'touchControl': true,
          'sourceWidth': capture?['sourceWidth'],
          'sourceHeight': capture?['sourceHeight'],
          'rotation': capture?['rotation'],
          ...layout,
        },
      });
      if (mounted && _usbRunning) {
        final now = _clock.elapsedMilliseconds;
        setState(() {
          _frames++;
          _lastBytes = receipt?['bytes'] as int?;
          _rollingFrames.add(now);
          while (
              _rollingFrames.length > 1 && now - _rollingFrames.first > 3000) {
            _rollingFrames.removeFirst();
          }
        });
      }
    } catch (error) {
      if (mounted && _usbRunning) {
        setState(() => _error = error.toString());
        unawaited(_stop());
      }
    } finally {
      _pushingFrame = false;
    }
  }

  Future<void> _stop() async {
    _usbFrames?.cancel();
    _projectionWatch?.cancel();
    final wasProjectionActive = _projectionActive;
    _projectionActive = false;
    if (wasProjectionActive) await _media.invokeMethod<void>('stopProjection');
    final wasUsb = _usbRunning;
    _usbRunning = false;
    if (wasUsb) {
      while (_pushingFrame) {
        await Future<void>.delayed(const Duration(milliseconds: 30));
      }
      try {
        await _usb.invokeMethod<void>('touchTestEnd');
      } on PlatformException {
        await _usb.invokeMethod<void>('stop');
      }
    }
    final source = _source;
    _source = null;
    await source?.stop();
    if (mounted) setState(() => _connected = false);
  }

  @override
  void dispose() {
    _lifecycle.dispose();
    _token.dispose();
    _usbFrames?.cancel();
    _projectionWatch?.cancel();
    if (_projectionActive)
      unawaited(_media.invokeMethod<void>('stopProjection'));
    if (_usbRunning) unawaited(_usb.invokeMethod<void>('stop'));
    unawaited(_source?.stop());
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final active = _source != null || _usbRunning;
    return ListView(
      padding: const EdgeInsets.all(20),
      children: [
        CupertinoSlidingSegmentedControl<bool>(
          groupValue: _useUsb,
          children: const {true: Text('USB 直连'), false: Text('Wi‑Fi 取景器')},
          onValueChanged: (value) {
            if (value != null && !_busy && !active)
              setState(() => _useUsb = value);
          },
        ),
        const SizedBox(height: 14),
        CupertinoSlidingSegmentedControl<bool>(
          groupValue: _fullScreen,
          children: const {false: Text('Body App'), true: Text('整个手机屏幕')},
          onValueChanged: (value) {
            if (value != null && !_busy && !active)
              setState(() => _fullScreen = value);
          },
        ),
        if (_fullScreen)
          const Padding(
            padding: EdgeInsets.only(top: 8),
            child: Text('确认 Android 的整屏共享授权后，可切换到其他 App。'),
          ),
        const SizedBox(height: 14),
        CupertinoSlidingSegmentedControl<bool>(
          groupValue: _portrait,
          children: const {false: Text('横放 LCD'), true: Text('竖放 LCD')},
          onValueChanged: (value) {
            if (value != null) setState(() => _portrait = value);
          },
        ),
        const SizedBox(height: 8),
        CupertinoSlidingSegmentedControl<bool>(
          groupValue: _fill,
          children: const {false: Text('完整显示'), true: Text('铺满裁切')},
          onValueChanged: (value) {
            if (value != null) setState(() => _fill = value);
          },
        ),
        const SizedBox(height: 8),
        if (_useUsb) ...[
          CupertinoSlidingSegmentedControl<bool>(
            groupValue: _speed,
            children: const {true: Text('流畅优先'), false: Text('清晰优先')},
            onValueChanged: (value) {
              if (value != null)
                setState(() {
                  _speed = value;
                  _rollingFrames.clear();
                });
            },
          ),
          const SizedBox(height: 8),
        ],
        if (_useUsb && _fullScreen)
          Row(
            mainAxisAlignment: MainAxisAlignment.spaceBetween,
            children: [
              const Text('LCD147 触摸回控'),
              CupertinoSwitch(
                value: _touchControl,
                onChanged: _busy || active
                    ? null
                    : (value) => setState(() {
                          _touchControl = value;
                          _error = null;
                        }),
              ),
            ],
          ),
        if (_portrait) const Text('将 LCD147 向左转 90°。'),
        const SizedBox(height: 14),
        if (_useUsb)
          const Text('USB 直连 LCD147。投屏期间暂停板上运行的 ELF，结束后恢复。')
        else ...[
          Text(_address == null
              ? '未连接 Wi‑Fi'
              : 'LCD147 图传源  $_address:${ScreenPreviewSource.port}'),
          const SizedBox(height: 14),
          CupertinoTextField(
            controller: _token,
            enabled: !active,
            obscureText: true,
            autocorrect: false,
            enableSuggestions: false,
            placeholder: '32 字节图传配对口令',
          ),
        ],
        const SizedBox(height: 12),
        CupertinoButton(
          onPressed: _busy
              ? null
              : active
                  ? _stop
                  : _start,
          child: Text(active
              ? '停止投屏'
              : _fullScreen
                  ? '开始整屏投影'
                  : '开始发送 Body App 画面'),
        ),
        Text(_connected
            ? _useUsb
                ? 'LCD147 已确认 $_frames 帧 · ${_framesPerSecond.toStringAsFixed(1)} FPS'
                : '图传接收端已连接 · 已发送 $_frames 帧'
            : active
                ? '等待 LCD147 连接'
                : '发送端未启动'),
        if (_connected && _lastBytes != null)
          Text('最近一帧 ${(_lastBytes! / 1024).toStringAsFixed(1)} KiB'),
        if (_error != null) Text(_error!),
      ],
    );
  }
}
