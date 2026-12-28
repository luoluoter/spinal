import 'dart:convert';
import 'local_spinal.dart';

bool supportsDeployment(SpinalOrgan organ) => organ.boardKind != null;

/// Keyed by the board ABI slot name, not the project or package display title.
String slotTitle(String slot) =>
    const {
      'calendar': '月历',
      'reader': '电子书',
      'wallpaper': '壁纸',
      'today': '今日大字日历',
      'pointer': '触摸鼠标',
      'camera_preview': '取景器',
      'camera_preview_economy': '省流取景器',
      'touch_trigger': '触摸扳机',
      'spectrum': '声谱',
      'time_stop': '时停',
      'canvas': '画布',
      'hwcheck': '自检',
      'wordcards': '单词卡',
      'heartbeat': '心跳'
    }[slot] ??
    slot;

class DeploymentError implements Exception {
  const DeploymentError(this.message);
  final String message;
}

void _require(bool ok, [String message = '回执不完整，请重新读取']) {
  if (!ok) throw DeploymentError(message);
}

bool _uint(Object? v) => v is int && v >= 0 && v <= 0xffffffff;
final _sha256 = RegExp(r'^[a-f0-9]{64}$');
final _id = RegExp(r'^[a-z0-9][a-z0-9_-]{0,63}$');
bool _valid(Object? v, RegExp pattern) => v is String && pattern.hasMatch(v);
bool _text(Object? v) =>
    v is String &&
    v.trim().isNotEmpty &&
    v.length <= 180 &&
    !RegExp(r'[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]').hasMatch(v);
List<Map> _items(Map result, String key) {
  final rows = result[key];
  _require(rows is List && rows.every((e) => e is Map));
  return List<Map>.from(rows);
}

class BoardInventory {
  BoardInventory._(this._owner, this.boot, this.generation, this.versions,
      this.active, this.blocked);
  final DeploymentSession _owner;
  bool _used = false;
  final int boot, generation;
  final Map<String, int?> versions;
  final String? active, blocked;

  factory BoardInventory._parse(Map raw, DeploymentSession session) {
    final organ = session.organ;
    final kind = raw['kind'];
    _require(
        raw['source'] == 'board_ack' &&
            raw['organ_id'] == organ.id &&
            (kind == organ.kind ||
                (kind == 'adapter' && session.kind == 'watcher')),
        '板端回执与目标器官不符');
    _require(_uint(raw['boot_id']) && _uint(raw['generation']));
    final installed = <String, int?>{};
    for (final row in _items(raw, 'apps')) {
      _require(_valid(row['id'], _id) &&
          !installed.containsKey(row['id']) &&
          (row['release'] == null || _uint(row['release'])));
      installed[row['id']] = row['release'];
    }
    final active = raw['active_app'];
    final safe = active == null
        ? raw['run_state'] == 'idle'
        : raw['run_state'] == 'running' && installed.containsKey(active);
    return BoardInventory._(
        session,
        raw['boot_id'],
        raw['generation'],
        Map.unmodifiable(installed),
        safe ? active : null,
        !safe || raw['inventory_complete'] != true
            ? '设备没有回报完整槽位和运行状态'
            : raw['child_locked'] == true
                ? '童锁已开启，请先在设备上解锁'
                : null);
  }

  String? conflict(BoardRelease release) {
    if (blocked != null) return blocked;
    final installed = versions[release.slot];
    if (installed != null && installed >= release.version) {
      return installed == release.version ? '已安装' : '设备版本更高';
    }
    if (active == release.slot) return '请先停止正在运行的应用';
    return null;
  }
}

/// Items in the local signed library and signed source index share these fields.
class BoardRelease {
  BoardRelease._(this.id, this.name, this.slot, this.version, this.publisher,
      this.thirdParty, this.localVersion, this.digest);
  final String id, name, slot;
  final int version;
  final String? publisher, digest;
  final bool thirdParty;
  final int? localVersion;
  factory BoardRelease.parse(Map row) {
    final fingerprint = row['publisher_fingerprint'],
        digest = row['package_sha256'];
    _require(_valid(row['id'], _id) &&
        _text(row['name']) &&
        _valid(row['app'], _id) &&
        _uint(row['release']) &&
        row['release'] > 0 &&
        (fingerprint == null || _valid(fingerprint, _sha256)) &&
        (row['local_release'] == null || _uint(row['local_release'])) &&
        (digest == null || _valid(digest, _sha256)));
    return BoardRelease._(
        row['id'],
        row['name'],
        row['app'],
        row['release'],
        fingerprint,
        row['trust_state'] == 'third_party',
        row['local_release'],
        digest);
  }
}

