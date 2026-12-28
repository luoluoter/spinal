import 'dart:convert';
import 'dart:math';
import 'link.dart';

final _random = Random.secure();
String _id() => List.generate(
    16, (_) => _random.nextInt(256).toRadixString(16).padLeft(2, '0')).join();
final _key = RegExp(r'^[a-f0-9]{32}$');
final _profile = RegExp(r'^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$');
const _invalid = FormatException('记忆数据不完整，保留原有副本');

/// Phone edits live next to their last accepted baseline. Nothing is merged by title.
class MemoryCopy {
  final String key, title, note;
  final String? profile, remoteId, baseline;
  final int revision;
  const MemoryCopy._(this.key, this.title, this.note, this.profile,
      this.remoteId, this.baseline, this.revision);

  factory MemoryCopy.local(String title, String note) {
    title = title.trim();
    note = note.trim();
    if (title.isEmpty ||
        title.runes.length > 64 ||
        note.isEmpty ||
        note.runes.length > 320 ||
        RegExp(r'[\x00-\x1f\x7f]|密码|口令|密钥|令牌|私钥|验证码|api[-_ ]?key|bearer\s|password|token|sk-[a-z0-9_-]{8,}',
                caseSensitive: false)
            .hasMatch('$title $note')) {
      throw const FormatException('只写简短偏好，标题 1–64 字，正文 1–320 字，不保存凭据');
    }
    return MemoryCopy._(_id(), title, note, null, null, null, 0);
  }
  factory MemoryCopy.remote(String profile, Map row, {String? key}) {
    final id = row['memory_id'], revision = row['revision'];
    if (id is! String ||
        !_key.hasMatch(id) ||
        revision is! int ||
        revision < 1 ||
        row['title'] is! String ||
        row['note'] is! String ||
        (row['title'] as String).runes.length > 64 ||
        (row['note'] as String).runes.length > 320) throw _invalid;
    return MemoryCopy._(key ?? _id(), row['title'], row['note'], profile, id,
        row['note'], revision);
  }
  MemoryCopy edit(String text) => MemoryCopy._(
      key,
      title,
      MemoryCopy.local(title, text).note,
      profile,
      remoteId,
      baseline,
      revision);
  bool get edited => note != baseline;
  bool changedSince(MemoryCopy incoming) =>
      revision != incoming.revision || baseline != incoming.note;
  Map get data => {
        'key': key,
        'title': title,
        'note': note,
        'profile': profile,
        'memory_id': remoteId,
        'revision': revision,
        'baseline': baseline
      };
  static List<MemoryCopy> decode(String? data) {
    if (data == null) return [];
    try {
      final value = jsonDecode(data);
      if (value['v'] != 1) throw _invalid;
      final rows = <MemoryCopy>[];
      for (final row in value['copies']) {
        if (!_key.hasMatch(row['key']) || rows.any((n) => n.key == row['key']))
          throw _invalid;
        final profile = row['profile'];
        if (profile != null &&
            (!_profile.hasMatch(profile) ||
                !_key.hasMatch(row['memory_id']) ||
                row['baseline'] is! String ||
                row['revision'] < 1)) throw _invalid;
        rows.add(MemoryCopy._(row['key'], row['title'], row['note'], profile,
            row['memory_id'], row['baseline'], row['revision']));
      }
      return rows;
    } catch (_) {
      throw _invalid;
    }
  }
}

class MemoryExchange {
  final ExchangePost post;
  final Future<void> Function(String) write;
  List<MemoryCopy> copies = [], offered = [];
  final _requests = <String, ({String id, MemoryCopy copy})>{};
  final _uncertain = <String>{};
  bool uncertain(MemoryCopy item) => _uncertain.contains(item.key);
  final receipts = <String, String>{};
  String? profile;
  ExchangeCode? _target;
  String? _token;
  bool allowNew = false;
  final _clock = Stopwatch();
  int _seconds = 0;
  MemoryExchange(this.post, this.write);
  int get seconds => max(0, _seconds - _clock.elapsed.inSeconds);
  bool get paired => _token != null && seconds > 0;
  bool pending(MemoryCopy item) => _requests.containsKey(item.key);
  MemoryCopy? remote(MemoryCopy local) => offered
      .where((n) => n.profile == local.profile && n.remoteId == local.remoteId)
      .firstOrNull;
  MemoryCopy? local(MemoryCopy incoming) => copies
      .where((n) =>
          n.profile == incoming.profile && n.remoteId == incoming.remoteId)
      .firstOrNull;
  void close() {
    _target = null;
    _token = null;
    profile = null;
    allowNew = false;
    _seconds = 0;
    _clock.stop();
    offered = [];
    _requests.clear();
    _uncertain.clear();
    receipts.clear();
  }

  Future<void> _save(List<MemoryCopy> next) async {
    final raw =
        jsonEncode({'v': 1, 'copies': next.map((c) => c.data).toList()});
    if (utf8.encode(raw).length > 2 * 1024 * 1024)
      throw const FormatException('手机副本已满，请先整理本机记忆');
    await write(raw);
    copies = next;
  }

