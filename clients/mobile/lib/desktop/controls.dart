import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';
import 'dart:ui' as ui;

import 'package:audioplayers/audioplayers.dart';
// ignore: deprecated_member_use
import 'package:flutter/cupertino.dart';

import '../map/sky.dart';
import '../phone/mobile_media.dart' show MobileMedia;
import 'controls_labels.dart';
import 'controls_media.dart';
import 'controls_receipt.dart';
import 'local_spinal.dart';

const _tools = {
  'camera_snapshot': '拍照',
  'lcd147_imu': '读取姿态',
  'lcd147_display': '发送图片',
  'ee05_status': '读取屏幕状态',
  'ee05_display': '发送图片',
  'sticky_status': '读取环境与电池',
  'recamera_inference': '读取推理结果',
};
const _fields = {
  'text': '朗读文字',
  'prompt': '描述',
  'seed': '种子',
  'built_in': '内置摄像头',
  'enabled': '开启灯光',
  'sync_light': '灯光同步',
  'probe_capacity': '查询容量',
  'duration_ms': '录音毫秒',
  'percent': '百分比',
  'red': '红',
  'green': '绿',
  'blue': '蓝',
  'jpeg_base64': '选择 JPEG',
  'image_base64': '选择图片',
  'wav_base64': '选择 WAV',
};
const _defaults = {
  'duration_ms': 1500,
  'percent': 40,
  'seed': 1,
  'red': 70,
  'green': 130,
  'blue': 180,
  'built_in': false,
  'enabled': true,
  'sync_light': false,
  'probe_capacity': false,
};
const _panelSchema = {
  'required': ['image_base64'],
  'properties': {
    'image_base64': {'type': 'string'}
  }
};

/// Shared by the map and Pi. The MCP channel rechecks the selected organ
/// before dispatch. Availability here never grants permission to run a tool.
List<String> controlActions(SpinalOrgan organ) {
  if (!organ.ready || organ.id.isEmpty) return const [];
  final caps = organ.availableCapabilities.where(
      (id) => controlLabels.containsKey(id) && organ.schemas.containsKey(id));
  return <String>{...caps, ...organ.nativeTools}.toList(growable: false);
}

String controlTitle(String id) => controlLabels[id] ?? _tools[id] ?? id;

/// Pi suggestions are restricted to the actions above. They can prefill
/// visible parameters, never a target, file path or media payload.
/// [call] is scoped by the owner to the current profile and organ.
class OrganControls extends StatefulWidget {
  const OrganControls(
      {super.key,
      required this.organ,
      required this.accent,
      required this.call,
      this.pickFile = chooseControlFile,
      this.plan,
      this.onDispatch,
      this.onResult});
  final SpinalOrgan organ;
  final Color accent;
  final Future<Map> Function(String tool, Map<String, dynamic> args) call;
  final Future<Uint8List?> Function(String field, String action) pickFile;
  final Map? plan;
  final void Function(String label)? onDispatch;
  final void Function(String label, bool success)? onResult;
  @override
  State<OrganControls> createState() => _OrganControlsState();
}

class _OrganControlsState extends State<OrganControls> {
  String? action, warning;
  bool busy = false, playing = false;
  int epoch = 0, polls = 0;
  Timer? poll;
  final values = <String, dynamic>{};
  final cursor = <String, dynamic>{'cursor': null, 'session': null};
  ControlReceipt? receipt;
  Uint8List? picked;
  ui.Image? preview;
  AudioPlayer? player;
  SpinalOrgan get organ => widget.organ;
  String get title => controlTitle(action ?? '');
  Map get schema =>
      organ.schemas[action] ??
      (action == 'lcd147_display' || action == 'ee05_display'
          ? _panelSchema
          : const {});
  Map get fields =>
      schema['properties'] is Map ? schema['properties'] : const {};
  List<String> get options => controlActions(organ);
  bool suggested = false;

  @override
  void initState() {
    super.initState();
    selectPlan();
  }