class InstallPlan {
  InstallPlan._(
      this.package, this.inventory, this.replaces, this._confirmation);
  final BoardRelease package;
  final BoardInventory inventory;
  final List<String> replaces;
  final Map<String, dynamic> _confirmation;
  String get firmware => _confirmation['firmware'];
  bool get updating => inventory.versions.containsKey(package.slot);
}

typedef DeploymentResult = ({
  bool verified,
  String message,
  BoardInventory? board
});

/// Each call goes through the same verified, profile-bound MCP path. Only the
/// Spinal service handles trust, verifies artifacts and performs device I/O.
class DeploymentSession {
  DeploymentSession(this.client, this.snapshot, this.organ);
  final LocalSpinal client;
  final SpinalSnapshot snapshot;
  final SpinalOrgan organ;

  String get kind => organ.boardKind ?? organ.kind;

  Future<Map> _board(String tool, [Map<String, dynamic> extra = const {}]) {
    _require(
        supportsDeployment(organ) &&
            organ.ready &&
            snapshot.organs.any(
                (o) => o.id == organ.id && o.kind == organ.kind && o.ready),
        '器官未就绪，请先刷新地图');
    return client.tool(snapshot, tool, {'organ_id': organ.id, ...extra},
        organ: organ);
  }

  Future<BoardInventory> report() async =>
      BoardInventory._parse(await _board('board_app_report'), this);

  Future<List<BoardRelease>> library() async {
    final rows =
        _items(await client.tool(snapshot, 'app_library_list', {}), 'apps');
    return [
      for (final row in rows)
        if (row['kind'] == kind && row['trust_state'] != 'unsigned')
          BoardRelease.parse(row)
    ];
  }

  Future<List<String>> sources() async {
    final rows = _items(
        await client.tool(snapshot, 'app_release_sources', {}), 'sources');
    return [
      for (final row in rows)
        if (_valid(row['id'], _id)) row['id'] as String
    ];
  }

  Future<List<BoardRelease>> releases(String source) async {
    final data =
        await client.tool(snapshot, 'app_release_list', {'source_id': source});
    _require(data['source_id'] == source, '发布源已变化，请重新读取');
    return [
      for (final row in _items(data, 'items'))
        if (row['kind'] == kind) BoardRelease.parse(row)
    ];
  }

  Future<BoardRelease> fetch(String source, BoardRelease release) async {
    final result = await client.tool(snapshot, 'app_library_fetch', {
      'source_id': source,
      'item_id': release.id,
      'expected_release': release.version,
      if (release.digest != null) 'expected_sha256': release.digest,
    });
    return _imported(result, release);
  }

  static const maxBytes = 128 * 1024;
  Future<BoardRelease> importBytes(List<int> bytes) async {
    _require(bytes.isNotEmpty && bytes.length <= maxBytes, '只接受 128 KB 以内的分享包');
    final bundle = jsonDecode(utf8.decode(bytes));
    _require(
        bundle is Map &&
            bundle['format'] == 'spinal-app-v1' &&
            bundle['metadata'] is Map,
        '请选择已签名的 .spinalapp 分享包');
    final metadata = bundle['metadata'] as Map;
    _require(metadata['kind'] == kind, '包的目标板型不是当前器官');
    final release = BoardRelease.parse({...metadata, 'id': bundle['id']});
    final result =
        await client.tool(snapshot, 'app_library_import', {'bundle': bundle});
    return _imported(result, release);
  }

  Future<BoardRelease> _imported(Map result, BoardRelease expected) async {
    _require(
        {'imported', 'present'}.contains(result['result']) &&
            result['id'] == expected.id,
        '没有收到入库确认，请重新读取本机库');
    final item = (await library())
        .where((entry) =>
            entry.id == expected.id &&
            entry.slot == expected.slot &&
            entry.version == expected.version)
        .firstOrNull;
    _require(item != null, '本机应用库已变化，请重新读取');
    return item!;
  }

