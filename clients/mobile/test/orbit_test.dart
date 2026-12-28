import 'package:flutter/widgets.dart';
import 'dart:convert';
import 'dart:typed_data';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:body_mobile/main.dart';

void main() {
  for (final width in [320.0, 390.0, 430.0]) {
    for (final lcd in [false, true]) {
      testWidgets('cloud candidate to signed USB install at $width lcd=$lcd',
          (t) async {
        SharedPreferences.setMockInitialValues(
            {'ink.profile': 'zai-coding-cn', 'map.abyss': lcd});
        t.view.devicePixelRatio = 1;
        t.view.physicalSize = Size(width, width == 320 ? 568 : 820);
        addTearDown(t.view.resetPhysicalSize);
        addTearDown(t.view.resetDevicePixelRatio);
        final m =
            TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
        m.setMockMethodCallHandler(const MethodChannel('body/ink_model'),
            (c) async {
          if (c.method == 'status') return 'fixture';
          expect(c.method, 'quota');
          return jsonEncode({
            'data': {
              'limits': [
                {'type': 'TOKENS_LIMIT', 'unit': 3, 'percentage': 28},
                {'type': 'TOKENS_LIMIT', 'unit': 6, 'percentage': 89}
              ]
            }
          });
        });
        var installed = false;
        var writes = 0;
        final kind = lcd ? 'lcd147' : 'ee05';
        final board = lcd ? 'LCD147' : 'EE05';
        final app = lcd ? 'spectrum' : 'reader';
        final title = lcd ? '声谱' : '电子书';
        final id = lcd ? 1 : 36;
        final build = lcd ? 'a' * 64 : '0.5.35';
        Map elf() => {
              'boot': 22,
              'generation': installed ? 8 : 7,
              if (lcd) 'firmwareBuild': build,
              'installed': [if (!lcd) 34, if (lcd) 3, if (installed) id],
              'releases': {if (!lcd) '34': 10, if (installed) '$id': 12}
            };
        Map report() => {
              'connected': true,
              'board': lcd ? 'xiao147' : 'xiaoee05',
              'firmware': lcd ? '0.2.2' : '0.5.35',
              if (lcd) 'imu': [1, 2, 300, 0, 0, 0],
              if (lcd) 'battery': [3850, 80],
              'elf': elf(),
              'descriptor': {
                'kind': kind,
                'name': board,
                'compatibility': lcd ? 'build' : 'version',
                'storage': 'independent',
                if (lcd) 'diagnostics': ['imu', 'battery', 'canvas.input-test'],
                'features': lcd
                    ? ['canvas.project']
                    : ['firmware.usb', 'owner.buttons', 'ink'],
                'maxBytes': 4096,
                'slots': [
                  for (final (id, k, n) in (lcd
                      ? [(1, 'spectrum', '声谱'), (3, 'pointer', '触摸鼠标')]
                      : [
                          (34, 'calendar', '月历'),
                          (35, 'wallpaper', '壁纸'),
                          (36, 'reader', '电子书'),
                          (37, 'today', '今日大字日历')
                        ]))
                    {'id': id, 'key': k, 'name': n, 'installable': true}
                ]
              }
            };
        m.setMockMethodCallHandler(const MethodChannel('body/usb_diagnostics'),
            (c) async {
          switch (c.method) {
            case 'list':
              return {
                'hostSupported': true,
                'devices': [
                  {'id': '1', 'probeSupported': true}
                ]
              };
            case 'probe':
            case 'snapshot':
              return report();
            case 'ownerStatus':
              return {
                ...elf(),
                'active': 0,
                'owned': true,
                'device': '123456789abc',
                'epoch': 2,
                'fingerprint': 'abcd1234' * 8
              };
            case 'ownerAction':
              expect(c.arguments['action'], 2);
              expect(c.arguments['epoch'], 2);
              expect(c.arguments['boot'], 22);
              return {'owned': false, 'epoch': 3};
            case 'elfVersions':
              return elf();
            case 'elfInstall':
              expect(c.arguments['boot'], 22);
              expect(c.arguments['app'], id);
              expect(c.arguments['generation'], 7);
              expect(c.arguments['kind'], kind);
              writes++;
              installed = true;
              return elf();
            case 'stop':
              return null;
            default:
              fail(c.method);
          }
        });
        m.setMockMethodCallHandler(const MethodChannel('body/official_apps'),
            (c) async {
          if (c.method == 'targets') return ['ee05', 'lcd147', 'future'];
          expect(c.arguments['kind'], kind);
          if (c.method == 'list')
            return [
              for (final (key, n, v, fw) in [
                (app, title, 12, build),
                (app, title, 13, '0.5.34'),
                if (!lcd) ('calendar', '月历', 11, '0.5.35')
              ])
                {
                  'kind': kind,
                  'app': key,
                  'name': n,
                  'release': v,
                  'firmware': fw,
                  'id': '$key$v',
                  'package_sha256': 'xx',
                  'description': '测试预览'
                }
            ];
          expect(c.arguments['release'], 12);
          final bytes = ByteData(50)
            ..setUint32(0, 52, Endian.little)
            ..setUint32(4, 12, Endian.little);
          return utf8.encode(jsonEncode({
            'format': 'spinal-app-v1',
            'metadata': {
              'kind': kind,
              'release': 12,
              'app': app,
              'firmware': build
            },
            'elf': base64Encode(Uint8List(52)),
            'manifest': base64Encode(bytes.buffer.asUint8List())
          }));
        });
        m.setMockMethodCallHandler(const MethodChannel('body/app_update'),
            (c) async {
          expect(c.method, 'check');
          return {'current': '0.3.0', 'status': 'current'};
        });
        await t.pumpWidget(const BodyMobile());
        Future<void> wait() async {
          await t.pump();
          await t.pump(const Duration(milliseconds: 650));
        }

        Future<void> tap(String label) async {
          await t.tap(find.text(label));
          await wait();
        }

        await wait();
        expect(find.textContaining('余 72%'), findsOneWidget);
        await tap('Pi 大脑');
        expect(find.text('脊髓 MCP'), findsOneWidget);
        expect(find.text('开发应用'), findsOneWidget);
        await tap('套餐额度');
        await wait();
        expect(find.text('72%'), findsNWidgets(2));
        expect(
            t.getRect(find.text('每周')).left - t.getCenter(find.text('剩余额度')).dx,
            greaterThan(60));
        await tap('每周');
        expect(find.text('11%'), findsNWidgets(2));
        await t.binding.handlePopRoute();
        await wait();
        await tap('交给 Pi');
        await wait();
        expect(find.text('Pi 大脑'), findsOneWidget);
        expect(find.text(board), findsOneWidget);
        final dynamic orbit = t.state(find
            .byWidgetPredicate((w) => w.runtimeType.toString() == '_Orbit'));
        orbit.beginTask();
        orbit.sendSignal(null);
        await t.pump();
        await t.pump(const Duration(milliseconds: 320));
        expect(find.text('$board · 等待回执'), findsOneWidget);
        orbit.endTask(false, true);
        await t.pump(const Duration(milliseconds: 510));
        expect(orbit.flight.status, AnimationStatus.reverse);
        expect(find.text('$board · 收到回执'), findsOneWidget);
        await t.pump(const Duration(seconds: 1));
        orbit.beginTask();
        orbit.sendSignal('watcher-test');
        await wait();
        expect(find.text('watcher-test'), findsOneWidget);
        orbit.endTask(true, false);
        await wait();
        expect(orbit.flight.status, AnimationStatus.completed);
        expect(find.text('watcher-test · 未确认'), findsOneWidget);
        await t.ensureVisible(find.text('查看器官'));
        await tap('查看器官');
        await wait();
        expect(find.text('调用轨迹'), findsOneWidget);
        expect(find.text('读取连接'), findsOneWidget);
        await t.binding.handlePopRoute();
        await wait();
        await tap('Pi 大脑');
        await tap('云应用');
        await tap(board);
        await tap(title);
        await tap('加入候选');
        expect(writes, 0);
        await tap('设备星系');
        await tap(board);
        if (!lcd) expect(find.text('有更新'), findsOneWidget);
        if (lcd) {
          expect(find.text('图传'), findsOneWidget);
          await tap('实时感知');
          expect(find.textContaining('3850 mV'), findsOneWidget);
          expect(find.text('触摸测试'), findsOneWidget);
          await tap('实时感知');
          expect(find.text('血契'), findsNothing);
          expect(find.text('AI 墨水工坊'), findsNothing);
        }
        await tap(title);
        if (lcd) expect(find.textContaining('替换'), findsNothing);
        await tap('部署');
        if (lcd) expect(elf()['installed'], containsAll([1, 3]));
        expect(writes, 1);
        expect(find.text('部署'), findsNothing);
        expect(find.textContaining('已装 12'), findsOneWidget);
        await tap(title);
        if (!lcd) {
          await tap('血契');
          expect(find.text('已认主 · ABCD1234'), findsOneWidget);
          expect(find.text('恢复出厂'), findsOneWidget);
          await tap('抹除血契');
          expect(find.text('尚未认主'), findsOneWidget);
          expect(find.text('滴血认主'), findsOneWidget);
          expect(writes, 1);
          await tap('血契');
        }
        await tap(board);
        await tap('这台手机');
        if (lcd) await tap('切换星系');
        await tap('克苏鲁');
        expect(find.text('深海神经网'), findsOneWidget);
        await tap('应用更新');
        expect(find.text('当前已是最新版本。'), findsOneWidget);
        await t.pumpWidget(const SizedBox.shrink());
      });
    }
  }
}
