import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:crypto/crypto.dart';
import 'package:http/http.dart' as http;
import 'package:http/io_client.dart';

import '../brain/brain_mcp.dart';
import 'controls_labels.dart';

class SpinalSnapshot {
  const SpinalSnapshot({
    this.port = 0,
    this.profile = '',
    this.localHostId = 'spinal-cord',
    this.organs = const [],
    this.hosts = const [],
    this.links = const [],
    this.officialApps = const [],
    this.personalApps = const [],
    this.memoryCount,
    this.storageBytes,
    this.backupCount,
    this.historyMode,
  });

  final int port;
  final String localHostId, profile;
  final List<SpinalOrgan> organs;
  final List<SpinalHost> hosts;
  final List<SpinalLink> links;

  /// These are source projects. The service does not imply installation.
  final List<SpinalProject> officialApps, personalApps;
  final int? memoryCount, storageBytes, backupCount;
  final String? historyMode;
  int get readyCount => organs.where((o) => o.ready).length;
}

class SpinalProject {
  const SpinalProject({required this.id, required this.name});
  final String id, name;
}

class SpinalOrgan {
  const SpinalOrgan({
    this.id = '',
    this.name = '',
    this.kind = '',
    this.state = 'offline',
    this.protocol = '',
    this.hostId = '',
    this.role = '',
    this.version,
    this.capabilities = const [],
    this.availableCapabilities = const [],
    this.schemas = const {},
  });

  /// Opaque graph identifiers. Only the organ: namespace is stripped.
  final String id, hostId;
  final String name, kind, state, protocol, role;
  final String? version;
  final List<String> capabilities, availableCapabilities;
  final Map<String, Map> schemas;

  /// At least one connection is ready. Individual capabilities may be offline.
  bool get ready => state == 'ready';

  /// The cloud Watcher presents a board adapter rather than a USB device.
  String? get boardKind {
    if (kind == 'adapter' && availableCapabilities.contains('board.app@1')) {
      return 'watcher';
    }
    return const {'lcd147', 'ee05', 'watcher', 'xiao-cam', 'sticky'}
            .contains(kind)
        ? kind
        : null;
  }

  /// Native MCP tools do not advertise adapter schemas. Use the same
  /// restrictions for the inspector, Pi suggestions and the final transport.
  List<String> get nativeTools => [
        if (kind == 'lcd147') ...['lcd147_imu', 'lcd147_display'],
        if (kind == 'ee05') ...['ee05_status', 'ee05_display'],
        if (kind == 'sticky') 'sticky_status',
        if (const {'xiao-cam', 'mac-camera', 'recamera'}.contains(kind) &&
            !capabilities.contains('camera.capture@1'))
          'camera_snapshot',
        if (kind == 'recamera') 'recamera_inference',
      ];
}

class SpinalHost {
  const SpinalHost({this.id = '', this.name = '', this.state = 'configured'});
  final String id, name, state;
}

class SpinalLink {
  const SpinalLink({
    this.from = '',
    this.to = '',
    this.protocol = '',
    this.state = '',
  });
  final String from, to, protocol, state;
}

class SpinalActivity {
  const SpinalActivity({
    this.id = '',
    this.organId = '',
    this.label = '',
    this.failed = false,
  });
  final String id, organId, label;
  final bool failed;
}

typedef _Registration = ({String profile, int port});
typedef _Json = Map<String, dynamic>;

class _Unavailable implements Exception {
  const _Unavailable(this.message);
  final String message;
}

String _settingsRoot() {
  if (!Platform.isMacOS) throw const _Unavailable('本机地图当前支持 macOS');
  final env = Platform.environment;
  if (env.containsKey('SPINAL_PROFILE_DIR')) return env['SPINAL_PROFILE_DIR']!;
  final home = env['HOME'];
  if (home == null || home.isEmpty) throw const _Unavailable('找不到本机用户目录');
  return '$home/Library/Application Support/Spinal Cord';
}

