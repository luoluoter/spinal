import 'dart:math' as math;
import 'dart:typed_data';
import 'dart:ui' as ui;

import 'package:file_selector/file_selector.dart';

/// Keep chosen files and sensor frames in memory. Decode with a pixel budget
/// before showing any data from a device. The caller owns the returned frame.
Future<ui.Image> decodeControlFrame(Uint8List bytes) async {
  if (bytes.isEmpty || bytes.length > 12000000) {
    throw const FormatException('图片为空或过大');
  }
  final buffer = await ui.ImmutableBuffer.fromUint8List(bytes);
  try {
    final descriptor = await ui.ImageDescriptor.encoded(buffer);
    try {
      final width = descriptor.width, height = descriptor.height;
      if (width > 8192 || height > 8192 || width * height > 16000000) {
        throw const FormatException('图片超过可预览尺寸');
      }
      final codec = await descriptor.instantiateCodec();
      try {
        return (await codec.getNextFrame()).image;
      } finally {
        codec.dispose();
      }
    } finally {
      descriptor.dispose();
    }
  } finally {
    buffer.dispose();
  }
}

/// Letterbox the image to the exact panel size before asking the user to send.
/// A preview and the payload are always derived from the same PNG.
Future<Uint8List> panelImage(ui.Image image, int width, int height) async {
  final recorder = ui.PictureRecorder();
  final canvas = ui.Canvas(recorder);
  canvas.drawColor(const ui.Color(0xffffffff), ui.BlendMode.src);
  final scale = math.min(width / image.width, height / image.height);
  canvas.drawImageRect(
      image,
      ui.Rect.fromLTWH(0, 0, image.width.toDouble(), image.height.toDouble()),
      ui.Rect.fromCenter(
          center: ui.Offset(width / 2, height / 2),
          width: image.width * scale,
          height: image.height * scale),
      ui.Paint()..filterQuality = ui.FilterQuality.high);
  final picture = recorder.endRecording();
  try {
    final frame = await picture.toImage(width, height);
    try {
      final png = await frame.toByteData(format: ui.ImageByteFormat.png);
      if (png == null) throw const FormatException('无法生成屏幕图片');
      return Uint8List.sublistView(png);
    } finally {
      frame.dispose();
    }
  } finally {
    picture.dispose();
  }
}

Future<Uint8List?> chooseControlFile(String field, String action) async {
  final audio = field == 'wav_base64', jpeg = field == 'jpeg_base64';
  final file = await openFile(acceptedTypeGroups: [
    if (audio)
      const XTypeGroup(label: 'WAV', extensions: ['wav'])
    else if (jpeg)
      const XTypeGroup(label: 'JPEG', extensions: ['jpg', 'jpeg'])
    else
      const XTypeGroup(label: '图片', extensions: ['jpg', 'jpeg', 'png'])
  ]);
  if (file == null) return null;
  final size = await file.length();
  if (size < 1 || size > (audio ? 1200000 : 12000000))
    throw const FormatException('文件为空或过大');
  final bytes = await file.readAsBytes();
  if (audio) {
    if (bytes.length < 45 ||
        String.fromCharCodes(bytes.take(4)) != 'RIFF' ||
        String.fromCharCodes(bytes.sublist(8, 12)) != 'WAVE') {
      throw const FormatException('请选有效的 WAV 文件');
    }
    return bytes;
  }
  final frame = await decodeControlFrame(bytes);
  try {
    if (jpeg &&
        (bytes[0] != 255 ||
            bytes[1] != 216 ||
            bytes.length > 262144 ||
            frame.width * frame.height > 4194304)) {
      throw const FormatException('请选用不超过 256 KB 和 400 万像素的 JPEG');
    }
    return switch (action) {
      'lcd147_display' => await panelImage(frame, 320, 172),
      'ee05_display' => await panelImage(frame, 800, 480),
      'display.image@1' => await panelImage(frame, 412, 412),
      _ => bytes
    };
  } finally {
    frame.dispose();
  }
}
