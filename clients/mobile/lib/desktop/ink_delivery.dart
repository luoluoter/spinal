import 'dart:async';
import 'dart:convert';
import 'dart:ffi';
import 'dart:io';
import 'dart:typed_data';

import 'package:crypto/crypto.dart';
import 'package:flutter/foundation.dart' show mapEquals;
import 'deployment_protocol.dart';
import 'local_spinal.dart';

/// Only the compiled, locally previewed drawing crosses this private pipe.
/// The model transport and MCP have no access to the signer's input channel.
typedef InkSigner = Future<Map> Function(Map<String, dynamic> request);

Future<Map> signInProfile(Map<String, dynamic> request) async {
  final arch = switch (Abi.current()) {
    Abi.macosArm64 => 'aarch64',
    Abi.macosX64 => 'x86_64',
    _ => throw const FormatException('当前签名助手仅支持 macOS')
  };
  final root = File(Platform.resolvedExecutable)
      .parent
      .parent
      .uri
      .resolve('Resources/SpinalRuntime/');
  Process? child;
  try {
    child = await Process.start(
        root.resolve('$arch/bin/python3.12').toFilePath(),
        [
          '-IB',
          root.resolve('source/spinal-cord/runtime/ink_signer.py').toFilePath()
        ],
        workingDirectory: root.toFilePath());
    child.stderr.drain<void>().ignore();
    final reply = child.stdout.transform(utf8.decoder).join();
    child.stdin.add(utf8.encode(jsonEncode(request)));
    await child.stdin.close();
    final output = await reply.timeout(const Duration(seconds: 12));
    if (await child.exitCode != 0 || output.length > 32768)
      throw const FormatException('签名助手未完成');
    final data = jsonDecode(output);
    if (data is Map && data['error'] is String)
      throw DeploymentError(data['error']);
    if (data is Map) return data;
  } on DeploymentError {
    rethrow;
  } catch (_) {
    child?.kill();
  }
  throw const DeploymentError('内置签名助手不可用，请检查 Mac 安装包');
}

void _check(bool ok, [String message = '设备状态不完整，请重新读取']) {
  if (!ok) throw DeploymentError(message);
}

bool _hex(Object? v, int length) =>
    v is String && v.length == length && RegExp(r'^[a-f0-9]+$').hasMatch(v);
bool _uint(Object? v) => v is int && v >= 0 && v <= 0xffffffff;

class InkReview {
  InkReview._(this.delivery, this.state, this.fingerprint);
  final InkDelivery delivery;
  final Map state;
  final String fingerprint;
  bool used = false;
  String get mode => state['owned'] != true
      ? 'bind'
      : state['publisher_fingerprint'] == fingerprint
          ? 'owner'
          : 'guest';
  String get code => fingerprint.substring(0, 8).toUpperCase();
  String? get active => state['active_app'];
  Map get slots => state['slots'];
  int next(String slot) {
    final current = slots[slot];
    if (current != null) return current + 1;
    final now = DateTime.now();
    return now.year * 1000000 + now.month * 10000 + now.day * 100;
  }
}

class InkDelivery {
  InkDelivery(this.client, this.snapshot, this.organ, Uint8List elf,
      {this.signer = signInProfile})
      : elf = Uint8List.fromList(elf).asUnmodifiableView();
  final LocalSpinal client;
  final SpinalSnapshot snapshot;
  final SpinalOrgan organ;
  final InkSigner signer;
  final Uint8List elf;
  static const slots = ['today', 'calendar'];

  Future<Map> _plan() async {
    final entry = await client
        .tool(snapshot, 'ee05_ink_plan', {'organ_id': organ.id}, organ: organ);
    final versions = entry['slots'];
    _check(entry['organ_id'] == organ.id &&
        _hex(entry['hardware_id'], 12) &&
        _uint(entry['generation']) &&
        _uint(entry['boot_id']) &&
        _uint(entry['publisher_epoch']) &&
        entry['publisher_epoch'] <= 65535 &&
        entry['firmware'] is String &&
        (entry['firmware'] as String).isNotEmpty &&
        entry.containsKey('publisher_fingerprint') &&
        entry['owned'] is bool &&
        (entry['owned']
            ? _hex(entry['publisher_fingerprint'], 64)
            : entry['publisher_fingerprint'] == null) &&
        entry.containsKey('active_app') &&
        versions is Map &&
        (entry['active_app'] == null ||
            versions.containsKey(entry['active_app'])) &&
        versions.keys.every(
            const {'today', 'calendar', 'wallpaper', 'reader'}.contains) &&
        versions.values.every((v) => _uint(v) && v > 0));
    return entry;
  }

  Map<String, dynamic> _base(Map state) => {
        'profile_id': snapshot.profile,
        'port': snapshot.port,
        'hardware_id': state['hardware_id']
      };
  Future<InkReview> review() async {
    _check(organ.kind == 'ee05' &&
        organ.ready &&
        elf.length >= 52 &&
        elf.length <= 4096);
    final state = await _plan();
    final key = await signer({'op': 'identity', ..._base(state)});
    _check(_hex(key['fingerprint'], 64), '未取得本机身份');
    return InkReview._(this, state, key['fingerprint']);
  }

