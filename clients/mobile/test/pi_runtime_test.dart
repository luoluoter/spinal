import 'package:body_mobile/desktop/pi_runtime.dart';
import 'package:body_mobile/models/ink_agent.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  final messages =
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
  final calls = <MethodCall>[];
  setUp(() {
    calls.clear();
    messages.setMockMethodCallHandler(inkModel, (call) async {
      calls.add(call);
      return switch (call.method) {
        'save' => 'fixture',
        'quota' =>
          '{"data":{"limits":[{"unit":3,"type":"TOKENS_LIMIT","percentage":37}]}}',
        _ => null,
      };
    });
  });
  tearDown(() => messages.setMockMethodCallHandler(inkModel, null));

  test('Mac keeps plan, metered and custom settings independent', () async {
    for (final profile in ['zai-coding-cn', 'zai', 'glm', 'openai', 'custom']) {
      const url = 'https://custom.invalid/endpoint';
      expect(
          await PiRuntime.save(profile, ' glm-5.3 ',
              token: ' fixture ', url: url),
          'fixture');
      expect(calls.last.arguments, {
        'profile': profile,
        'model': 'glm-5.3',
        'token': 'fixture',
        'endpoint': profile == 'custom' ? url : inkProviders[profile]!.$3,
      });
      await PiRuntime.clear(profile);
      expect(calls.last.arguments, {'profile': profile});
      expect(await PiRuntime.status(profile), isNull);
    }
  });

  test('Mac validates settings before native requests or login', () async {
    for (final profile in ['codex', 'zai', 'other']) {
      await expectLater(PiRuntime.save(profile, ''), throwsFormatException);
    }
    await expectLater(
        PiRuntime.save('glm', 'glm-5.3', token: ' '), throwsFormatException);
    expect(calls, isEmpty);
  });

  test('Mac reuses quota windows and skips non-plan providers', () async {
    final windows = await PiRuntime.quota('zai-coding-cn', 'glm-5.3');
    expect(windows.single.left, 63);
    expect(await PiRuntime.quota('glm', 'glm-5.3'), isEmpty);
    expect(calls.single.arguments, {'profile': 'zai-coding-cn'});
  });
}