  @override
  void didUpdateWidget(OrganControls old) {
    super.didUpdateWidget(old);
    if (old.organ.id != organ.id || old.organ.kind != organ.kind) {
      cursor.updateAll((_, __) => null);
      selectPlan();
    } else if (!busy &&
        (widget.plan != old.plan ||
            !options.contains(action) && action != null)) {
      selectPlan();
    }
  }

  @override
  void dispose() {
    epoch++;
    poll?.cancel();
    player?.dispose();
    preview?.dispose();
    super.dispose();
  }

  void selectPlan() {
    final plan = widget.plan;
    final id = plan?['capability'];
    if (plan != null &&
        id is String &&
        options.contains(id) &&
        (plan['organ_id'] == null || plan['organ_id'] == organ.id)) {
      choose(id,
          seed: controlLabels.containsKey(id) && plan['arguments'] is Map
              ? plan['arguments']
              : null);
      suggested = true;
    } else {
      choose(options.length == 1 && plan == null ? options.first : null);
      if (plan != null) warning = 'Pi 建议的动作与当前器官不匹配，请自行选择。';
    }
  }

  void choose(String? next, {Map? seed}) {
    epoch++;
    poll?.cancel();
    preview?.dispose();
    preview = null;
    player?.dispose();
    player = null;
    busy = playing = false;
    warning = null;
    picked = null;
    receipt = null;
    action = next;
    suggested = false;
    values.clear();
    if (next == null) return;
    if (next == 'input.events@1') return;
    for (final key in fields.keys.whereType<String>()) {
      if (!_fields.containsKey(key) || key.endsWith('_base64')) continue;
      final v = seed?[key], fallback = _defaults[key];
      values[key] = switch (fallback) {
        bool() => v is bool ? v : fallback,
        int() => v is int ? v : fallback,
        _ => v is String && v.length <= 1000 ? v : '',
      };
    }
  }

  Map<String, dynamic> arguments() {
    if (action == 'input.events@1') return Map.of(cursor);
    final args = <String, dynamic>{};
    for (final key in fields.keys.whereType<String>()) {
      if (!_fields.containsKey(key)) continue;
      final spec = fields[key];
      if (spec is! Map) throw const FormatException('参数声明有变，请刷新连接');
      dynamic v = values[key];
      final name = _fields[key];
      if (key.endsWith('_base64')) {
        if (picked != null) {
          v = base64Encode(picked!);
        } else if (key == 'wav_base64' && action == 'audio.play@1') {
          v = MobileMedia.testTone();
        } else {
          throw FormatException('请先$name');
        }
      } else if (_defaults[key] is int) {
        v = int.tryParse(v.toString().trim());
        final lo = spec['minimum'] ?? 0, hi = spec['maximum'] ?? 4294967295;
        if (v == null || v < lo || v > hi)
          throw FormatException('$name 需要 $lo 至 $hi 的整数');
      }
      if (v is String) {
        v = v.trim();
        final hi =
            spec['maxLength'] ?? (key.endsWith('_base64') ? 2666668 : 1000);
        final length = key.endsWith('_base64') ? v.length : v.runes.length;
        if (length < (spec['minLength'] ?? 1))
          throw FormatException('请填写$name');
        if (length > hi)
          throw FormatException(
              key.endsWith('_base64') ? '文件超过器官限制，请换小一点的文件' : '$name 最多 $hi 字');
      }
      if (v != null) args[key] = v;
    }
    if (schema['required'] is List &&
        (schema['required'] as List).any((k) => !args.containsKey(k))) {
      throw const FormatException('此能力需要额外参数，请刷新并核对版本');
    }
    return args;
  }

  Future<void> pick(String field) async {
    if (busy) return;
    final revision = epoch;
    setState(() {
      busy = true;
      warning = null;
    });
    try {
      final data = await widget.pickFile(field, action!);
      if (data == null) return;
      final image =
          field == 'wav_base64' ? null : await decodeControlFrame(data);
      if (revision != epoch) {
        image?.dispose();
        return;
      }
      picked = data;
      preview?.dispose();
      preview = image;
      receipt = null;
    } catch (e) {
      if (revision == epoch) {
        picked = null;
        preview?.dispose();
        preview = null;
        receipt = null;
        warning = e is FormatException ? e.message : '无法读取文件，请检查格式与大小';
      }
    } finally {
      if (revision == epoch) setState(() => busy = false);
    }
  }

