import 'dart:convert';
// ignore: deprecated_member_use
import 'package:flutter/cupertino.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../compiler/ee05_compiler.dart';
import '../compiler/lcd147_compiler.dart';
import '../map/sky.dart';
import '../models/ink_agent.dart';
import 'controls.dart';
import 'deployment_protocol.dart';
import 'local_spinal.dart';
import 'pi_drawing.dart';
import 'pi_runtime.dart';
import 'pi_settings.dart';

/// One model turn, one alias table. Never use model output as an MCP address,
/// file name, device identifier, package identifier or approval.
class PiDirectory {
  final targets = <String, SpinalOrgan>{};
  final packages = <String, ({String kind, BoardRelease item})>{};
  static String _kind(SpinalOrgan o) => switch (o.kind) {
        'ee05' ||
        'lcd147' ||
        'sticky' ||
        'watcher' ||
        'xiao-cam' ||
        'mac-camera' ||
        'recamera' =>
          o.kind,
        _ => o.capabilities.contains('board.app@1') ? 'watcher' : 'adapter'
      };
  PiDirectory(SpinalSnapshot? snapshot, List rows) {
    for (final organ in snapshot?.organs ?? const <SpinalOrgan>[]) {
      if (!organ.ready ||
          (controlActions(organ).isEmpty && !supportsDeployment(organ)))
        continue;
      targets[_kind(organ) + '-' + (targets.length + 1).toString()] = organ;
    }
    for (final row in rows.whereType<Map>()) {
      if (row['trust_state'] == 'unsigned' ||
          !targets.values
              .any((o) => supportsDeployment(o) && _kind(o) == row['kind']))
        continue;
      try {
        final pkg = BoardRelease.parse(row);
        packages['pkg' + (packages.length + 1).toString()] =
            (kind: row['kind'] as String, item: pkg);
      } on DeploymentError {
        continue;
      }
    }
  }

  // Descriptions, examples and defaults can contain user data.
  static Map _schema(Map? raw) {
    final props = raw?['properties'];
    if (props is! Map) return {};
    final fields = <String, dynamic>{};
    for (final k in const [
      'text',
      'prompt',
      'seed',
      'built_in',
      'enabled',
      'sync_light',
      'probe_capacity',
      'duration_ms',
      'percent',
      'red',
      'green',
      'blue'
    ]) {
      final v = props[k];
      if (v is Map &&
          const {'string', 'boolean', 'number', 'integer'}
              .contains(v['type'])) {
        fields[k] = {
          'type': v['type'],
          for (final limit in ['minimum', 'maximum'])
            if (v[limit] is num) limit: v[limit]
        };
      }
    }
    return {
      'properties': fields,
      'required': [
        if (raw?['required'] is List)
          for (final key in raw!['required'])
            if (fields.containsKey(key)) key
      ]
    };
  }

  String context(bool lcd) {
    final value = jsonEncode({
      'self': {
        'development': [lcd ? 'lcd147.rgb565' : 'ee05.ink']
      },
      'ids': targets.keys.toList(),
      'capabilities': [
        for (final t in targets.entries)
          for (final c in controlActions(t.value))
            {
              'organ_id': t.key,
              'capability': c,
              'schema': _schema(t.value.schemas[c])
            }
      ],
      'apps': [
        for (final e in packages.entries)
          {
            'id': e.key,
            'kind': e.value.kind,
            'release': e.value.item.version,
            if (slotTitle(e.value.item.slot) != e.value.item.slot)
              'app': e.value.item.slot
          }
      ],
      'installed': []
    });
    if (value.length > 48000) throw const FormatException('能力目录过大，请缩小接入范围');
    return value;
  }

