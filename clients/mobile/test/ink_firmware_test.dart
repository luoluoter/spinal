import 'package:body_mobile/desktop/ink_firmware.dart';
import 'package:body_mobile/desktop/local_spinal.dart';
import 'package:flutter_test/flutter_test.dart';

const board = SpinalOrgan(id: 'ink', kind: 'ee05', state: 'ready');
const snap = SpinalSnapshot(organs: [board]);

class Client extends LocalSpinal {
  final calls = <String>[];
  late final session = InkFirmware(this, snap, board);
  String target = '0.5.34';
  bool rejected = false, wrong = false, offline = false;
  @override
  Future<Map> tool(
      SpinalSnapshot snapshot, String tool, Map<String, dynamic> args,
      {SpinalOrgan? organ}) async {
    expect(tool, 'ee05_ink_firmware');
    validateTool(tool, args, organ);
    final action = args['action'];
    calls.add(action);
    if (action == 'apply') expect(args['version'], '0.5.34');
    return {
      'organ_id': 'ink',
      'hardware_id':
          wrong && action == 'apply' ? '02005e000002' : '02005e000001',
      'state': action == 'status'
          ? 0
          : action == 'check'
              ? (offline ? 7 : 3)
              : 10,
      'current': action == 'apply' ? target : '0.5.33',
      'version': target,
      'accepted': action != 'apply' || !rejected
    };
  }
}

void main() {
  test(
      'Check only lists the offered version. One explicit action applies it once',
      () async {
    final c = Client();
    await c.session.check();
    expect(c.calls, ['status', 'check']);
    expect(c.session.target, '0.5.34');
    expect(await c.session.apply((_) {}), contains('已确认运行'));
    await expectLater(c.session.apply((_) {}), throwsFormatException);
    expect(c.calls, ['status', 'check', 'apply']);
  });
  test('Do not offer a lower or ambiguous version', () async {
    for (final target in ['0.5.33', '0.5.32', '10-test']) {
      final c = Client()..target = target;
      await expectLater(c.session.check(), throwsFormatException);
      expect(c.session.target, isNull);
    }
  });
  test('Device swap or rejection aborts instead of applying again', () async {
    for (final c in [Client()..rejected = true, Client()..wrong = true]) {
      await c.session.check();
      await expectLater(c.session.apply((_) {}), throwsFormatException);
      expect(c.calls, ['status', 'check', 'apply']);
    }
    final c = Client()..offline = true;
    expect(await c.session.check(), contains('未联网'));
    expect(c.session.target, isNull);
    expect(
        InkFirmware.describe({
          'state': 4,
          'transfer': 2,
          'percent': 50,
          'total': 2048,
          'received': 1024
        }),
        contains('转全量下载 50% · 1 / 2 KB'));
  });
}
