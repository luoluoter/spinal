import 'package:body_mobile/desktop/pi_settings.dart';
import 'package:body_mobile/map/sky.dart';
import 'package:body_mobile/models/ink_agent.dart';
// ignore: deprecated_member_use
import 'package:flutter/cupertino.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  for (final width in [243.0, 375.0]) {
    testWidgets('Pi settings switch and separate credentials at $width',
        (t) async {
      final profiles = {'zai': 'fixture · glm-5.3'};
      final changes = <(String, String, bool)>[];
      final messenger =
          TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
      var quotas = 0;
      messenger.setMockMethodCallHandler(inkModel, (c) async {
        final p = c.arguments['profile'];
        switch (c.method) {
          case 'status':
            return profiles[p];
          case 'clear':
            profiles.remove(p);
            return null;
          case 'save':
            expect(c.arguments['token'], 'new-fixture');
            return profiles[p] = 'fixture · ${c.arguments["model"]}';
          case 'quota':
            quotas++;
            return '{"data":{"limits":[{"type":"TOKENS_LIMIT","unit":3,"percentage":22}]}}';
          default:
            fail('Unexpected call');
        }
      });
      addTearDown(() => messenger.setMockMethodCallHandler(inkModel, null));
      var profile = 'zai-coding-cn', model = 'glm-5.3';
      await t.pumpWidget(CupertinoApp(
          home: Center(
              child: SizedBox(
                  width: width,
                  child: SingleChildScrollView(
                      child: StatefulBuilder(
                          builder: (context, update) => PiSettings(
                                accent: cyan,
                                profile: profile,
                                model: model,
                                onChanged: (p, m, ok) {
                                  changes.add((p, m, ok));
                                  update(() {
                                    profile = p;
                                    model = m;
                                  });
                                },
                              )))))));
      Future<void> step([String? text]) async {
        if (text != null) await t.tap(find.text(text));
        await t.pump();
        await t.pump(const Duration(milliseconds: 480));
        expect(t.takeException(), isNull);
      }

      await step();
      expect(find.byType(CupertinoTextField), findsNWidgets(2));
      await t.enterText(find.byType(CupertinoTextField).last, 'new-fixture');
      await step('保存并启用');
      expect(changes.single, ('zai-coding-cn', 'glm-5.3', true));
      expect(quotas, 0);
      await step('查看剩余额度');
      expect(find.text('78%'), findsOneWidget);
      await step('收起额度');
      await step('更换配置');
      expect(
          t
              .widget<CupertinoTextField>(find.byType(CupertinoTextField).last)
              .controller!
              .text,
          isEmpty);
      await step('取消');
      await step('Z.AI 套餐');
      expect(changes, hasLength(1));
      await step('设为当前模型');
      expect(changes.last, ('zai', 'glm-5.3', true));
      await step('移除凭据');
      expect(profiles, hasLength(2));
      await step('确认移除');
      expect(changes.last, ('zai', 'glm-5.3', false));
      expect(profiles.keys, contains('zai-coding-cn'));
      await step('ChatGPT');
      expect(find.text('登录 ChatGPT'), findsOneWidget);
      await step('自定义');
      expect(find.byType(CupertinoTextField), findsNWidgets(3));
      expect(quotas, 1);
    });
  }
}
