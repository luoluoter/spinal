// Keep the bundled Cupertino widgets compatible with the app Flutter SDK.
// ignore: deprecated_member_use
import 'package:flutter/cupertino.dart';
import 'package:flutter/services.dart';
import 'package:flutter/foundation.dart'
    show kIsWeb, defaultTargetPlatform, TargetPlatform;
import 'desktop/desktop_unavailable.dart'
    if (dart.library.io) 'desktop/desktop_home.dart';
import 'package:shared_preferences/shared_preferences.dart';
// ignore: deprecated_member_use
import 'package:flutter/material.dart' show Icons;

import 'shared/app_update.dart';
import 'shared/body_ui.dart';
import 'phone/canvas_native.dart'
    if (dart.library.js_interop) 'phone/canvas_web.dart';
import 'devices/ee05_setup.dart';
import 'preview/screen_preview_page.dart';
import 'shell/usb_diagnostics.dart';

void main() => runApp(const BodyMobile());

Future<void> _open(BuildContext context, Widget page) =>
    Navigator.of(context).push(CupertinoPageRoute<void>(builder: (_) => page));

class BodyMobile extends StatelessWidget {
  const BodyMobile({super.key});

  @override
  Widget build(BuildContext context) => const CupertinoApp(
        debugShowCheckedModeBanner: false,
        title: 'Body',
        theme: CupertinoThemeData(
          brightness: Brightness.light,
          primaryColor: bodyAccent,
          scaffoldBackgroundColor: bodyBackground,
          barBackgroundColor: bodyBackground,
          textTheme: CupertinoTextThemeData(
            textStyle: TextStyle(color: bodyInk, fontSize: 16),
          ),
        ),
        home: _Entry(),
      );
}

class _Entry extends StatelessWidget {
  const _Entry();
  @override
  Widget build(BuildContext context) => !kIsWeb &&
          defaultTargetPlatform == TargetPlatform.macOS
      ? const DesktopHome()
      : UsbDiagnosticsPage.supported
          ? UsbDiagnosticsPage(
              starMap: true,
              nerve: (organ) => _open(context, _NervePage(organMode: organ)))
          : const _HomePage();
}

class _HomePage extends StatelessWidget {
  const _HomePage();

  @override
  Widget build(BuildContext context) => CupertinoTabScaffold(
        tabBar: CupertinoTabBar(
          backgroundColor: bodyBackground,
          activeColor: bodyAccent,
          inactiveColor: bodyMuted,
          items: const [
            BottomNavigationBarItem(
                icon: Icon(Icons.devices_outlined), label: '设备'),
            BottomNavigationBarItem(
                icon: Icon(Icons.apps_outlined), label: '应用'),
            BottomNavigationBarItem(
                icon: Icon(Icons.settings_outlined), label: '设置'),
          ],
        ),
        tabBuilder: (context, index) => CupertinoTabView(
          builder: (context) => switch (index) {
            0 => const _DevicesPage(),
            1 => const _AppsPage(),
            _ => const _SettingsPage(),
          },
        ),
      );
}

class _DevicesPage extends StatefulWidget {
  const _DevicesPage();

  @override
  State<_DevicesPage> createState() => _DevicesPageState();
}

class _DevicesPageState extends State<_DevicesPage> {
  static const _setup = MethodChannel('body/ee05_setup');
  static const _usb = MethodChannel('body/usb_diagnostics');
  final _saved = <String, String>{};
  var _usbCount = 0;
  var _loading = false;
  String? _screenStatus;

  @override
  void initState() {
    super.initState();
    _refresh();
  }

  Future<void> _refresh() async {
    final prefs = await SharedPreferences.getInstance();
    final ip = prefs.getString('ee05.lastIp');
    final device = prefs.getString('ee05.lastDeviceId');
    Map? usb;
    if (UsbDiagnosticsPage.supported) {
      try {
        usb = await _usb.invokeMapMethod('list');
      } on PlatformException {
        // A saved Wi-Fi device is still useful without USB discovery.
      }
    }
    if (!mounted) return;
    setState(() {
      _saved.clear();
      if (ip != null && device != null) {
        _saved.addAll({'ip': ip, 'deviceId': device});
      }
      _usbCount = (usb?['devices'] as List? ?? const [])
          .whereType<Map>()
          .where((item) => item['probeSupported'] == true)
          .length;
    });
  }

  Future<void> _addEe05() async {
    await Navigator.of(context)
        .push<Map>(CupertinoPageRoute(builder: (_) => const Ee05SetupPage()));
    if (mounted) await _refresh();
  }