/// Read only the two small registration files. No fallback port, discovery,
/// credentials or access to the contents of the user's notes and projects.
Future<_Registration> _registration(String root) async {
  if (!root.startsWith('/')) {
    throw const _Unavailable('请为机体指定绝对目录');
  }
  final dir = '$root/hippocampus';
  if (await FileSystemEntity.type('$dir/pending-activation',
          followLinks: false) !=
      FileSystemEntityType.notFound) {
    throw const _Unavailable('恢复的机体尚未激活，请先用安装器重新登记本机脊髓');
  }
  Future<_Json> read(String name) async {
    final file = File('$dir/$name.json');
    if (await FileSystemEntity.type(file.path, followLinks: false) !=
            FileSystemEntityType.file ||
        await file.length() > 4096) {
      throw const _Unavailable('未找到有效的本机登记，可在这里启动脊髓');
    }
    return jsonDecode(await file.readAsString()) as _Json;
  }

  final identity = await read('identity');
  final mcp = await read('mcp');
  final profile = identity['profile_id'];
  final port = mcp['port'];
  if (identity['version'] != 1 ||
      identity['settings'] != 'roles.json' ||
      profile is! String ||
      !RegExp(r'^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$')
          .hasMatch(profile) ||
      mcp['profile_id'] != profile ||
      port is! int ||
      port < 1 ||
      port > 65535 ||
      mcp['endpoint'] != 'http://127.0.0.1:$port/mcp') {
    throw const _Unavailable('机体登记不匹配，请重新登记本机脊髓');
  }
  return (profile: profile, port: port);
}

/// Local profile-bound client. Reuse the mobile MCP transport and a single
/// infrastructure session, so polling won't register a new agent on the map.
class LocalSpinal {
  LocalSpinal(
      {this.profileDirectory,
      this.timeout = const Duration(seconds: 8),
      this.toolTimeout = const Duration(seconds: 100)});
  final String? profileDirectory;
  final Duration timeout, toolTimeout;

  /// Scope App startup to the exact registration the user chose. Changing
  /// directory, identity or port, or a pending restore, needs a new choice.
  Future<String?> servicePreference({SpinalSnapshot? expected}) async {
    try {
      final root = profileDirectory ?? _settingsRoot();
      final record = await _registration(root).timeout(timeout);
      if (expected != null &&
          (record.profile != expected.profile || record.port != expected.port))
        return null;
      return 'mac.service.' +
          sha256
              .convert(
                  utf8.encode(jsonEncode([root, record.profile, record.port])))
              .toString();
    } on Exception {
      return null;
    }
  }

  BrainMcp? _client;
  _Registration? _active;
  int? _sequence;
  Set<String> _known = {};
  bool _closed = false;
  Future<void> _tail = Future.value();

  Future<SpinalSnapshot> snapshot() => _verified((mcp, status) async {
        final organs = await mcp.call('list_organs');
        final caps = await mcp.call('list_capabilities');
        final overview = await mcp.call('hippocampus_overview');
        final projects = await mcp.call('app_project_list');
        final result =
            _snapshot(mcp.uri.port, status, organs, caps, overview, projects);
        _known = result.organs.map((o) => o.id).toSet();
        final recent = _rows(organs['events']);
        _sequence ??= recent.isEmpty ? 0 : recent.last['id'] as int?;
        return result;
      });