  (SpinalOrgan, Map) resolve(Map task) {
    final o = targets[task['organ_id']];
    if (o == null) throw const FormatException('未找到匹配的可用器官');
    if (task['action'] == 'invoke' &&
        controlActions(o).contains(task['capability']) &&
        task['arguments'] is Map) {
      final fields =
          _schema(o.schemas[task['capability']])['properties'] as Map?;
      final args = task['arguments'] as Map;
      return (
        o,
        {
          'action': 'invoke',
          'organ_id': o.id,
          'capability': task['capability'],
          'arguments': {
            for (final key in fields?.keys ?? const [])
              if (args[key] is bool || args[key] is num || args[key] is String)
                key: args[key]
          }
        }
      );
    }
    if (task['action'] == 'install' && supportsDeployment(o)) {
      final pkg = packages[task['item_id']];
      if (pkg != null && pkg.kind == _kind(o))
        return (
          o,
          {'action': 'install', 'organ_id': o.id, 'item_id': pkg.item.id}
        );
    }
    throw const FormatException('当前器官不支持这项操作，请在地图中重新选择');
  }
}

/// In-memory only. Reset when leaving this profile, including on disconnect.
class PiSession {
  final drafts = <bool, String>{};
  bool lcd = false;
  String? answer;
  String prompt = '';
}

class PiPanel extends StatefulWidget {
  const PiPanel(
      {super.key,
      required this.session,
      required this.client,
      required this.snapshot,
      required this.accent,
      required this.onPlan,
      this.deploymentBuilder,
      this.locked = false,
      this.createAgent = InkAgent.new});
  final LocalSpinal client;
  final SpinalSnapshot? snapshot;
  final Color accent;
  final void Function(SpinalOrgan, Map) onPlan;
  final InkAgent Function() createAgent;
  final PiSession session;
  final PiDeploymentBuilder? deploymentBuilder;
  final bool locked;
  @override
  State<PiPanel> createState() => _PiPanelState();
}

class _PiPanelState extends State<PiPanel> {
  PiSession get session => widget.session;
  late final prompt = TextEditingController(text: session.prompt);
  final source = TextEditingController();
  InkAgent? agent;
  String profile = 'zai-coding-cn', model = inkProviders['zai-coding-cn']!.$2;
  bool linked = false, settings = false, loading = true, busy = false;
  bool editing = false;
  int turn = 0;
  bool get frozen => busy || widget.locked;
  String get sample => lcd ? LcdPanel.sample : InkProgram.example;
  String? status;
  PiDirectory? inventory;
  Color get color => widget.accent;
  bool get lcd => session.lcd;
  @override
  void initState() {
    super.initState();
    load();
  }

  Future<void> load() async {
    try {
      final prefs = await SharedPreferences.getInstance();
      final current = prefs.getString('mac.pi.profile');
      if (current != null && inkProviders.containsKey(current)) {
        profile = current;
        model = prefs.getString('mac.pi.model') ?? inkProviders[current]!.$2;
      }
      final label = await PiRuntime.status(profile);
      linked = label != null && label.isNotEmpty;
      if (label != null && label.contains(' · '))
        model = label.split(' · ').last;
    } catch (_) {
      linked = false;
    }
    if (mounted) setState(() => loading = false);
  }

  Future<void> changed(String key, String name, bool connected) async {
    setState(() {
      profile = key;
      model = name;
      linked = connected;
      settings = false;
      status = connected ? '模型已连接' : '已移除本机凭据';
    });
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString('mac.pi.profile', key);
    await prefs.setString('mac.pi.model', name);
  }

  @override
  void didUpdateWidget(PiPanel old) {
    super.didUpdateWidget(old);
    final changed = old.session != session;
    if (changed || widget.locked && !old.locked && busy) {
      // Also invalidate an outstanding catalogue read or an uncooperative
      // model. Neither may replace a draft while a board write owns it.
      turn++;
      agent?.cancel();
      agent = null;
      busy = false;
      inventory = null;
      status = null;
    }
    if (changed) {
      prompt.text = session.prompt;
      source.clear();
      editing = false;
    }
  }