  Future<void> _testScreen() async {
    setState(() {
      _loading = true;
      _screenStatus = '等待 EE05 确认刷新…';
    });
    try {
      await _setup.invokeMethod<void>('screenTest', _saved);
      if (mounted) setState(() => _screenStatus = '设备回报刷新完成，请看墨水屏上的黑白条纹。');
    } on PlatformException catch (error) {
      if (mounted)
        setState(() => _screenStatus = error.message ?? '连接未恢复，请检查 EE05 网络。');
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  @override
  Widget build(BuildContext context) => BodyPage(
        title: '设备',
        children: [
          BodyHeading('你的设备',
              description: _saved.isEmpty ? '添加器官或插入 USB 开始。' : null),
          const SizedBox(height: 24),
          if (_saved.isNotEmpty) ...[
            BodyRow(
              icon: Icons.developer_board_outlined,
              title: 'EE05 墨水屏',
              description:
                  '已配网 · 尾号 ${_saved['deviceId']!.substring(8).toUpperCase()}',
              onPressed: () => _open(context, const UsbDiagnosticsPage()),
            ),
            BodyRow(
              icon: Icons.image_outlined,
              title: '测试刷屏',
              description: '通过 Wi-Fi 发送黑白测试画面',
              onPressed: _loading ? null : _testScreen,
            ),
            if (_screenStatus != null)
              BodyStatus(_screenStatus!, busy: _loading),
          ],
          if (UsbDiagnosticsPage.supported)
            BodyRow(
              icon: Icons.usb_rounded,
              title: _usbCount == 0 ? '通过 USB 连接器官' : '打开 USB 器官',
              description:
                  _usbCount == 0 ? '插线后安装应用或升级固件' : '手机已识别 $_usbCount 台 USB 器官',
              onPressed: () async {
                await _open(context, const UsbDiagnosticsPage());
                if (mounted) await _refresh();
              },
            ),
          if (Ee05SetupPage.supported)
            BodyRow(
              icon: Icons.add_circle_outline,
              title: _saved.isEmpty ? '添加 EE05' : '重新配网或添加 EE05',
              description: '蓝牙或设备热点',
              onPressed: _addEe05,
            ),
          if (!Ee05SetupPage.supported)
            BodyRow(
                icon: Icons.hub_outlined,
                title: '神经链路',
                description: '查看已连接的器官',
                onPressed: () => _open(context, const _NervePage())),
        ],
      );
}

class _AppsPage extends StatelessWidget {
  const _AppsPage();

  @override
  Widget build(BuildContext context) => BodyPage(
        title: '应用',
        children: [
          const BodyHeading('官方应用', description: '选择器官，查看兼容的应用和已用槽位。'),
          const SizedBox(height: 24),
          if (UsbDiagnosticsPage.supported)
            BodyRow(
              icon: Icons.apps_outlined,
              title: '选择 USB 器官',
              description: '连接后进入槽位和官方目录',
              onPressed: () =>
                  _open(context, const UsbDiagnosticsPage(openApps: true)),
            )
          else
            const BodyStatus('请在 Android 上通过 USB 连接器官。'),
        ],
      );
}

class _SettingsPage extends StatelessWidget {
  const _SettingsPage();

  @override
  Widget build(BuildContext context) => BodyPage(
        title: '设置',
        children: [
          if (AppUpdatePage.supported)
            BodyRow(
              icon: Icons.system_update_outlined,
              title: '应用更新',
              description: '检查 Body 的新版本',
              onPressed: () => _open(context, const AppUpdatePage()),
            ),
          const BodySection('进阶工具'),
          BodyRow(
            icon: Icons.hub_outlined,
            title: '神经链路',
            description: '查看已连接的器官',
            onPressed: () => _open(context, const _NervePage()),
          ),
          BodyRow(
            icon: Icons.smartphone_outlined,
            title: '将手机用作器官',
            description: '让已有脊髓调用这台手机的硬件',
            onPressed: () => _open(context, const _NervePage(organMode: true)),
          ),
          if (UsbDiagnosticsPage.supported)
            BodyRow(
              icon: Icons.usb_rounded,
              title: 'USB 维护',
              description: '检测、安装与恢复器官',
              onPressed: () =>
                  _open(context, const UsbDiagnosticsPage(advanced: true)),
            ),
          if (ScreenPreviewPage.supported)
            BodyRow(
              icon: Icons.cast_connected_rounded,
              title: 'LCD147 图传',
              description: '把手机画面发送到 LCD147',
              onPressed: () => _open(context, const ScreenPreviewPage()),
            ),
          if (!AppUpdatePage.supported &&
              !UsbDiagnosticsPage.supported &&
              !ScreenPreviewPage.supported)
            const BodyStatus('当前平台没有可配置的更新和 USB 维护入口。'),
        ],
      );
}

class _NervePage extends StatelessWidget {
  const _NervePage({this.organMode = false});
  final bool organMode;

  @override
  Widget build(BuildContext context) => CupertinoPageScaffold(
        navigationBar: CupertinoNavigationBar(
          middle: Text(organMode ? '手机器官' : '神经链路'),
          backgroundColor: bodyBackground,
        ),
        child: SafeArea(child: NerveCanvas(organMode: organMode)),
      );
}