  /// Only typed controls call this boundary. Re-open the selected profile and
  /// recheck the organ before dispatch. Never retry an ambiguous device write.
  Future<Map> tool(
      SpinalSnapshot snapshot, String tool, Map<String, dynamic> args,
      {SpinalOrgan? organ}) async {
    // A queued caller can mutate deeply nested maps (including confirmation)
    // while we await a previous operation. Pin the exact JSON we validate.
    try {
      args = jsonDecode(jsonEncode(args)) as Map<String, dynamic>;
    } on JsonUnsupportedObjectError {
      throw const FormatException('操作参数无效，请重新选择');
    }
    validateTool(tool, args, organ);
    if (snapshot.port == 0 ||
        snapshot.profile.isEmpty ||
        (organ != null &&
            !snapshot.organs.any((o) =>
                o.id == organ.id &&
                o.kind == organ.kind &&
                o.hostId == organ.hostId &&
                o.ready))) {
      throw const FormatException('请选择已连接的器官');
    }
    return _verified((mcp, status) async {
      if (organ != null) {
        final topology = await mcp.call('list_organs');
        final caps = await mcp.call('list_capabilities');
        final current = _snapshot(mcp.uri.port, status, topology, caps,
                const {}, const {'official': [], 'personal': []})
            .organs
            .where((o) => o.id == organ.id && o.kind == organ.kind && o.ready)
            .firstOrNull;
        if (current == null || current.hostId != organ.hostId) {
          throw const _Unavailable('器官或能力已变化，请刷新后重新核对');
        }
        try {
          validateTool(tool, args, current);
        } on FormatException {
          throw const _Unavailable('器官或能力已变化，请刷新后重新核对');
        }
      }
      final reply =
          await mcp.rpc('tools/call', {'name': tool, 'arguments': args});
      if (reply['isError'] == true) {
        final reason = reply['content'].toString();
        if (tool == 'ee05_ink_plan') {
          final legacy =
              RegExp(r'需要支持认主回读的网关和固件（当前 ([0-9]+[.][0-9]+[.][0-9]+)）')
                  .firstMatch(reason);
          if (legacy != null)
            throw _Unavailable('EE05 ' +
                legacy[1]! +
                ' 未回报主人身份。请通过 USB 直连，核对基座是否支持认主（如 0.5.36 或 0.5.36-rc1）。');
          if (reason.contains('Unknown tool') || reason.contains('not found')) {
            throw const _Unavailable('请先更新正在运行的本机脊髓，再读取 EE05。');
          }
        }
        const allowed = [
          '需要支持认主回读的网关和固件',
          '设备已有旧版发布者授权',
          '设备或画稿已变化',
          '童锁已开启',
          '认主代次已用尽',
          '未确认操作回执',
          '板端未确认 App 清单',
          '未授权',
          '设备不匹配',
          '无法确认',
          '版本不匹配',
          '已安装',
          '未通过验签',
          '已撤销',
          '签名无效',
          '请检查连接',
          '占用',
          '繁忙',
          '未就绪'
        ];
        final brief = allowed.where(reason.contains).firstOrNull;
        throw _Unavailable(
            brief == null ? '脊髓未确认操作，请核对连接和设备状态' : '脊髓返回「$brief」，请核对设备状态');
      }
      final first = _rows(reply['content']).firstOrNull;
      if (tool == 'camera_snapshot' &&
          first?['type'] == 'image' &&
          first?['data'] is String) {
        return {'image_base64': first!['data'], 'mime_type': first['mimeType']};
      }
      final value =
          reply['structuredContent'] ?? jsonDecode(first?['text'] ?? 'null');
      if (value is! Map ||
          (organ != null &&
              value['organ_id'] != null &&
              _id(value['organ_id']) != organ.id)) {
        throw const _Unavailable('回执与请求不一致，请核对设备状态');
      }
      return value;
    },
        expected: snapshot,
        limit: tool == 'ee05_ink_install'
            ? const Duration(seconds: 170)
            : toolTimeout);
  }

  /// Poll only the new, attributable activity since the first snapshot.
  Future<List<SpinalActivity>> activity() => _verified((mcp, _) async {
        if (_known.isEmpty) return const <SpinalActivity>[];
        final raw = await _get(mcp, '/nervous-system/activity', activity: true);
        final data = jsonDecode(utf8.decode(raw)) as _Json;
        final current = data['sequence'] as int;
        final previous = _sequence;
        _sequence = current;
        if (previous == null || current <= previous) {
          return const <SpinalActivity>[];
        }
        return [
          for (final event in _rows(data['events']))
            if (event['id'] is int &&
                event['id'] > previous &&
                event['id'] <= current)
              if (_activity(event, _known) case final item?) item,
        ];
      });