  Future<InstallPlan> prepare(BoardRelease release) async {
    final board = await report();
    final conflict = board.conflict(release);
    if (conflict != null) throw DeploymentError(conflict);
    final info = await _board('app_library_check', {'item_id': release.id});
    final c = info['confirmation'];
    final replaced = info['replaces'];
    _require(
        c is Map &&
            c['item_id'] == release.id &&
            c['kind'] == kind &&
            c['organ_id'] == organ.id &&
            info['organ_id'] == organ.id &&
            c['app'] == release.slot &&
            info['app'] == release.slot &&
            c['release'] == release.version &&
            info['release'] == release.version &&
            c['firmware'] == info['firmware'] &&
            _text(c['firmware']) &&
            info['name'] == release.name &&
            info['active_app'] == board.active &&
            info['updating'] == board.versions.containsKey(release.slot) &&
            c['boot_id'] == board.boot &&
            c['generation'] == board.generation &&
            _valid(c['sha256'], _sha256) &&
            (!release.thirdParty ||
                _valid(c['publisher_grant_sha256'], _sha256)) &&
            replaced is List &&
            replaced.every(board.versions.containsKey) &&
            jsonEncode(c['replaces']) == jsonEncode(replaced),
        '应用或设备状态变化，请重新检查');
    return InstallPlan._(
        release, board, List.unmodifiable(replaced), Map.from(c));
  }

  Future<DeploymentResult> install(InstallPlan plan) {
    final c = plan._confirmation;
    _require(c['organ_id'] == organ.id && c['kind'] == kind, '确认已过期，请重新检查');
    // app_library_install repeats preflight and compares every confirmation field.
    return _write('install', plan.inventory, plan.package.slot,
        {'item_id': plan.package.id, 'confirmation': c}, plan.package.version);
  }

  Future<DeploymentResult> control(BoardInventory board, String slot,
      {required bool start}) {
    _require(
        board.blocked == null &&
            board.versions.containsKey(slot) &&
            (start ? board.active == null : board.active == slot),
        '运行状态已变化，请刷新');
    return _write(
        start ? 'start' : 'stop',
        board,
        slot,
        {
          'app': slot,
          'operation': start ? 'start' : 'stop',
          'boot_id': board.boot,
          'generation': board.generation
        },
        null);
  }

  /// A lost reply is never retried. Read back even after a transport error,
  /// distinguishing "state observed" from a successful write with a receipt.
  Future<DeploymentResult> _write(String op, BoardInventory before, String slot,
      Map<String, dynamic> args, int? version) {
    _require(identical(before._owner, this) && !before._used, '目标或状态已变化，请重新检查');
    before._used = true;
    return _writeAndRead(op, before, slot, args, version);
  }

  Future<DeploymentResult> _writeAndRead(String op, BoardInventory before,
      String slot, Map<String, dynamic> args, int? version) async {
    bool applied = false;
    try {
      final result = await _board(
          op == 'install' ? 'app_library_install' : 'board_app', args);
      final evidence = result['execution'];
      applied = result['result'] == 'applied' &&
          (result['organ_id'] ?? organ.id) == organ.id &&
          (op != 'install' || result['app'] == slot) &&
          (result['boot_id'] ?? before.boot) == before.boot &&
          evidence is Map &&
          evidence['stage'] == 'applied' &&
          evidence['organ_id'] == organ.id &&
          evidence['operation'] == 'app.' + op;
    } on Exception {/* read back below */}
    BoardInventory? next;
    try {
      next = await report();
    } on Exception {/* unknown target or disconnected */}
    final observed = next != null &&
        next.boot == before.boot &&
        next.blocked == null &&
        switch (op) {
          'install' =>
            next.versions.containsKey(slot) && next.versions[slot] == version,
          'start' => next.active == slot,
          _ => next.active == null,
        };
    final verb = switch (op) { 'install' => '安装', 'start' => '启动', _ => '停止' };
    final label = slotTitle(slot);
    final message = applied && observed
        ? '$label 已$verb · 板端已回读'
        : !applied && observed
            ? '未确认$verb回执，已读到目标状态。请勿重复操作'
            : applied &&
                    op == 'install' &&
                    next != null &&
                    next.boot == before.boot &&
                    next.versions.containsKey(slot) &&
                    next.versions[slot] == null
                ? '已收到安装回执，设备未回报版本号'
                : '未确认$verb结果，请先刷新板端状态。没有自动重试';
    return (verified: applied && observed, message: message, board: next);
  }
}
