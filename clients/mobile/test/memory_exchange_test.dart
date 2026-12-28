import 'dart:convert';

import 'package:body_mobile/memory/exchange.dart';
import 'package:body_mobile/memory/link.dart';
import 'package:body_mobile/memory/memory_page.dart';
// ignore: deprecated_member_use
import 'package:flutter/cupertino.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

String qr({String host = '192.168.1.2'}) => jsonEncode({
      'kind': 'spinal-memory',
      'v': 1,
      'host': host,
      'port': 32123,
      'pin': 'a' * 64,
      'code': 'q' * 43,
    });

class Peer {
  String profile = '00000000-0000-4000-8000-000000000001';
  bool allow = true;
  int version = 1;
  String value = '大字';
  final changes = <Map>[];
  final results = <Map>[];
  String? disk;
  Object? error;
  late final client = MemoryExchange(post, (data) async {
    disk = data;
  });
  Future<Map> post(ExchangeCode target, String path, Map<String, Object> body,
      String? token) async {
    if (path == '/pair') {
      expect(token, isNull);
      expect(body.keys, ['code']);
    } else {
      expect(token, 't' * 43);
    }
    if (path == '/submit') {
      changes.add(body);
      if (error != null) throw error!;
      return {'id': body['client_id'], 'status': 'pending'};
    }
    return {
      'profile_id': profile,
      'expires_in': 599,
      'allow_new': allow,
      if (path == '/pair') 'token': 't' * 43,
      'memories': [
        {
          'memory_id': 'a' * 32,
          'title': '字号',
          'note': value,
          'revision': version
        }
      ],
      'results': results
    };
  }
}