  /// Explicit user action only. This MCP tool renders a virtual panel.
  Future<Uint8List> firstSignal({String mood = 'love'}) =>
      _verified((mcp, _) async {
        if (!const {'happy', 'love', 'sleep'}.contains(mood)) {
          throw const _Unavailable('请选择开心、爱心或睡觉');
        }
        final result = await mcp.call('first_signal', {'mood': mood});
        final path = '/first-signal/$mood.png';
        if (result['verified'] != true ||
            result['simulated'] != true ||
            result['width'] != 320 ||
            result['height'] != 172 ||
            result['mood'] != mood ||
            result['image_url'] != 'http://127.0.0.1:${mcp.uri.port}$path') {
          throw const _Unavailable('虚拟屏幕未通过验证');
        }
        final png = await _get(mcp, path);
        if (png.length < 24 ||
            base64Encode(png.sublist(0, 8)) != 'iVBORw0KGgo=' ||
            ByteData.sublistView(png).getUint32(16) != 320 ||
            ByteData.sublistView(png).getUint32(20) != 172 ||
            sha256.convert(png).toString() != result['sha256']) {
          throw const _Unavailable('虚拟屏幕图像校验失败');
        }
        return png;
      });

  /// Serialize the background poll and interactive actions on one MCP session.
  Future<T> _verified<T>(Future<T> Function(BrainMcp, Map) action,
      {Duration? limit, SpinalSnapshot? expected}) {
    final result = _tail.then((_) async {
      if (_closed) throw const FormatException('本机连接已关闭');
      try {
        // Timing out while reading a slow profile must not let a late result
        // open a session after the UI has already retried or disconnected.
        final registration =
            await _registration(profileDirectory ?? _settingsRoot())
                .timeout(timeout);
        if (expected != null &&
            (expected.port != registration.port ||
                expected.profile != registration.profile)) {
          throw const _Unavailable('机体已切换，请刷新后重新选择');
        }
        return await _run(registration, action).timeout(limit ?? timeout);
      } catch (error) {
        _disconnect();
        throw FormatException(switch (error) {
          _Unavailable() => error.message,
          TimeoutException() =>
            expected != null ? '未收到回执，请先核对设备状态' : '本机脊髓响应超时，请稍后重试',
          FileSystemException() => '无法读取机体登记，请检查本机安装',
          _ => '无法连接或验证本机脊髓，请检查 MCP 是否正在运行',
        });
      }
    });
    _tail = result.then<void>((_) {}, onError: (Object _) {});
    return result;
  }

  Future<T> _run<T>(_Registration registration,
      Future<T> Function(BrainMcp, Map) action) async {
    if (_closed) throw const _Unavailable('本机连接已关闭');
    if (_active != registration) {
      _disconnect();
      _active = registration;
    }
    final mcp = _client ??= BrainMcp(
      'http://127.0.0.1:${registration.port}/mcp',
      responseTimeout: const Duration(seconds: 165),
      responseLimit: 8 * 1024 * 1024,
      transport: IOClient(HttpClient()
        ..connectionTimeout = timeout
        ..findProxy = (_) => 'DIRECT'),
    );
    if (!mcp.headers.containsKey('MCP-Session-Id')) {
      mcp.headers['X-Spinal-Client-Role'] = 'infrastructure';
      await mcp.rpc('initialize', {
        'protocolVersion': '2025-11-25',
        'capabilities': {},
        'clientInfo': {'name': 'spinal-desktop', 'version': '1'},
      });
      if ((mcp.headers['MCP-Session-Id'] ?? '').isEmpty) {
        throw const _Unavailable('本机脊髓未建立会话');
      }
      await mcp.rpc('notifications/initialized', {});
    }
    final status = await mcp.call('hippocampus_status');
    if (status['profile_id'] != registration.profile ||
        status['port'] is! int ||
        status['port'] != registration.port ||
        status['mcp_enabled'] != true) {
      throw const _Unavailable('本机服务与当前机体不匹配，已停止连接');
    }
    return action(mcp, status);
  }

  Future<Uint8List> _get(BrainMcp mcp, String path,
      {bool activity = false}) async {
    final request = http.Request('GET', mcp.uri.replace(path: path))
      ..followRedirects = false;
    if (activity) request.headers['X-Spinal-Activity'] = '1';
    final response = await mcp.client.send(request);
    if (response.statusCode != 200) throw const _Unavailable('本机响应不可用');
    final bytes = BytesBuilder(copy: false);
    await for (final chunk in response.stream) {
      if (bytes.length + chunk.length > 256 * 1024) {
        throw const _Unavailable('本机响应超出大小限制');
      }
      bytes.add(chunk);
    }
    return bytes.takeBytes();
  }