  @override
  void dispose() {
    agent?.cancel();
    prompt.dispose();
    source.dispose();
    super.dispose();
  }

  void startDraft() {
    if (frozen || session.drafts.containsKey(lcd)) return;
    setState(() {
      inventory = null;
      status = null;
      session.answer = null;
      session.drafts[lcd] = sample;
    });
  }

  void editDraft() {
    if (frozen) return;
    if (!editing) source.text = session.drafts[lcd]!;
    setState(() => editing = !editing);
  }

  Future<PiDirectory> directory() async {
    final snapshot = widget.snapshot;
    if (snapshot == null) return PiDirectory(null, []);
    try {
      final result = await widget.client.tool(snapshot, 'app_library_list', {});
      if (result['apps'] is List) return PiDirectory(snapshot, result['apps']);
    } on FormatException {
      // A profile without a library can still control devices. An install
      // proposal cannot resolve without a fresh library response.
    }
    return PiDirectory(snapshot, []);
  }

  Future<void> send({bool inventoryOnly = false, bool draw = false}) async {
    if (frozen || loading) return;
    final text = prompt.text.trim();
    if (!inventoryOnly && (!linked || text.isEmpty)) {
      setState(() {
        settings = !linked;
        status = linked ? '先写下想做的事' : null;
      });
      return;
    }
    final active = ++turn;
    bool current() => mounted && active == turn && !widget.locked;
    void progress(String value) {
      if (current()) setState(() => status = value);
    }

    setState(() {
      busy = true;
      inventory = null;
      status = '正在核对器官与本机库…';
      session.answer = null;
    });
    try {
      if (!draw) {
        final catalog = await directory();
        if (!current()) return;
        Map task = const {'action': 'inventory'};
        if (!inventoryOnly) {
          agent = widget.createAgent();
          task = parsePlan(await agent!.draw(
              profile, model, text, catalog.context(lcd), progress,
              brain: true));
          if (!current()) return;
          agent = null;
        }
        switch (task['action']) {
          case 'answer':
            session.answer = task['text'];
            status = null;
            return;
          case 'inventory':
            inventory = catalog;
            status = '可操作器官 ' +
                catalog.targets.length.toString() +
                ' · 匹配的本机包 ' +
                catalog.packages.length.toString();
            return;
          case 'invoke':
          case 'install':
            final (organ, plan) = catalog.resolve(task);
            widget.onPlan(organ, plan);
            session.answer = '已转到器官详情。请在目标器官上核对操作和回执。';
            return;
          case 'develop':
            break;
          default:
            throw const FormatException('请在目标器官的应用槽位操作');
        }
      }
      final draft = session.drafts[lcd] ?? sample;
      if (draft.length > 8192) throw const FormatException('源码超过 8192 字符');
      agent = widget.createAgent();
      final next =
          await agent!.draw(profile, model, text, draft, progress, lcd: lcd);
      if (!current()) return;
      session.drafts[lcd] = next;
      editing = false;
      status = null;
    } on FormatException catch (e) {
      if (current()) status = e.message;
    } catch (_) {
      if (current()) status = '未能完成任务，请检查模型设置和本机连接';
    } finally {
      if (current()) {
        agent = null;
        setState(() => busy = false);
      }
    }
  }

  void open(SpinalOrgan organ) {
    try {
      widget.onPlan(organ, {'action': 'open'});
    } on FormatException catch (e) {
      setState(() {
        inventory = null;
        status = e.message;
      });
    }
  }

