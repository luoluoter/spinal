import 'dart:convert';
import 'dart:typed_data';

import 'controls_labels.dart';

/// The only follow-up to an accepted job or panel update is a read. No
/// rejected, delayed or malformed reply is turned into another submission.
class ControlReceipt {
  const ControlReceipt(this.text,
      {this.picture, this.wav, this.job, this.ticket, this.failed = false});
  final String text;
  final Uint8List? picture, wav;
  final String? job;
  final int? ticket;
  final bool failed;
  bool get pending => job != null || ticket != null;
}

Never _invalid() => throw const FormatException('未获得可核对的器官回执');

Uint8List _bytes(Object? data) {
  if (data is! String || data.isEmpty || data.length > 3000000) _invalid();
  return base64Decode(data);
}

String _imageSize(Map data) => data['width'] is int && data['height'] is int
    ? " · ${data['width']} × ${data['height']}"
    : '';

/// Only project understood fields. Adapter envelopes may contain hardware
/// identifiers, endpoint data or base64 payloads which do not belong on a map.
String _measurements(Map output) {
  const labels = {
    'battery_percent': '电量 %',
    'battery_mv': '电压 mV',
    'millivolts': '电压 mV',
    'version': '版本',
    'published_version': '可用版本',
    'firmware': '固件',
    'state': '状态',
    'online': '在线',
    'connected': '已连接',
    'configured': '已配置',
    'refresh': '刷新',
    'ticket': '票据',
    'volume': '音量',
    'brightness': '亮度',
    'percent': '进度 %',
    'inserted': '插卡',
    'sectors': '扇区',
    'hour': '时',
    'minute': '分',
    'second': '秒',
    'cause': '唤醒原因',
    'reset_reason': '复位原因',
    'present': '已检测',
    'enabled': '开启',
    'tcp': '数据连接',
    'applied': '已应用',
    'count': '数量',
    'label': '类别',
    'confidence': '置信度',
  };
  final parts = <String>[];
  for (final field in labels.entries) {
    final v = output[field.key];
    if (v is bool ||
        v is num ||
        v is String && RegExp(r'^[\w. -]{1,48}$').hasMatch(v)) {
      final value = v is bool ? (v ? '是' : '否') : v;
      parts.add('${field.value}  $value');
    }
  }
  final events = output['events'];
  if (events is List) {
    parts.add('输入事件  ${events.length} 条');
    for (final e in events.whereType<Map>().take(4)) {
      final kind = e['kind'] ?? e['type'];
      if (kind is String && RegExp(r'^[\w.-]{1,30}$').hasMatch(kind))
        parts.add(kind);
    }
  }
  final detections = output['detections'] ?? output['objects'];
  if (detections is List) {
    parts.add('识别目标  ${detections.length} 个');
    for (final d in detections.whereType<Map>().take(8)) {
      final label = d['label'], score = d['confidence'];
      if (label is String && label.length <= 48 && score is num) {
        parts.add('$label  ${(score * 100).round()}%');
      }
    }
  }
  return parts.join('  ·  ');
}

