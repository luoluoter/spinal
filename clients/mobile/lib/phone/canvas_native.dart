import 'dart:async';
import 'dart:convert';
import 'dart:io';

// ignore: deprecated_member_use
import 'package:flutter/cupertino.dart';
import 'package:webview_flutter/webview_flutter.dart';

import 'mobile_media.dart';
import 'mobile_organ.dart';
import 'mobile_usb_debug.dart';

class NerveCanvas extends StatefulWidget {
  const NerveCanvas({super.key, required this.organMode});

  final bool organMode;

  @override
  State<NerveCanvas> createState() => _NerveCanvasState();
}

class _NerveCanvasState extends State<NerveCanvas> {
  late final WebViewController controller;
  AppLifecycleListener? lifecycle;
  Future<MobileOrgan>? organ;
  bool visible = true;
  final media = MobileMedia();
  String? mediaStatus;
  String? latestTopology;
  bool canvasLoaded = false;
  Timer? topologyExpiry;

  @override
  void initState() {
    super.initState();
    if (widget.organMode) {
      visible =
          WidgetsBinding.instance.lifecycleState == AppLifecycleState.resumed;
      final registration = MobileOrgan.start(_remoteMedia, _receiveTopology)
          .then((organ) => organ..visible = visible);
      organ = registration;
      lifecycle = AppLifecycleListener(onStateChange: (state) {
        visible = state == AppLifecycleState.resumed;
        unawaited(registration.then<void>((organ) => organ.visible = visible,
            onError: _ignore));
      });
    }
    controller = WebViewController()
      ..setJavaScriptMode(JavaScriptMode.unrestricted)
      ..setNavigationDelegate(NavigationDelegate(onPageFinished: (_) async {
        final registration = organ;
        if (registration == null) {
          if (mounted) await controller.runJavaScript('showSpinalMode()');
          return;
        }
        try {
          final endpoint = await registration;
          if (mounted) {
            await controller.runJavaScript(
                'showMobileOrgan(${jsonEncode(endpoint.id)}, ${MobileOrgan.port})');
            canvasLoaded = true;
            final snapshot = latestTopology;
            if (snapshot != null) {
              await controller.runJavaScript('showSpinalTopology($snapshot)');
            }
          }
        } catch (_) {
          if (mounted) {
            await controller.runJavaScript('showMobileOrganError()');
          }
        }
      }))
      ..loadFlutterAsset('assets/nerve_canvas.html');
  }

  void _receiveTopology(Map<String, dynamic> snapshot) {
    if (!mounted) return;
    final encoded = jsonEncode(snapshot);
    if (canvasLoaded && latestTopology != encoded) {
      unawaited(controller.runJavaScript('showSpinalTopology($encoded)'));
    }
    latestTopology = encoded;
    topologyExpiry?.cancel();
    topologyExpiry = Timer(const Duration(seconds: 30), () {
      latestTopology = null;
      if (mounted && canvasLoaded) {
        unawaited(controller.runJavaScript('markSpinalTopologyStale()'));
      }
    });
  }

  Future<Map<String, Object>> _remoteMedia(
      String capability, Map<String, dynamic> args) async {
    final usbDebug =
        Platform.isAndroid && capability == mobileUsbDebugCapability;
    final label =
        usbDebug ? mobileUsbDebugLabel(args) : mobileMediaLabels[capability];
    if (label == null || !mounted || !visible || media.busy) {
      throw StateError('手机当前无法执行该操作');
    }
    final action = capability == 'light.set@1'
        ? (args['enabled'] == true ? '打开手电筒' : '关闭手电筒')
        : label;
    BuildContext? dialogContext;
    final timer = Timer(const Duration(seconds: 20), () {
      final dialog = dialogContext;
      if (dialog != null &&
          dialog.mounted &&
          ModalRoute.of(dialog)?.isCurrent == true) {
        Navigator.of(dialog).pop(false);
      }
    });
    bool? allowed;
    try {
      allowed = await showCupertinoDialog<bool>(
        context: context,
        builder: (dialog) {
          dialogContext = dialog;
          return CupertinoAlertDialog(
            title: Text('允许脊髓${action}？'),
            actions: [
              CupertinoDialogAction(
                  onPressed: () => Navigator.pop(dialog, false),
                  child: const Text('拒绝')),
              CupertinoDialogAction(
                  onPressed: () => Navigator.pop(dialog, true),
                  child: const Text('允许一次')),
            ],
          );
        },
      );
    } finally {
      timer.cancel();
    }
    if (allowed != true || !mounted || !visible) throw StateError('用户未授权');
    await Future<void>.delayed(const Duration(milliseconds: 300));
    return usbDebug ? MobileUsbDebug.run(args) : media.run(capability, args);
  }

  Future<void> _test(String capability) async {
    if (media.busy) return;
    setState(() => mediaStatus = '正在${mobileMediaLabels[capability]}…');
    try {
      final result = await media.run(
          capability,
          switch (capability) {
            'light.set@1' => {'enabled': true},
            'audio.record@1' => {'duration_ms': 3000},
            'audio.play@1' => {'wav_base64': MobileMedia.testTone()},
            _ => <String, dynamic>{},
          });
      if (!mounted) return;
      final image = result['jpeg_base64'] as String?;
      final audio = result['wav_base64'] as String?;
      setState(() => mediaStatus = capability == 'light.set@1'
          ? '手电筒已开启，15 秒后自动关闭'
          : '${mobileMediaLabels[capability]}完成');
      if (image != null) {
        await showCupertinoDialog<void>(
          context: context,
          builder: (dialog) => CupertinoAlertDialog(
            title: Text(mobileMediaLabels[capability]!),
            content: Image.memory(base64Decode(image)),
            actions: [
              CupertinoDialogAction(
                  onPressed: () => Navigator.pop(dialog),
                  child: const Text('关闭'))
            ],
          ),
        );
      }
      if (audio != null) {
        await media.run('audio.play@1', {'wav_base64': audio});
      }
    } catch (error) {
      if (mounted) setState(() => mediaStatus = error.toString());
    }
  }

  static void _ignore(Object error, StackTrace stackTrace) {}

  @override
  void dispose() {
    topologyExpiry?.cancel();
    lifecycle?.dispose();
    unawaited(organ?.then<void>((organ) => organ.close(), onError: _ignore));
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final canvas = WebViewWidget(controller: controller);
    if (!widget.organMode) return canvas;
    return Column(
      children: [
        Wrap(
          alignment: WrapAlignment.center,
          children: [
            for (final entry in mobileMediaLabels.entries)
              CupertinoButton(
                padding: const EdgeInsets.symmetric(horizontal: 10),
                onPressed: () => _test(entry.key),
                child: Text(entry.value),
              ),
          ],
        ),
        if (mediaStatus != null) Text(mediaStatus!),
        Expanded(child: canvas),
      ],
    );
  }
}
