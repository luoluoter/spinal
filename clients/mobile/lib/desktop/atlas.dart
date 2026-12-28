// ignore: deprecated_member_use
import 'package:flutter/material.dart' show Icons;
import 'package:flutter/widgets.dart';

import 'local_spinal.dart';
import '../map/sky.dart';

// This fixture never flows into the MCP client, storage or activity log.
const examples = SpinalSnapshot(organs: [
  SpinalOrgan(
      id: 'paper', name: 'EE05', kind: 'ee05', capabilities: ['电子纸显示', '阅读器']),
  SpinalOrgan(
      id: 'screen',
      name: 'LCD147',
      kind: 'lcd147',
      capabilities: ['彩屏显示', '触摸', '姿态']),
  SpinalOrgan(
      id: 'eyes', name: 'XIAO Cam', kind: 'xiao-cam', capabilities: ['相机取景']),
  SpinalOrgan(
      id: 'ears',
      name: 'Watcher',
      kind: 'watcher',
      capabilities: ['语音对话', '表情显示']),
  SpinalOrgan(
      id: 'speaker',
      name: '扬声器',
      kind: 'adapter',
      capabilities: ['audio.play@1']),
], officialApps: [
  SpinalProject(id: 'official:ee05-calendar', name: '墨水屏月历'),
  SpinalProject(id: 'official:ee05-reader', name: '电子书阅读器'),
  SpinalProject(id: 'official:gomoku', name: '五子棋'),
  SpinalProject(id: 'official:imgview', name: '图片查看器'),
  SpinalProject(id: 'official:watcher-eyes', name: 'Watcher 双眼'),
  SpinalProject(id: 'official:camera-preview', name: '相机取景器'),
]);

enum Group {
  core('脊髓 MCP', Icons.hub_outlined, cyan),
  brain('Pi 大脑', Icons.psychology_alt_outlined, gold),
  screen('显示', Icons.desktop_mac_outlined, cyan),
  vision('视觉', Icons.visibility_outlined, purple),
  sound('听觉与语音', Icons.graphic_eq_rounded, gold),
  other('其他器官', Icons.memory_outlined, blue),
  links('神经节', Icons.lan_outlined, jade),
  memory('海马体', Icons.bubble_chart_outlined, purple),
  lab('虚拟屏幕', Icons.favorite_border_rounded, rose),
  ee05('EE05', Icons.chrome_reader_mode_outlined, cyan),
  lcd('LCD147', Icons.touch_app_outlined, blue),
  watcher('Watcher', Icons.face_outlined, rose),
  general('其他项目', Icons.widgets_outlined, gold),
  personal('我的应用', Icons.folder_open_rounded, purple);

  const Group(this.title, this.icon, this.color);
  final String title;
  final IconData icon;
  final Color color;
  String? get target => switch (this) {
        ee05 => 'ee05',
        lcd => 'lcd147',
        watcher => 'watcher',
        _ => null
      };
}

Group organGroup(SpinalOrgan o) {
  switch (o.kind) {
    case 'ee05':
    case 'lcd147':
    case 'sticky':
      return Group.screen;
    case 'recamera':
    case 'mac-camera':
    case 'xiao-cam':
      return Group.vision;
    case 'watcher':
      return Group.sound;
    case 'gateway':
      return Group.links;
  }
  for (final cap in o.capabilities) {
    if (cap.startsWith('vision.') || cap.startsWith('camera.'))
      return Group.vision;
    if (cap.startsWith('audio.') ||
        cap.startsWith('speech.') ||
        cap.startsWith('watcher.')) return Group.sound;
  }
  return Group.other;
}

// Source project families, never a claim about signed binary compatibility.
Group projectGroup(String id) => switch (id) {
      'official:ee05-calendar' ||
      'official:ee05-reader' ||
      'official:ee05-wallpaper' ||
      'official:price-tag' =>
        Group.ee05,
      'official:lcd-pointer' ||
      'official:lcd-touch-trigger' ||
      'official:gomoku' ||
      'official:imgview' ||
      'official:spectrum' ||
      'official:time-stop' ||
      'official:ear' =>
        Group.lcd,
      'official:watcher-eyes' || 'official:watcher-message' => Group.watcher,
      _ => Group.general,
    };