  Future<void> keep(MemoryCopy item) async {
    final id = item.remoteId == null ? item.key : local(item)?.key ?? item.key;
    if (_requests.containsKey(id)) throw const FormatException('请先在电脑处理待审修改');
    await _save([item, ...copies.where((n) => n.key != id)]);
    receipts.remove(id);
  }

  Future<void> forget(MemoryCopy item) async {
    if (pending(item)) throw const FormatException('请先在电脑处理待审修改');
    await _save([...copies.where((n) => n.key != item.key)]);
  }

  Future<void> pair(String qr) async {
    close();
    final target = ExchangeCode.parse(qr);
    final data = await post(target, '/pair', {'code': target.code}, null);
    final token = data['token'];
    if (token is! String || !RegExp(r'^[\w-]{43}$').hasMatch(token))
      throw _invalid;
    await _merge(data);
    _target = target;
    _token = token;
  }

  Future<void> refresh() async {
    if (!paired) throw const FormatException('连接已到期，请重新扫码');
    final target = _target!;
    try {
      final data = await post(target, '/pull', {}, _token);
      if (identical(target, _target)) await _merge(data);
    } on ExchangeRefused catch (e) {
      if (e.status == 401 || e.status == 403) close();
      rethrow;
    }
  }

  Future<void> _merge(Map data) async {
    final peer = data['profile_id'], ttl = data['expires_in'];
    if (peer is! String ||
        !_profile.hasMatch(peer) ||
        profile != null && peer != profile ||
        ttl is! int ||
        ttl < 0 ||
        ttl > 600 ||
        data['allow_new'] is! bool ||
        data['memories'] is! List ||
        data['results'] is! List) throw _invalid;
    final next = [
      for (final row in data['memories']) MemoryCopy.remote(peer, row)
    ];
    final results = <String, String>{};
    final updates = <String, MemoryCopy>{};
    for (final e in _requests.entries) {
      final found = (data['results'] as List)
          .where((row) => row['id'] == e.value.id)
          .firstOrNull;
      if (found == null) continue;
      _uncertain.remove(e.key);
      if (found['status'] == 'pending') continue;
      if (found['status'] == 'rejected') {
        results[e.key] = '电脑已拒绝 · 手机副本保留';
      } else if (found['status'] == 'accepted') {
        final item = e.value.copy;
        final row = (data['memories'] as List)
            .where((r) => r['memory_id'] == found['memory_id'])
            .firstOrNull;
        if (row != null &&
            row['revision'] == found['revision'] &&
            row['note'] == item.note &&
            row['title'] == item.title &&
            (item.remoteId == null || item.remoteId == row['memory_id']) &&
            copies.contains(item)) {
          updates[e.key] = MemoryCopy.remote(peer, row, key: e.key);
          results[e.key] = '电脑已接受 · 两端一致';
        } else {
          results[e.key] = '电脑已接受 · 请重新比较';
        }
      } else {
        throw _invalid;
      }
    }
    if (updates.isNotEmpty)
      await _save([for (final item in copies) updates[item.key] ?? item]);
    receipts.addAll(results);
    for (final key in results.keys) {
      _requests.remove(key);
    }
    offered = next;
    profile = peer;
    allowNew = data['allow_new'];
    _seconds = ttl;
    _clock
      ..reset()
      ..start();
  }

  /// Send only after a tap on this particular record. A lost reply is retried
  /// with the same id, never as an additional proposed change.
  Future<void> propose(MemoryCopy item, {bool reviewed = false}) async {
    if (!paired || !copies.contains(item))
      throw const FormatException('请先配对并核对本机副本');
    final current = remote(item);
    if (item.profile != null && (current == null || item.profile != profile) ||
        item.profile == null && !allowNew)
      throw const FormatException('电脑没有选择这条记忆或未开启接收');
    if (current != null && item.changedSince(current) && !reviewed) {
      throw const FormatException('电脑记忆已变化，请比较两个版本');
    }
    final id = _requests[item.key]?.id ?? _id();
    _requests[item.key] = (id: id, copy: item);
    receipts.remove(item.key);
    late final Map result;
    try {
      result = await post(
          _target!,
          '/submit',
          {
            'client_id': id,
            'note': item.note,
            if (current == null)
              'title': item.title
            else ...{
              'memory_id': current.remoteId!,
              'revision': current.revision
            }
          },
          _token);
      if (result['id'] != id) throw _invalid;
      _uncertain.remove(item.key);
    } on ExchangeRefused catch (e) {
      _requests.remove(item.key);
      _uncertain.remove(item.key);
      if (e.status == 401 || e.status == 403) close();
      rethrow;
    } catch (_) {
      _uncertain.add(item.key);
      rethrow;
    }
    if (result['status'] != 'pending') await refresh();
  }
}