  void _disconnect() {
    _client?.client.close();
    _client = null;
    _active = null;
    _sequence = null;
    _known = {};
  }

  Future<void> close() async {
    _closed = true;
    final previous = _client;
    _client = null;
    await previous?.close();
  }
}

Iterable<_Json> _rows(Object? value) =>
    value is List ? value.whereType<_Json>() : const <_Json>[];

String _id(Object? value) => value is String && value.startsWith('organ:')
    ? value.substring(6)
    : value is String
        ? value
        : '';

/// Keep human-readable labels, not connection strings, addresses or paths.
String _label(Object? value, [String fallback = '']) {
  if (value is! String ||
      value.trim().isEmpty ||
      value.length > 96 ||
      RegExp(r'[\x00-\x1f/\\:@]|\b(?:\d{1,3}\.){3}\d{1,3}\b').hasMatch(value)) {
    return fallback;
  }
  return value.trim();
}

SpinalSnapshot _snapshot(
    int port, Map status, Map data, Map caps, Map overview, Map projects) {
  if (data['devices'] is! List ||
      caps['organs'] is! List ||
      projects['official'] is! List ||
      projects['personal'] is! List) {
    throw const _Unavailable('脊髓返回的清单不完整，请刷新后重试');
  }
  final profiles = {
    for (final p in _rows(data['organ_profiles'])) _id(p['organ_id']): p
  };
  final devices = {
    for (final d in _rows(data['devices']))
      if (d['binding_state'] != 'unbound' &&
          (d['organ_id'] != null ||
              (d['identity'] as String? ?? '').startsWith('organ:')))
        _id(d['organ_id'] ?? d['identity']): d,
  };
  final adapters = {
    for (final a in _rows(caps['organs'])) _id(a['organ_id']): a
  };
  final gateways = {
    for (final g in _rows(data['gateway_organs'])) _id(g['organ_id']): g
  };
  final topology = data['topology'] as Map? ?? const {};
  final local = topology['local_host']?['id'] as String? ?? 'spinal-cord';
  final links = [
    for (final link in _rows(topology['links']))
      SpinalLink(
          from: _id(link['from']),
          to: _id(link['to']),
          protocol: _label(link['protocol']),
          state: _label(link['state'])),
  ];
  final hosts = [
    for (final h in _rows(topology['hosts']))
      if (h['id'] != local)
        SpinalHost(
            id: _id(h['id']),
            name: _label(h['name'], '神经节'),
            state: links.any((l) => l.to == h['id'] && l.state == 'verified')
                ? 'verified'
                : _label(h['state'], 'configured')),
  ];
  final parent = {
    for (final c in _rows(topology['components'])) c['id']: _id(c['parent']),
  };

  SpinalOrgan organ(String id) {
    final p = profiles[id], d = devices[id], a = adapters[id], g = gateways[id];
    final linksTo = links.where((l) => l.to == id);
    final via = linksTo.where((l) => l.state == 'verified').firstOrNull ??
        linksTo.firstOrNull;
    final parentId = parent[via?.from] ?? via?.from;
    final state = [
      d?['state'],
      a?['state'],
      g?['state'],
      if (d == null && a == null && g == null)
        for (final c in _rows(p?['connections'])) c['state'],
    ].whereType<String>();
    final kind =
        _label(d?['kind'] ?? p?['kind'], g != null ? 'gateway' : 'adapter');
    final features = _label(p?['device_features'] ?? d?['capabilities'])
        .split('·')
        .map((s) => s.trim())
        .where((s) => s.isNotEmpty);
    final specs = _rows(a?['capabilities'] ?? p?['capabilities']);
    final all = {...features}, available = <String>{};
    if (d?['state'] == 'ready') available.addAll(features);
    for (final spec in specs) {
      final name = spec['id'];
      if (name is! String) continue;
      all.add(name);
      if ((a == null || a['state'] == 'ready') && spec['available'] == true) {
        available.add(name);
      }
    }
    final version = _label(
        d?['firmware_version'] ?? d?['version'] ?? p?['firmware_version']);
    return SpinalOrgan(
      id: id,
      name: _label(d?['name'] ?? a?['name'] ?? g?['label'], kind),
      kind: kind,
      role: _label(d?['role']),
      version: version.isEmpty ? null : version,
      hostId: _id(g?['host_id'] ?? parentId ?? a?['host_node']),
      state: state.contains('ready') ? 'ready' : state.firstOrNull ?? 'offline',
      protocol: via?.protocol ?? _label(d?['transport'] ?? a?['transport']),
      capabilities: all.toList(),
      availableCapabilities: available.toList(),
      schemas: {
        for (final spec in specs)
          if (available.contains(spec['id']) &&
              (spec['input'] ?? spec['inputSchema']) is Map)
            spec['id']: spec['input'] ?? spec['inputSchema']
      },
    );
  }

  List<SpinalProject> projectList(String source) => [
        for (final app in _rows(projects[source]))
          if (app['id'] is String)
            SpinalProject(id: app['id'], name: _label(app['name'], '应用')),
      ];
  final backups = overview['backups'];
  return SpinalSnapshot(
    port: port,
    profile: status['profile_id'],
    localHostId: local,
    hosts: hosts,
    links: links,
    organs: [
      for (final id in {
        ...profiles.keys,
        ...devices.keys,
        ...adapters.keys,
        ...gateways.keys
      })
        if (id.isNotEmpty) organ(id),
    ],
    memoryCount: overview['memory_entries'],
    storageBytes: overview['total_bytes'],
    backupCount:
        backups == null ? null : backups['portable'] + backups['encrypted'],
    historyMode: overview['history']?['mode'] ?? status['history_mode'],
    officialApps: projectList('official'),
    personalApps: projectList('personal'),
  );
}

