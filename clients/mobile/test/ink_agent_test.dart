import 'package:body_mobile/models/ink_agent.dart';
import 'package:body_mobile/workshop/ink_studio.dart';
// ignore: deprecated_member_use
import 'package:flutter/cupertino.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  testWidgets(
      'Coding Plan and normal billing keep separate credentials on narrow screens',
      (t) async {
    t.view.physicalSize = const Size(320, 680);
    t.view.devicePixelRatio = 1;
    addTearDown(t.view.reset);
    SharedPreferences.setMockInitialValues(
        {'ink.draft': 'paper black', 'ink.back': 'paper white'});
    final calls = <MethodCall>[];
    t.binding.defaultBinaryMessenger.setMockMethodCallHandler(inkModel,
        (c) async {
      calls.add(c);
      return null;
    });
    await t.pumpWidget(const CupertinoApp(home: InkStudio(ai: true)));
    await t.pumpAndSettle();
    Future<void> tap(String name) async {
      final f = find.text(name);
      await t.ensureVisible(f);
      await t.pumpAndSettle();
      await t.tap(f);
      await t.pumpAndSettle();
    }

    await tap('撤销');
    expect((await SharedPreferences.getInstance()).getString('ink.draft'),
        'paper white');
    expect(find.text('用 ChatGPT 登录'), findsOneWidget);
    expect(calls.single.arguments['profile'], 'codex');
    calls.clear();
    await tap('ChatGPT · Codex');
    await tap('Z.AI Coding Plan');
    expect(find.textContaining('Termux'), findsNothing);
    expect(calls.single.arguments['profile'], 'zai');
    await t.enterText(find.byType(CupertinoTextField).first, 'international');
    await tap('智谱 Coding Plan');
    expect(find.text('international'), findsNothing);
    expect(calls.last.arguments['profile'], 'zai-coding-cn');
    await t.enterText(find.byType(CupertinoTextField).first, 'domestic');
    await tap('保存并启用套餐');
    expect(calls.last.method, 'save');
    expect(calls.last.arguments['profile'], 'zai-coding-cn');
    expect(calls.last.arguments['token'], 'domestic');
    calls.clear();
    await tap('智谱 Coding Plan');
    await tap('OpenAI API');
    expect(calls.last.arguments['profile'], 'openai');
    await t.enterText(find.byType(CupertinoTextField).first, 'test-only');
    await tap('智谱普通 API · 按量');
    expect(find.text('test-only'), findsNothing);
    expect(calls.last.arguments['profile'], 'glm');
    expect(calls.every((c) => c.method == 'status'), isTrue);
  });
}