class Entry {
  const Entry(this.id, this.title, this.icon, this.group,
      {this.organ, this.project, this.host});
  final String id, title;
  final Group group;
  final IconData icon;
  final SpinalOrgan? organ;
  final SpinalProject? project;
  final SpinalHost? host;
  bool matches(String q) => [
        title,
        id,
        ...?organ?.capabilities,
        organ?.kind ?? '',
        organ?.protocol ?? ''
      ].any((s) => s.toLowerCase().contains(q));
  bool accepts(Entry app) =>
      organ != null &&
      app.project != null &&
      (organ!.kind == app.group.target ||
          (app.project!.id == 'official:camera-preview' &&
              const {'lcd147', 'xiao-cam'}.contains(organ!.kind)) ||
          (app.project!.id == 'official:sticky-wordcards' &&
              organ!.kind == 'sticky') ||
          app.group == Group.watcher &&
              organ!.capabilities.any((s) => s.startsWith('watcher.')));
  String subtitle(bool sample) {
    if (project != null) return group == Group.personal ? '私人项目' : '官方项目';
    if (sample) return '示例';
    if (host != null)
      return switch (host!.state) {
        'ready' || 'online' || 'verified' => '已连接',
        'unavailable' || 'offline' => '离线',
        _ => '已登记'
      };
    if (organ?.ready == true) return '可调用';
    return switch (organ?.state) {
      'unavailable' || 'offline' => '离线',
      'detected' => '已发现',
      _ => '已登记'
    };
  }
}

class Atlas {
  Atlas(SpinalSnapshot data) {
    for (final o in data.organs) {
      final g = organGroup(o);
      final icon = switch (o.kind) {
        'ee05' => Group.ee05.icon,
        'lcd147' => Group.lcd.icon,
        'mobile' => Icons.phone_android_outlined,
        'watcher' => Group.watcher.icon,
        _ => g.icon,
      };
      devices.add(Entry(
          'organ/' + o.id, o.name.isEmpty ? o.kind : o.name, icon, g,
          organ: o));
    }
    for (final h in data.hosts) {
      devices.add(Entry('host/' + h.id, h.name, Icons.dns_outlined, Group.links,
          host: h));
    }
    devices.sort((a, b) => (a.organ?.ready == true ? 0 : 1)
        .compareTo(b.organ?.ready == true ? 0 : 1));
    for (final app in [...data.officialApps, ...data.personalApps]) {
      final g = data.personalApps.contains(app)
          ? Group.personal
          : projectGroup(app.id);
      final icon = switch (app.id) {
        'official:ee05-calendar' => Icons.calendar_month_outlined,
        'official:ee05-reader' => Icons.auto_stories_outlined,
        'official:ee05-wallpaper' || 'official:imgview' => Icons.image_outlined,
        'official:gomoku' => Icons.grid_on_outlined,
        'official:camera-preview' => Icons.camera_alt_outlined,
        'official:watcher-eyes' => Icons.visibility_outlined,
        _ => Icons.extension_outlined,
      };
      projects.add(Entry('app/' + app.id, app.name, icon, g, project: app));
    }
  }
  final devices = <Entry>[], projects = <Entry>[];
  List<Group> groups(bool apps) => apps
      ? [Group.ee05, Group.lcd, Group.general, Group.personal, Group.watcher]
      : [
          Group.brain,
          if (devices.any((e) => e.group == Group.screen)) Group.screen,
          if (devices.any((e) => e.group == Group.vision)) Group.vision,
          Group.lab,
          if (devices.any((e) => e.group == Group.sound)) Group.sound,
          if (devices.any((e) => e.group == Group.other)) Group.other,
          Group.links,
          Group.memory,
        ];
  List<Entry> members(Group? group) => [
        for (final e in [...devices, ...projects])
          if (e.group == group) e
      ];
  Entry? find(String? id) => id == null
      ? null
      : [...devices, ...projects].where((e) => e.id == id).firstOrNull;
}
