import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data' show Endian;

import 'package:flutter/services.dart';

/// JPEG source for the existing LCD147 camera_preview receiver.
class ScreenPreviewSource {
  ScreenPreviewSource(this.token, this.onFrames, this.onPeer, this.layout,
      {required this.fullScreen});

  static const port = 8091;
  static const _media = MethodChannel('body/mobile_media');
  final String token;
  final bool fullScreen;
  final void Function(int) onFrames;
  final void Function(bool) onPeer;
  final Map<String, bool> Function() layout;
  ServerSocket? _server;
  Socket? _peer;
  bool _starting = false;

  Future<void> start(InternetAddress address) async {
    if (_server != null || _starting) throw StateError('发送端已启动');
    if (!RegExp(r'^[!-~]{32}$').hasMatch(token)) {
      throw const FormatException('请输入 32 个 ASCII 字符的图传配对口令');
    }
    _starting = true;
    try {
      final server = await ServerSocket.bind(address, port);
      if (!_starting) {
        await server.close();
        return;
      }
      _server = server;
      server.listen(_accept);
    } finally {
      _starting = false;
    }
  }

  Future<void> _accept(Socket socket) async {
    if (_server == null || _peer != null) {
      socket.destroy();
      return;
    }
    _peer = socket;
    final authenticated = Completer<bool>();
    final expected = ascii.encode(token);
    final request = <int>[];
    final reader = socket.listen((bytes) {
      if (authenticated.isCompleted) {
        socket.destroy();
        return;
      }
      if (request.length + bytes.length > expected.length) {
        authenticated.complete(false);
        return;
      }
      request.addAll(bytes);
      if (request.length != expected.length) return;
      var difference = 0;
      for (var i = 0; i < expected.length; i++) {
        difference |= request[i] ^ expected[i];
      }
      authenticated.complete(difference == 0);
    }, onDone: () {
      if (!authenticated.isCompleted) authenticated.complete(false);
      socket.destroy();
    }, onError: (Object error) {
      if (!authenticated.isCompleted) authenticated.complete(false);
      socket.destroy();
    });
    var connected = false;
    try {
      if (!await authenticated.future.timeout(const Duration(seconds: 3)))
        return;
      if (_server == null || _peer != socket) return;
      connected = true;
      onPeer(true);
      var sent = 0;
      while (_server != null && _peer == socket) {
        final frame = await _media.invokeMapMethod<String, dynamic>(
          fullScreen ? 'captureProjection' : 'captureScreen',
          {'preview': true, ...layout()},
        );
        if (frame == null && fullScreen) {
          await Future<void>.delayed(const Duration(milliseconds: 100));
          continue;
        }
        final jpeg = frame?['bytes'] as Uint8List?;
        if (jpeg == null ||
            frame?['width'] != 320 ||
            frame?['height'] != 240 ||
            jpeg.length < 4 ||
            jpeg.length > 65536) {
          throw StateError('截屏未生成有效 QVGA JPEG');
        }
        if (_peer != socket) break;
        final length = ByteData(4)..setUint32(0, jpeg.length, Endian.big);
        socket.add(length.buffer.asUint8List());
        socket.add(jpeg);
        await socket.flush().timeout(const Duration(milliseconds: 900));
        onFrames(++sent);
        await Future<void>.delayed(const Duration(milliseconds: 180));
      }
    } catch (_) {
      // Close this viewer. The listener stays ready for the LCD's reconnect.
    } finally {
      socket.destroy();
      await reader.cancel();
      if (_peer == socket) {
        _peer = null;
        if (connected) onPeer(false);
      }
    }
  }

  Future<void> stop() async {
    _starting = false;
    final peer = _peer;
    _peer = null;
    peer?.destroy();
    final server = _server;
    _server = null;
    await server?.close();
  }
}