  Future<void> play() async {
    final audio = receipt?.wav;
    if (audio == null || playing || busy) return;
    final revision = epoch;
    setState(() {
      playing = true;
      warning = null;
    });
    Directory? temp;
    try {
      // On macOS BytesSource writes a persistent hashed copy. Use a private,
      // disposable clip for playback instead, including cancellation paths.
      final home = Platform.environment['HOME'];
      if (home == null) throw const FormatException();
      temp =
          await Directory('$home/Library/Caches').createTemp('spinal-preview-');
      final file = await File('${temp.path}/clip.wav').writeAsBytes(audio);
      if (revision != epoch) return;
      final p = player = AudioPlayer();
      await Future.wait<void>([
        p.onPlayerComplete.first,
        p.play(DeviceFileSource(file.path, mimeType: 'audio/wav'), volume: .25)
      ], eagerError: true)
          .timeout(const Duration(seconds: 18));
    } catch (_) {
      if (revision == epoch) warning = '本机试听失败，请检查音频输出';
    } finally {
      if (temp != null) {
        try {
          await temp.delete(recursive: true);
        } on FileSystemException {
          if (revision == epoch) warning = '试听缓存暂未清除，请检查本机目录权限';
        }
      }
      if (revision == epoch) {
        player?.dispose();
        player = null;
        setState(() => playing = false);
      }
    }
  }

  Future<void> run({bool automatic = false}) async {
    final id = action;
    if (id == null || busy || playing || !options.contains(id)) return;
    final revision = epoch;
    final current = receipt;
    final pending = current?.pending == true;
    Map<String, dynamic> args;
    try {
      args = pending ? {} : arguments();
    } catch (e) {
      setState(() => warning = e is FormatException ? e.message : '请核对器官当前参数');
      return;
    }
    final target = organ.id;
    final job = current?.job, ticket = current?.ticket;
    final capability = controlLabels.containsKey(id);
    final command = job != null
        ? 'capability_job'
        : ticket != null
            ? 'ee05_status'
            : capability
                ? 'invoke_capability'
                : id;
    final payload = <String, dynamic>{
      'organ_id': target,
      if (job != null)
        'job_id': job
      else if (ticket != null)
        'expected_ticket': ticket
      else if (capability) ...{
        'capability': id,
        'arguments': args
      } else ...{
        ...args,
        if (id == 'camera_snapshot' || id == 'lcd147_imu') 'max_age_ms': 0,
      }
    };
    poll?.cancel();
    setState(() {
      busy = true;
      warning = null;
      if (!automatic) polls = 0;
      if (!pending) {
        receipt = null;
        if (picked == null) {
          preview?.dispose();
          preview = null;
        }
      }
    });
    var received = false;
    try {
      if (!automatic) widget.onDispatch?.call(pending ? '查询进度' : title);
      final reply = await widget.call(command, payload);
      if (revision != epoch) return;
      final result =
          parseControlReceipt(id, target, reply, job: job, ticket: ticket);
      final image = result.picture == null
          ? null
          : await decodeControlFrame(result.picture!);
      if (revision != epoch) {
        image?.dispose();
        return;
      }
      if (image != null) {
        preview?.dispose();
        preview = image;
      }
      if (id == 'input.events@1') {
        final output = reply['output'];
        if (output['session'] is String && output['cursor'] is int) {
          cursor.updateAll((key, _) => output[key]);
        }
      }
      receipt = result;
      if (result.pending) {
        if (++polls < 10)
          poll = Timer(const Duration(seconds: 2), () => run(automatic: true));
        return;
      }
      received = !result.failed;
    } catch (_) {
      if (revision == epoch) {
        warning = pending ? '进度未确认，可继续查询原任务。' : '没有取得有效回执。请先核对器官状态，操作未自动重发。';
      }
    } finally {
      if (revision == epoch) {
        setState(() => busy = false);
        if (receipt?.pending != true || warning != null)
          widget.onResult?.call(title, received);
      }
    }
  }