ControlReceipt parseControlReceipt(String action, String target, Map reply,
    {String? job, int? ticket}) {
  if (reply['organ_id'] != null && reply['organ_id'] != target) _invalid();
  if (reply['error'] != null || reply['ok'] == false) _invalid();

  Map output = reply;
  if (controlLabels.containsKey(action)) {
    if (reply['organ_id'] != target || reply['capability'] != action)
      _invalid();
    if (job != null) {
      if (reply['job_id'] != job) _invalid();
      switch (reply['state']) {
        case 'submitted':
        case 'queued':
        case 'running':
          return ControlReceipt(reply['state'] == 'running' ? '任务执行中' : '任务排队中',
              job: job);
        case 'failed':
          return const ControlReceipt('器官返回任务失败', failed: true);
        case 'complete':
          break;
        default:
          _invalid();
      }
    } else {
      final receipt = reply['execution'];
      if (receipt is! Map ||
          receipt['organ_id'] != target ||
          receipt['operation'] != action ||
          receipt['request_id'] is! String ||
          receipt['request_id'] != reply['request_id']) _invalid();
      if (receipt['stage'] == 'submitted') {
        final id = reply['output']?['job_id'];
        if (id is! String ||
            !RegExp(r'^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$')
                .hasMatch(id)) _invalid();
        return ControlReceipt('任务已提交，等待器官回报', job: id);
      }
      if (receipt['stage'] != 'responded') _invalid();
    }
    output = reply['output'] as Map;
  } else if (action == 'recamera_inference') {
    if (reply['source'] != 'live') _invalid();
    output = reply['output'] as Map;
  }
  if (output['error'] != null ||
      output['ok'] == false ||
      output['applied'] == false) _invalid();
  switch (action) {
    case 'ee05_display':
      final id = output['ticket'];
      if (id is! int || id < 1 || id > 0xffffffff) _invalid();
      if (ticket != null &&
          (ticket != id ||
              output['matches_ticket'] != true ||
              output['online'] != true)) _invalid();
      if (output['refresh'] == 'complete')
        return ControlReceipt('刷新完成  ·  票据 $id');
      if (const {
        'queued',
        'refreshing',
        'busy_timeout',
        'timeout',
        'incomplete'
      }.contains(output['refresh'])) {
        return ControlReceipt('等待刷新确认  ·  票据 $id', ticket: id);
      }
      return ControlReceipt('刷新未完成  ·  票据 $id', failed: true);
    case 'lcd147_display':
      if (output['display'] != 'acknowledged') _invalid();
      return const ControlReceipt('LCD147 已确认收图');
    case 'display.image@1':
      if (_imageSize(output).isEmpty) _invalid();
      return ControlReceipt('器官已确认收图${_imageSize(output)}');
    case 'lcd147_imu':
      final frames = output['samples'];
      if (output['organ_id'] != target || frames is! List || frames.length != 3)
        _invalid();
      String axes(String key) {
        final values = frames.last[key];
        if (values is! List ||
            values.length != 3 ||
            !values.every((v) => v is num)) _invalid();
        return values.join(' / ');
      }
      return ControlReceipt(
          '已收到 3 帧  ·  X / Y / Z\n加速度 mg  ${axes("acc_mg")}\n陀螺仪原值  ${axes("gyro_protocol_values")}');
    case 'sticky_status':
      final measurements = [
        if (output['battery_valid'] == 1) '电量  ${output["pct"]}%',
        if (output['environment_valid'] == 1) ...[
          '温度  ${output["temp_centi_c"] / 100} °C',
          '湿度  ${output["humidity_centi_pct"] / 100}%',
        ]
      ];
      if (measurements.isEmpty)
        return const ControlReceipt('暂未获取有效的电池或环境读数', failed: true);
      return ControlReceipt(measurements.join('  ·  '));
    case 'screen.capture@1':
    case 'camera.capture@1':
    case 'camera_snapshot':
    case 'image.generate@1':
      final data = _bytes(output['jpeg_base64'] ?? output['image_base64']);
      return ControlReceipt('已收到图像${_imageSize(output)}', picture: data);
    case 'audio.record@1':
    case 'speech.synthesize@1':
      final bytes = _bytes(output['wav_base64']);
      if (bytes.length <= 44 ||
          ascii.decode(bytes.sublist(0, 4)) != 'RIFF' ||
          ascii.decode(bytes.sublist(8, 12)) != 'WAVE') _invalid();
      final ms = output['duration_ms'];
      return ControlReceipt('已收到音频${ms is int ? '  ·  $ms 毫秒' : ''}',
          wav: bytes);
    case 'audio.play@1':
      final ms = output['played_ms'] ?? output['duration_ms'];
      if (ms is! int || ms < 1) _invalid();
      return ControlReceipt('扬声器回报  ·  $ms 毫秒');
    case 'speech.transcribe@1':
    case 'vision.describe@1':
      final words = output['text'];
      if (words is! String) _invalid();
      return ControlReceipt(words.trim().isEmpty ? '器官未识别到内容' : words);
    default:
      final details = _measurements(output);
      if (details.isEmpty) {
        if (action == 'recamera_inference' || action == 'vision.infer@1') {
          return const ControlReceipt('已收到推理结果，暂无可显示字段');
        }
        _invalid();
      }
      return ControlReceipt(details);
  }
}