/// The wire messages also contain request IDs, endpoints and arbitrary text.
/// Project only a known node, the event sequence and a fixed action label.
SpinalActivity? _activity(_Json event, Set<String> known) {
  final label = event['label'], message = event['message'];
  if (message is! String ||
      !const {'↓ MCP', '↑ MCP', '↓ Capability', '↑ Capability'}
          .contains(label)) {
    return null;
  }
  final fields = message.split(' · ');
  if (fields.length < 2) return null;
  final routed = event['route']?['organ_id'];
  final id = _id(routed ?? fields[1].split(' ').first);
  if (!known.contains(id)) return null;
  final reply = label.startsWith('↑');
  final capability = label.endsWith('Capability');
  final failed = reply &&
      (capability
          ? !const {'已完成', '已提交'}.contains(fields.last)
          : RegExp(r'失败|错误|未返回|异常|超时').hasMatch(message));
  final action = switch (fields.last) {
    _ when failed => '调用失败',
    _ when reply => '收到回报',
    'camera.capture@1' => '请求取图',
    'audio.record@1' => '请求录音',
    'audio.play@1' => '播放声音',
    'speech.synthesize@1' => '合成语音',
    'speech.transcribe@1' => '转写语音',
    'display.image@1' || 'display.patch@1' => '发送图像',
    'watcher.status@1' => '读取状态',
    _ when capability => '调用能力',
    _ when message.contains('取图') => '请求取图',
    _ when message.contains('录音') => '请求录音',
    _ when message.contains('下发图片') => '发送图像',
    _ when message.contains('status') => '读取状态',
    _ => '发送请求',
  };
  return SpinalActivity(
      id: event['id'].toString(),
      organId: id,
      label: '${reply ? '↑' : '↓'} $action',
      failed: failed);
}

