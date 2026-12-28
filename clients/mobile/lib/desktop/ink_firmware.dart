import 'local_spinal.dart';

/// The device selects its own official channel. No URL, binary, signing key
/// or generic flash command ever enters the client.
class InkFirmware {
  InkFirmware(this.client, this.snapshot, this.organ);
  final LocalSpinal client;
  final SpinalSnapshot snapshot;
  final SpinalOrgan organ;
  bool applied = false;
  Map? _offer;
  String? get target => _offer?['version'];
  String? get running => _offer?['current'];

  Future<Map> _call(String action, [Map? before]) async {
    final reply = await client.tool(
        snapshot,
        'ee05_ink_firmware',
        {
          'organ_id': organ.id,
          'action': action,
          if (action != 'status') ...{
            'hardware_id': before!['hardware_id'],
            'current': before['current']
          },
          if (action == 'apply') 'version': before!['version']
        },
        organ: organ);
    final valid = RegExp(r'^[a-zA-Z0-9._+-]{1,32}$');
    if (before != null && reply['hardware_id'] != before['hardware_id']) {
      throw const _Rejected('连接的设备已改变，请核对原来的 EE05');
    }
    if (action == 'apply' && reply['accepted'] == false) {
      throw const _Rejected('设备未接受更新，请重新检查版本');
    }
    if (reply['organ_id'] != organ.id ||
        reply['hardware_id'] is! String ||
        !RegExp(r'^[a-f0-9]{12}$').hasMatch(reply['hardware_id']) ||
        reply['state'] is! int ||
        reply['state'] < 0 ||
        reply['state'] > 12 ||
        reply['current'] is! String ||
        !valid.hasMatch(reply['current']) ||
        reply['state'] == 3 &&
            (reply['version'] is! String ||
                !valid.hasMatch(reply['version'])) ||
        reply['accepted'] != true) {
      throw const FormatException('未确认固件状态，请检查 EE05 连接');
    }
    return reply;
  }

  static String describe(Map r) {
    final type = switch (r['transfer']) { 1 => '差分', 2 => '转全量', _ => '全量' };
    final size = r['total'] is int && r['received'] is int && r['total'] > 0
        ? ' · ' +
            (r['received'] / 1024).round().toString() +
            ' / ' +
            (r['total'] / 1024).round().toString() +
            ' KB'
        : '';
    return switch (r['state']) {
      1 => '正在检查可用版本…',
      2 => '当前发布源没有更新',
      3 => '发现固件 ' + r['version'],
      4 => type + '下载 ' + r['percent'].toString() + '%' + size,
      5 => '设备正在验签…',
      6 => '等待 EE05 重启…',
      7 => 'EE05 未联网，请检查设备 Wi-Fi',
      8 => '固件更新失败，请重新检查',
      9 => 'EE05 正忙，请稍后重试',
      10 => '已确认运行 ' + r['current'],
      11 => '试运行中，等待设备确认…',
      12 => '已回滚到 ' + r['current'],
      _ => '当前版本 ' + r['current']
    };
  }

  Future<String> check() async {
    _offer = null;
    final before = await _call('status');
    if (const {1, 4, 5, 6, 11}.contains(before['state']))
      return describe(before);
    var current = await _call('check', before);
    for (var i = 0; current['state'] == 1 && i < 34; i++) {
      await Future<void>.delayed(const Duration(seconds: 1));
      current = await _call('status', before);
    }
    if (current['current'] != before['current'])
      throw const FormatException('设备版本有变化，请重新检查');
    if (current['state'] == 3) {
      if (!_newer(current['version'], current['current']))
        throw const FormatException('没有可用的更高版本');
      _offer = Map.unmodifiable(current);
    }
    return current['state'] == 1 ? '检查超时，请稍后重试' : describe(current);
  }

  bool _newer(String target, String current) {
    final pattern = RegExp(r'^[0-9]{1,9}[.][0-9]{1,9}[.][0-9]{1,9}$');
    if (!pattern.hasMatch(target) || !pattern.hasMatch(current)) return false;
    final a = target.split('.').map(int.parse).toList(),
        b = current.split('.').map(int.parse).toList();
    for (var i = 0; i < 3; i++) {
      if (a[i] != b[i]) return a[i] > b[i];
    }
    return false;
  }

  Future<String> apply(void Function(String) progress) async {
    final offer = _offer;
    if (offer == null || applied) throw const FormatException('请先检查版本');
    applied = true;
    _offer = null;
    final until = DateTime.now().add(const Duration(minutes: 5));
    Map? response;
    try {
      response = await _call('apply', offer);
    } on _Rejected {
      rethrow;
    } on Exception {/* Only read status from here. */}
    int unchanged = 0;
    bool started = false;
    while (DateTime.now().isBefore(until)) {
      if (response != null) {
        final stage = response['state'];
        if (const {4, 5, 6, 11}.contains(stage)) started = true;
        if (!started &&
            response['current'] == offer['current'] &&
            ++unchanged >= 3) {
          throw const FormatException('尚未确认设备开始更新，请先核对设备状态。没有自动重试。');
        }
        if (stage == 10 && response['current'] == offer['version'])
          return describe(response) + '。请重新读取槽位。';
        if (const {7, 8, 9, 12}.contains(stage))
          throw FormatException(describe(response));
        if (response['current'] != offer['current'] &&
            response['current'] != offer['version']) {
          throw const FormatException('当前版本不匹配，请重新核对设备');
        }
        progress(stage == 3 ? '等待设备接收更新…' : describe(response));
      } else {
        progress('等待 EE05 重新连接…');
      }
      await Future<void>.delayed(const Duration(seconds: 2));
      try {
        response = await _call('status', offer);
      } on _Rejected {
        rethrow;
      } on Exception {
        response = null;
      }
    }
    throw const FormatException('未确认新版启动。请重新读取固件状态，未自动重试。');
  }
}

class _Rejected extends FormatException {
  const _Rejected(super.message);
}