  Future<String> install(InkReview review, String slot, int release,
      void Function(String) progress) async {
    _check(
        identical(review.delivery, this) &&
            !review.used &&
            slots.contains(slot) &&
            release == review.next(slot) &&
            _uint(release),
        '画稿、版本或目标已变化，请重新读取');
    review.used = true;
    final state = review.state;
    final fp = review.fingerprint;
    final digest = sha256.convert(elf).toString();
    progress('正在本机签名…');
    final encoded = base64Encode(elf);
    final signed = await signer({
      'op': 'sign',
      ..._base(state),
      'fingerprint': fp,
      'app': slot,
      'release': release,
      'firmware': state['firmware'],
      'elf': encoded
    });
    final bundle = signed['bundle'];
    _check(
        bundle is Map &&
            bundle['elf'] == encoded &&
            bundle['publisher'] is String &&
            sha256.convert(base64Decode(bundle['publisher'])).toString() ==
                fp &&
            bundle['metadata'] is Map &&
            bundle['metadata']['app'] == slot &&
            bundle['metadata']['firmware'] == state['firmware'] &&
            bundle['metadata']['release'] == release,
        '签名包与画稿不一致，未写入器官');
    progress('正在验证签名并加入本机库…');
    final item = await DeploymentSession(client, snapshot, organ)
        .importBytes(utf8.encode(jsonEncode(bundle)));
    _check(item.publisher == fp && item.version == release && item.slot == slot,
        '发布者或版本不一致');
    progress(review.mode == 'owner'
        ? '同主 · 正在写入并核对运行状态…'
        : '在 EE05 核对 ' + review.code + '，60 秒内长按中键 2 秒。左右键取消。确认后自动写入并运行。');
    final args = {
      'organ_id': organ.id,
      'item_id': item.id,
      'confirmation': {
        'plan': state,
        'mode': review.mode,
        'item_id': item.id,
        'fingerprint': fp,
        'sha256': digest,
        'slot': slot,
        'release': release,
        'run': true
      }
    };
    Map? result;
    try {
      result =
          await client.tool(snapshot, 'ee05_ink_install', args, organ: organ);
    } on Exception {
      /* Only re-read. Never repeat a write with a lost receipt. */
    }
    final seen = result?['observed'];
    bool matches(Map o) =>
        o['organ_id'] == organ.id &&
        o['hardware_id'] == state['hardware_id'] &&
        _uint(o['boot_id']) &&
        o['boot_id'] == state['boot_id'] &&
        _uint(o['generation']) &&
        o['generation'] ==
            ((state['generation'] +
                    2 +
                    (review.active == null ? 0 : 1) +
                    (review.mode == 'bind' ? 1 : 0)) &
                0xffffffff) &&
        _uint(o['publisher_epoch']) &&
        o['firmware'] == state['firmware'] &&
        o['owned'] == true &&
        o['publisher_epoch'] ==
            state['publisher_epoch'] + (review.mode == 'bind' ? 1 : 0) &&
        o['publisher_fingerprint'] ==
            (review.mode == 'guest' ? state['publisher_fingerprint'] : fp) &&
        o['active_app'] == slot &&
        o['slots'] is Map &&
        (o['slots'] as Map).values.every(_uint) &&
        mapEquals(o['slots'], {...review.slots, slot: release});
    if (result?['result'] == 'applied' &&
        result?['organ_id'] == organ.id &&
        result?['mode'] == review.mode &&
        result?['sha256'] == digest &&
        _uint(result?['release']) &&
        result?['release'] == release &&
        result?['app'] == slot &&
        seen is Map &&
        matches(seen)) {
      return '画稿正在运行 · ' +
          slotTitle(slot) +
          '槽 · ' +
          release.toString() +
          '\n已核对板端版本和运行状态';
    }
    progress('未收到完整回执，正在读取板端状态…');
    Map? now;
    try {
      now = await _plan();
    } on Exception {/* Unknown, never retry. */}
    if (now == null ||
        now['hardware_id'] != state['hardware_id'] ||
        now['boot_id'] != state['boot_id']) {
      throw const DeploymentError('未确认结果，请检查设备连接和槽位。没有自动重试。');
    }
    if (matches(now))
      throw const DeploymentError('已读到目标版本正在运行，缺少完整安装回执。请勿重复写入。');
    final installed = now['slots'][slot] == release;
    final bound = review.mode == 'bind' &&
        now['owned'] == true &&
        now['publisher_fingerprint'] == fp;
    throw DeploymentError((bound ? '已认主。' : '') +
        (installed ? '目标版本已在槽内，未确认运行。' : '未读到目标版本。') +
        (now['active_app'] == null ? '当前没有应用运行，可在器官详情启动。' : '请核对当前正在运行的应用。'));
  }
}