void validateTool(String name, Map<String, dynamic> args, SpinalOrgan? organ) {
  bool fields(List<String> required, [List<String> optional = const []]) =>
      required.every((key) => args[key] != null) &&
      args.keys
          .every((key) => required.contains(key) || optional.contains(key));
  bool id(String key) =>
      args[key] is String &&
      RegExp(r'^[a-z0-9][a-z0-9_-]{0,63}$').hasMatch(args[key]);
  bool uint(String key) =>
      args[key] is int && args[key] >= 0 && args[key] <= 0xffffffff;

  bool allowed() {
    if (organ == null) {
      return switch (name) {
        'app_library_list' || 'app_release_sources' => args.isEmpty,
        'app_library_import' => fields(['bundle']) && args['bundle'] is Map,
        'app_release_list' => fields(['source_id']) && id('source_id'),
        'app_library_fetch' => fields(
                ['source_id', 'item_id', 'expected_release'],
                ['expected_sha256']) &&
            id('source_id') &&
            id('item_id') &&
            uint('expected_release') &&
            (!args.containsKey('expected_sha256') ||
                args['expected_sha256'] is String &&
                    RegExp(r'^[a-f0-9]{64}$')
                        .hasMatch(args['expected_sha256'])),
        _ => false
      };
    }
    if (!organ.ready || organ.id.isEmpty || args['organ_id'] != organ.id) {
      return false;
    }
    if (name == 'invoke_capability') {
      final capability = args['capability'];
      return fields(['organ_id', 'capability', 'arguments']) &&
          args['arguments'] is Map &&
          controlLabels.containsKey(capability) &&
          organ.availableCapabilities.contains(capability) &&
          organ.schemas.containsKey(capability);
    }
    if (name == 'capability_job') {
      return fields(['organ_id', 'job_id']) &&
          args['job_id'] is String &&
          RegExp(r'^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$')
              .hasMatch(args['job_id']);
    }
    if (organ.nativeTools.contains(name)) {
      return switch (name) {
        'camera_snapshot' ||
        'lcd147_imu' =>
          fields(['organ_id', 'max_age_ms']) &&
              args['max_age_ms'] == 0 &&
              uint('max_age_ms'),
        'lcd147_display' ||
        'ee05_display' =>
          fields(['organ_id', 'image_base64']) &&
              args['image_base64'] is String &&
              args['image_base64'].isNotEmpty,
        'ee05_status' => fields(['organ_id'], ['expected_ticket']) &&
            (!args.containsKey('expected_ticket') ||
                uint('expected_ticket') && args['expected_ticket'] > 0),
        'sticky_status' || 'recamera_inference' => fields(['organ_id']),
        _ => false
      };
    }
    final kind = organ.boardKind;
    if (kind == null) return false;
    final confirmation = args['confirmation'];
    return switch (name) {
      'ee05_ink_firmware' => organ.kind == 'ee05' &&
          (args['action'] == 'status' && fields(['organ_id', 'action']) ||
              const {'check', 'apply'}.contains(args['action']) &&
                  fields([
                    'organ_id',
                    'action',
                    'hardware_id',
                    'current',
                    if (args['action'] == 'apply') 'version'
                  ]) &&
                  args['hardware_id'] is String &&
                  RegExp(r'^[a-f0-9]{12}$').hasMatch(args['hardware_id']) &&
                  args['current'] is String &&
                  (args['action'] == 'check' || args['version'] is String)),
      'ee05_ink_plan' => organ.kind == 'ee05' && fields(['organ_id']),
      'ee05_ink_install' => organ.kind == 'ee05' &&
          fields(['organ_id', 'item_id', 'confirmation']) &&
          id('item_id') &&
          confirmation is Map &&
          confirmation['plan'] is Map &&
          confirmation['plan']['organ_id'] == organ.id &&
          confirmation['item_id'] == args['item_id'] &&
          const {'calendar', 'today'}.contains(confirmation['slot']) &&
          const {'owner', 'bind', 'guest'}.contains(confirmation['mode']) &&
          confirmation['run'] == true,
      'board_app_report' => fields(['organ_id']),
      'app_library_check' => fields(['organ_id', 'item_id']) && id('item_id'),
      'app_library_install' =>
        fields(['organ_id', 'item_id', 'confirmation']) &&
            id('item_id') &&
            confirmation is Map &&
            confirmation['kind'] == kind &&
            confirmation['item_id'] == args['item_id'] &&
            confirmation['organ_id'] == organ.id,
      'board_app' =>
        fields(['organ_id', 'operation', 'app', 'boot_id', 'generation']) &&
            const ['start', 'stop'].contains(args['operation']) &&
            id('app') &&
            uint('generation') &&
            uint('boot_id'),
      _ => false
    };
  }

  if (!allowed()) throw const FormatException('操作或目标不匹配，请重新选择');
}
