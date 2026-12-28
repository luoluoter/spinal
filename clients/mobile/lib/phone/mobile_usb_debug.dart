import 'package:flutter/services.dart';

const mobileUsbDebugCapability = 'usb.debug@1';

String mobileUsbDebugLabel(Map<String, dynamic> args) {
  final board = args['board'];
  final slot = args['slot'];
  return switch (args['action']) {
    'list' => '查看手机 USB 设备',
    'inspect' => '读取 $board 的 USB 诊断状态',
    'elf_start' => '启动 $board 的 ELF 槽位 $slot',
    'elf_stop' => '停止 $board 当前的 ELF',
    _ => throw ArgumentError('不支持的 USB 调试操作'),
  };
}

class MobileUsbDebug {
  static const _usb = MethodChannel('body/usb_diagnostics');

  static Future<Map<String, Object>> run(Map<String, dynamic> args) async {
    final action = args['action'];
    final listing = await _read('list');
    if (action == 'list') return {'devices': listing['devices'] ?? []};

    final board = args['board'];
    final deviceId = args['device_id'];
    final slot = args['slot'];
    if (board != 'xiao147' ||
        deviceId is! String ||
        (action == 'elf_start' && (slot is! int || slot < 1 || slot > 7))) {
      throw ArgumentError('需要已枚举的 USB 设备 ID、LCD147 板型和有效槽位');
    }
    final candidates = (listing['devices'] as List? ?? []).whereType<Map>();
    if (!candidates.any((device) =>
        device['id'] == deviceId && device['probeSupported'] == true)) {
      throw StateError('目标 USB 设备未连接，请重新枚举');
    }

    var claimed = false;
    try {
      final state = await _read('probe', {'id': deviceId});
      claimed = true;
      if (state['board'] != board || state['verified'] != true) {
        throw StateError('USB 实际板型与请求不符');
      }
      final before = await _read('elfList');
      try {
        final elf = switch (action) {
          'inspect' => before,
          'elf_start' => await _read('elfStart', {'app': slot}),
          'elf_stop' => await _read('elfStop'),
          _ => throw ArgumentError('不支持的 USB 调试操作'),
        };
        return {'status': 'applied', 'device': state, 'elf': elf};
      } on PlatformException catch (error) {
        final latest = await _read('snapshot');
        return {
          'status': 'board_error',
          'device': state,
          'elf': latest['elf'] ?? before,
          'error': error.message ?? error.code,
          if (action == 'elf_start' && (slot == 3 || slot == 4))
            'pointerStartup': await _read('pointerStartup'),
        };
      }
    } finally {
      if (claimed) await _usb.invokeMethod<void>('stop');
    }
  }

  static Future<Map<String, dynamic>> _read(String method,
          [Map<String, dynamic>? args]) async =>
      await _usb.invokeMapMethod<String, dynamic>(method, args) ??
      (throw StateError('Android 未返回 USB 诊断结果'));
}