void main() {
  test('only local IPv4 exchange QR, never a URL or an ambiguous host', () {
    expect(ExchangeCode.parse(qr()).port, 32123);
    for (final host in [
      '127.0.0.1',
      '0.0.0.0',
      '192.168.2.001',
      '172.15.0.1',
      '172.32.0.1',
      '10.0.1.999',
      '8.8.8.8',
      'example.invalid',
      '10.1.2.3:443'
    ]) {
      expect(() => ExchangeCode.parse(qr(host: host)), throwsFormatException);
    }
    for (final bad in [
      'https://example.invalid/',
      'x' * 2000,
      qr().replaceFirst('spinal-memory', 'other'),
      qr().replaceFirst('a' * 64, 'f' * 63)
    ]) {
      expect(() => ExchangeCode.parse(bad), throwsFormatException);
    }
  });
  test('only kept records persist, no credentials, no sharing across profiles',
      () async {
    final p = Peer(), c = p.client;
    await c.pair(qr());
    expect(p.disk, isNull);
    await c.keep(c.offered.single);
    final local = MemoryCopy.decode(p.disk).single;
    expect(local.note, '大字');
    for (final secret in ['q' * 43, 't' * 43, 'a' * 64, '192.168.1.2']) {
      expect(p.disk, isNot(contains(secret)));
    }
    c.close();
    expect(c.offered, isEmpty);
    p.profile = '00000000-0000-4000-8000-000000000002';
    await c.pair(qr());
    expect(c.remote(c.copies.single), isNull);
    await expectLater(
        c.propose(c.copies.single, reviewed: true), throwsFormatException);
    expect(p.changes, isEmpty);
    await c.forget(c.copies.single);
    expect(MemoryCopy.decode(p.disk), isEmpty);
  });
  test('divergent edits stay separate until reviewed and accepted', () async {
    final p = Peer(), c = p.client;
    await c.pair(qr());
    await c.keep(c.offered.single);
    await c.keep(c.copies.single.edit('大一号'));
    p.value = '小一号';
    p.version = 2;
    await c.pair(qr());
    final item = c.copies.single;
    await expectLater(c.propose(item), throwsFormatException);
    expect(c.offered.single.note, '小一号');
    expect(item.note, '大一号');
    await c.propose(item, reviewed: true);
    expect(p.changes.single['revision'], 2);
    expect(c.pending(item), isTrue);
    await expectLater(c.forget(item), throwsFormatException);
    p.value = '大一号';
    p.version = 3;
    p.results.add({
      'id': p.changes.single['client_id'],
      'status': 'accepted',
      'memory_id': 'a' * 32,
      'revision': 3
    });
    await c.refresh();
    expect(c.copies.single.edited, isFalse);
    expect(MemoryCopy.decode(p.disk).single.revision, 3);
  });
  test(
      'lost reply retries same id, rejection unblocks, duplicate never overwrites',
      () async {
    final p = Peer(), c = p.client;
    await c.pair(qr());
    final draft = MemoryCopy.local('颜色', '蓝');
    await c.keep(draft);
    p.error = const FormatException('timeout');
    await expectLater(c.propose(draft), throwsFormatException);
    expect(c.uncertain(draft), isTrue);
    p.error = null;
    await c.propose(draft);
    expect(p.changes.first, p.changes.last);
    p.results.add({'id': p.changes.last['client_id'], 'status': 'rejected'});
    await c.refresh();
    expect(c.pending(draft), isFalse);
    expect(c.copies.single.remoteId, isNull);
    p.error = const ExchangeRefused(409, 'conflict');
    await expectLater(c.propose(draft), throwsFormatException);
    expect(c.pending(draft), isFalse);
    await c.keep(draft.edit('红'));
    p.allow = false;
    await c.pair(qr());
    await expectLater(c.propose(c.copies.single), throwsFormatException);
  });
  test(
      'corruption, unsafe note, and failed device write do not create a false receipt',
      () async {
    expect(() => MemoryCopy.decode('{'), throwsFormatException);
    expect(() => MemoryCopy.local('密码', '不要保存'), throwsFormatException);
    final c =
        MemoryExchange(Peer().post, (data) async => throw StateError('locked'));
    await expectLater(c.keep(MemoryCopy.local('配色', '浅绿')), throwsStateError);
    expect(c.copies, isEmpty);
  });
  for (final width in [320.0, 430.0]) {
    testWidgets('memory editor and offline copy at $width', (t) async {
      t.view.devicePixelRatio = 1;
      t.view.physicalSize = Size(width, 600);
      addTearDown(t.view.resetPhysicalSize);
      addTearDown(t.view.resetDevicePixelRatio);
      final messenger =
          TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
      const channel = MethodChannel('spinal/hippocampus');
      String? data;
      messenger.setMockMethodCallHandler(channel, (call) async {
        if (call.method == 'read') return data;
        if (call.method == 'write') data = call.arguments as String;
        if (call.method == 'scan') return 'invalid';
        return null;
      });
      addTearDown(() => messenger.setMockMethodCallHandler(channel, null));
      Future<void> tick() async {
        await t.pump();
        await t.pump(const Duration(milliseconds: 250));
        expect(t.takeException(), isNull);
      }

      Future<void> tap(String label) async {
        await t.ensureVisible(find.text(label));
        await t.tap(find.text(label));
        await tick();
      }

      await t.pumpWidget(CupertinoApp(home: MemoryPage(abyss: width == 320)));
      await tick();
      await tap('扫码配对');
      expect(find.textContaining('请扫电脑'), findsOneWidget);
      await tap('新建');
      await t.enterText(find.byType(CupertinoTextField).first, '阅读');
      await t.enterText(find.byType(CupertinoTextField).last, '大字阅读');
      await tap('保存到手机');
      expect(MemoryCopy.decode(data).single.note, '大字阅读');
      await t.pumpWidget(const SizedBox());
      await t.pumpWidget(const CupertinoApp(home: MemoryPage(pick: true)));
      await tick();
      expect(find.text('大字阅读'), findsOneWidget);
      expect(find.text('附到本次任务'), findsOneWidget);
      expect(find.text('移除'), findsNothing);
      await t.pumpWidget(const SizedBox());
    });
  }
}