  Widget line(String s, {bool bright = false}) => Padding(
      padding: const EdgeInsets.symmetric(vertical: 5),
      child: Text(s,
          style: TextStyle(
              fontSize: 13, height: 1.48, color: bright ? paper : mist)));
  Widget action(String title, VoidCallback? tap) => CupertinoButton(
      padding: const EdgeInsets.symmetric(horizontal: 5, vertical: 7),
      onPressed: widget.locked ? null : tap,
      child: Text(title,
          style: TextStyle(
              fontSize: 13.5,
              color: tap == null ? mist : color,
              fontWeight: FontWeight.w600)));
  @override
  Widget build(BuildContext context) {
    if (loading) return const CupertinoActivityIndicator();
    if (settings)
      return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        action('返回 Pi', () => setState(() => settings = false)),
        PiSettings(
            accent: color, profile: profile, model: model, onChanged: changed)
      ]);
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Row(children: [
        Expanded(child: line(linked ? model : '模板创作无需登录', bright: true)),
        action(linked ? '模型与额度' : '连接模型',
            busy ? null : () => setState(() => settings = true))
      ]),
      CupertinoTextField(
          controller: prompt,
          enabled: !frozen,
          minLines: 2,
          maxLines: 5,
          maxLength: 2000,
          onChanged: (v) => session.prompt = v,
          placeholder: lcd ? '例如，设计一块彩色时钟表盘' : '例如，画一个眨眼的机器人',
          style: const TextStyle(fontSize: 14, color: paper),
          padding: const EdgeInsets.all(12)),
      const SizedBox(height: 9),
      CupertinoSlidingSegmentedControl<bool>(
          groupValue: lcd,
          children: const {
            false: Text('EE05 画稿', style: TextStyle(fontSize: 12)),
            true: Text('LCD147 画稿', style: TextStyle(fontSize: 12))
          },
          onValueChanged: (v) {
            if (v != null && v != lcd && !frozen) {
              setState(() {
                editing = false;
                status = null;
                session.lcd = v;
              });
            }
          }),
      Wrap(alignment: WrapAlignment.spaceBetween, children: [
        if (busy) ...[
          const CupertinoActivityIndicator(),
          if (agent != null) action('停止', () => agent?.cancel())
        ] else ...[
          action('交给 Pi', send),
          action('生成画稿', () => send(draw: true)),
          if (widget.snapshot != null)
            action('本机清单', () => send(inventoryOnly: true))
        ]
      ]),
      if (status != null) line(status!, bright: true),
      if (inventory != null)
        for (final t in inventory!.targets.entries)
          action(t.key + ' · ' + t.value.name, () => open(t.value)),
      if (session.answer != null) line(session.answer!, bright: true),
      if (!busy && session.drafts[lcd] == null) action('从模板开始', startDraft),
      if (!busy && session.drafts[lcd] != null) ...[
        Row(children: [
          Expanded(child: line(lcd ? '320 × 172  ·  彩色' : '800 × 480  ·  黑白')),
          action(editing ? '收起源码' : '编辑画稿', editDraft)
        ]),
        if (editing) ...[
          CupertinoTextField(
              key: const ValueKey('pi-source'),
              controller: source,
              enabled: !frozen,
              minLines: 4,
              maxLines: 9,
              autocorrect: false,
              enableSuggestions: false,
              smartDashesType: SmartDashesType.disabled,
              smartQuotesType: SmartQuotesType.disabled,
              style: const TextStyle(
                  fontFamily: 'Menlo',
                  fontSize: 12,
                  color: paper,
                  height: 1.45),
              padding: const EdgeInsets.all(9),
              onChanged: (v) {
                if (!frozen)
                  setState(() {
                    session.drafts[lcd] = v;
                    status = null;
                  });
              }),
          line(lcd ? 'rect 左 上 宽 高 RRGGBB' : 'rect 左 上 宽 高 black 或 white'),
        ],
        PiDrawing(
            key: ObjectKey(session),
            source: session.drafts[lcd]!,
            lcd: lcd,
            accent: color,
            locked: widget.locked,
            deploymentBuilder: widget.deploymentBuilder),
      ],
      if (widget.snapshot == null) line('尚未连接脊髓。连接后可选择真实器官。'),
      line('本机清单无需模型。交给 Pi 时发送指令和匿名能力目录，创作时发送当前画稿。设备操作由你确认。'),
    ]);
  }
}
