import 'dart:convert';
import 'dart:io';
import 'dart:math';
import 'dart:typed_data';
import 'dart:ui' as ui;

import 'package:audioplayers/audioplayers.dart';
import 'package:flutter/services.dart';
import 'package:image_picker/image_picker.dart';
import 'package:record/record.dart';

const mobileMediaLabels = {
  'light.set@1': '手电筒',
  'screen.capture@1': '截屏',
  'camera.capture@1': '拍照',
  'audio.record@1': '录音',
  'audio.play@1': '扬声器播放',
};

class MobileMedia {
  static const _channel = MethodChannel('body/mobile_media');
  bool busy = false;

  Future<Map<String, Object>> run(
      String capability, Map<String, dynamic> args) async {
    if (busy) throw StateError('手机正在执行另一项媒体操作');
    busy = true;
    try {
      return switch (capability) {
        'light.set@1' => await _torch(args['enabled'] as bool),
        'screen.capture@1' => await _screen(),
        'camera.capture@1' => await _camera(),
        'audio.record@1' => await _record(args['duration_ms'] as int),
        'audio.play@1' =>
          await _play(base64Decode(args['wav_base64'] as String)),
        _ => throw ArgumentError('未知手机能力'),
      };
    } finally {
      busy = false;
    }
  }

  Future<Map<String, Object>> _torch(bool enabled) async {
    final state =
        await _channel.invokeMethod<bool>('setTorch', {'enabled': enabled});
    if (state != enabled) throw StateError('系统未确认手电筒状态');
    return {'enabled': enabled};
  }

  Future<Map<String, Object>> _screen() async {
    final result =
        (await _channel.invokeMapMethod<String, dynamic>('captureScreen'))!;
    return _image(result['bytes'], result['width'], result['height']);
  }

  Future<Map<String, Object>> _camera() async {
    final photo = await ImagePicker().pickImage(
      source: ImageSource.camera,
      maxWidth: 1280,
      maxHeight: 1280,
      imageQuality: 82,
    );
    if (photo == null) throw StateError('已取消拍照');
    try {
      final bytes = await photo.readAsBytes();
      final codec = await ui.instantiateImageCodec(bytes);
      try {
        final frame = await codec.getNextFrame();
        try {
          return _image(bytes, frame.image.width, frame.image.height);
        } finally {
          frame.image.dispose();
        }
      } finally {
        codec.dispose();
      }
    } finally {
      await File(photo.path).delete();
    }
  }

  Map<String, Object> _image(Uint8List bytes, int width, int height) {
    if (bytes.length < 4 ||
        bytes.length > 1900000 ||
        bytes[0] != 255 ||
        bytes[1] != 216) {
      throw StateError('照片大小或格式无效');
    }
    return {
      'mime_type': 'image/jpeg',
      'jpeg_base64': base64Encode(bytes),
      'width': width,
      'height': height,
    };
  }

  Future<Map<String, Object>> _record(int duration) async {
    if (duration < 250 || duration > 5000)
      throw ArgumentError('录音时长须为 250–5000 毫秒');
    final recorder = AudioRecorder();
    final folder = await Directory.systemTemp.createTemp('body-record-');
    try {
      if (!await recorder.hasPermission()) throw StateError('请允许麦克风权限');
      await recorder.start(
        const RecordConfig(
            encoder: AudioEncoder.wav, sampleRate: 16000, numChannels: 1),
        path: '${folder.path}/capture.wav',
      );
      await Future<void>.delayed(Duration(milliseconds: duration));
      final path = await recorder.stop();
      if (path == null) throw StateError('录音未生成文件');
      final bytes = await File(path).readAsBytes();
      final clip = _wavDuration(bytes);
      if (clip == 0) throw StateError('录音为空');
      return {
        'mime_type': 'audio/wav',
        'wav_base64': base64Encode(bytes),
        'duration_ms': clip,
        'sample_rate': 16000,
        'channels': 1
      };
    } finally {
      await recorder.dispose();
      await folder.delete(recursive: true);
    }
  }

  Future<Map<String, Object>> _play(Uint8List bytes) async {
    final duration = _wavDuration(bytes);
    if (duration <= 0 || duration > 5000)
      throw ArgumentError('需要 5 秒以内的 PCM WAV');
    final player = AudioPlayer();
    try {
      final finished = player.onPlayerComplete.first;
      await player.play(BytesSource(bytes, mimeType: 'audio/wav'),
          volume: 0.25);
      await finished.timeout(Duration(milliseconds: duration + 4000));
      return {'played_ms': duration};
    } finally {
      await player.dispose();
    }
  }

  static int _wavDuration(Uint8List bytes) {
    if (bytes.length < 44 ||
        bytes.length > 1000000 ||
        ascii.decode(bytes.sublist(0, 4), allowInvalid: true) != 'RIFF' ||
        ascii.decode(bytes.sublist(8, 12), allowInvalid: true) != 'WAVE') {
      throw ArgumentError('WAV 格式无效');
    }
    final data = ByteData.sublistView(bytes);
    int byteRate = 0;
    for (var offset = 12; offset + 8 <= bytes.length;) {
      final tag =
          ascii.decode(bytes.sublist(offset, offset + 4), allowInvalid: true);
      final size = data.getUint32(offset + 4, Endian.little);
      final payload = offset + 8;
      if (size > bytes.length - payload) break;
      if (tag == 'fmt ' &&
          size >= 16 &&
          data.getUint16(payload, Endian.little) == 1) {
        byteRate = data.getUint32(payload + 8, Endian.little);
      }
      if (tag == 'data' && byteRate > 0)
        return (size * 1000 / byteRate).round();
      offset = payload + size + (size.isOdd ? 1 : 0);
    }
    throw ArgumentError('WAV 数据不完整');
  }

  static String testTone() {
    const samples = 8000;
    final bytes = Uint8List(44 + samples * 2);
    final data = ByteData.sublistView(bytes);
    bytes.setRange(0, 4, ascii.encode('RIFF'));
    data.setUint32(4, bytes.length - 8, Endian.little);
    bytes.setRange(8, 16, ascii.encode('WAVEfmt '));
    data.setUint32(16, 16, Endian.little);
    data.setUint16(20, 1, Endian.little);
    data.setUint16(22, 1, Endian.little);
    data.setUint32(24, 16000, Endian.little);
    data.setUint32(28, 32000, Endian.little);
    data.setUint16(32, 2, Endian.little);
    data.setUint16(34, 16, Endian.little);
    bytes.setRange(36, 40, ascii.encode('data'));
    data.setUint32(40, samples * 2, Endian.little);
    for (var i = 0; i < samples; i++) {
      data.setInt16(44 + i * 2, (sin(2 * pi * 440 * i / 16000) * 6000).round(),
          Endian.little);
    }
    return base64Encode(bytes);
  }
}