  Widget button(String text, VoidCallback? tap, {bool primary = false}) =>
      CupertinoButton(
          minimumSize: const Size(0, 36),
          padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 7),
          color: primary ? widget.accent.withValues(alpha: .15) : null,
          onPressed: tap,
          child: Text(text,
              textAlign: TextAlign.center,
              style: TextStyle(
                  fontSize: 13, color: tap == null ? mist : widget.accent)));
  Widget note(String text, {Color color = mist}) => Padding(
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: Text(text,
          style: TextStyle(fontSize: 12, height: 1.45, color: color)));
  Widget field(String key) {
    final disabled = busy || playing || receipt?.pending == true;
    if (key.endsWith('_base64'))
      return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        if (key == 'wav_base64' && action == 'audio.play@1' && picked == null)
          note('默认播放半秒测试音，也可以选择自己的 WAV。'),
        button(_fields[key]!, disabled ? null : () => pick(key)),
        if (picked != null) note('已选择  ·  ${picked!.lengthInBytes} B')
      ]);
    final value = values[key];
    if (value is bool)
      return Row(children: [
        Expanded(child: note(_fields[key]!)),
        CupertinoSwitch(
            value: value,
            onChanged: disabled ? null : (v) => setState(() => values[key] = v))
      ]);
    final numeric = _defaults[key] is int;
    return Padding(
        padding: const EdgeInsets.symmetric(vertical: 4),
        child: Row(children: [
          SizedBox(width: 66, child: note(_fields[key]!)),
          Expanded(
              child: CupertinoTextFormFieldRow(
            padding: EdgeInsets.zero,
            initialValue: value?.toString() ?? '',
            style: const TextStyle(color: paper, fontSize: 14),
            enabled: !disabled,
            maxLines: numeric ? 1 : 3,
            placeholder: numeric ? '数字' : '输入${_fields[key]}',
            keyboardType: numeric ? TextInputType.number : TextInputType.text,
            decoration: BoxDecoration(
                color: widget.accent.withValues(alpha: .09),
                borderRadius: BorderRadius.circular(9)),
            onChanged: (v) => values[key] = v,
          ))
        ]));
  }

  @override
  Widget build(BuildContext context) {
    final choices = options;
    if (choices.isEmpty) return const SizedBox.shrink();
    final id = action;
    final locked = busy || playing;
    final result = receipt;
    final notice = switch (id) {
      'camera_snapshot' || 'camera.capture@1' => '拍摄一张新照片',
      'screen.capture@1' => '截取当前屏幕画面',
      'audio.record@1' => '使用麦克风录音',
      'lcd147_display' || 'ee05_display' || 'display.image@1' => '替换屏幕当前画面',
      _ => null,
    };
    return Column(
        key: ValueKey(epoch),
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const SizedBox(height: 12),
          Row(children: [
            Expanded(
                child: Text('器官操作',
                    style: TextStyle(fontSize: 13, color: widget.accent))),
            if (id != null && choices.length > 1)
              button('换个动作', locked ? null : () => setState(() => choose(null)))
          ]),
          if (id == null)
            Wrap(children: [
              for (final c in choices)
                button(controlTitle(c), () => setState(() => choose(c)))
            ])
          else ...[
            if (suggested) note('Pi 建议  ·  请核对后执行', color: gold),
            if (id != 'input.events@1')
              for (final key
                  in fields.keys.whereType<String>().where(_fields.containsKey))
                field(key),
            if (preview != null)
              ClipRRect(
                  borderRadius: BorderRadius.circular(10),
                  child: RawImage(
                      image: preview, height: 145, fit: BoxFit.contain)),
            if (notice != null) note('${organ.name}  ·  $notice'),
            button(
                busy
                    ? '等待器官回报…'
                    : result?.pending == true
                        ? '查询进度'
                        : title,
                locked ? null : run,
                primary: true),
            if (result != null) ...[
              note(result.text,
                  color: result.failed
                      ? rose
                      : result.pending
                          ? gold
                          : jade),
              if (result.wav != null)
                button(playing ? '正在播放' : '在这台 Mac 试听', locked ? null : play),
            ],
          ],
          if (warning != null) note(warning!, color: gold),
        ]);
  }
}
