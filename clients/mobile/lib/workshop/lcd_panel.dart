// ignore: deprecated_member_use
import 'package:flutter/cupertino.dart';
import 'package:flutter/services.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../compiler/lcd147_compiler.dart';
import '../devices/usb_channel.dart';

class PanelStudio extends StatefulWidget {
  const PanelStudio({super.key});
  @override
  State<PanelStudio> createState() => _PanelStudioState();
}

class _PanelStudioState extends State<PanelStudio> {
  static const mint = Color(0xff83f1ca);
  static const draft = 'lcd147.panel.draft';
  final source = TextEditingController(text: LcdPanel.sample);
  SharedPreferences? prefs;
  Map? plan;
  bool busy = false;
  String? status;

  @override
  void initState() {
    super.initState();
    SharedPreferences.getInstance().then((store) {
      if (!mounted) return;
      setState(() {
        prefs = store;
        source.text = store.getString(draft) ?? LcdPanel.sample;
      });
    });
  }

  @override
  void dispose() {
    source.dispose();
    super.dispose();
  }

  void edit(String value) {
    prefs?.setString(draft, value);
    setState(() {
      plan = null;
      status = null;
    });
  }

  Future<void> connect(Uint8List elf, {bool share = false}) async {
    if (busy) return;
    final approved = plan;
    setState(() {
      busy = true;
      plan = null;
      status = approved == null
          ? '核对 LCD147 与槽位…'
          : share
              ? '正在签名，不写入设备…'
              : '正在写入，请保持 USB 连接…';
    });
    try {
      if (approved == null) {
        final target =
            await usbChannel.invokeMapMethod('panelPlan', {'elf': elf});
        if (target?['board'] != 'xiao147' || target?['slot'] != 7)
          throw const FormatException('目标不匹配，未写入');
        plan = target;
        status = null;
      } else if (share) {
        final result = await usbChannel
            .invokeMapMethod('panelShare', {'plan': approved, 'elf': elf});
        final bundle = result?['package'] as String;
        await Clipboard.setData(ClipboardData(text: bundle));
        status = '已复制签名应用包 · 交给自己的 Agent 导入应用库，核对发布者后授权。设备未写入。';
      } else {
        final result = await usbChannel
            .invokeMapMethod('panelInstall', {'plan': approved, 'elf': elf});
        final version = result?['releases']?['7'];
        status = version == approved['release'] + 1
            ? '已读回版本 $version · 请启动时停槽查看'
            : '未确认安装，请刷新槽位';
      }
    } on PlatformException catch (e) {
      status = e.message ?? 'USB 连接中断，请重新核对';
    } on FormatException catch (e) {
      status = e.message;
    } catch (_) {
      status = '无法确认结果，请重新读取设备';
    } finally {
      if (mounted)
        setState(() {
          busy = false;
        });
    }
  }

  @override
  Widget build(BuildContext context) {
    LcdPanel? panel;
    Uint8List? elf;
    String? error;
    try {
      panel = LcdPanel.parse(source.text);
      elf = panel.elf();
    } on FormatException catch (e) {
      error = e.message;
    }
    final bytes = elf, target = plan;
    final trusted = target?['trusted'] == true;
    return CupertinoPageScaffold(
        backgroundColor: const Color(0xff071b21),
        child: SafeArea(
            child: DefaultTextStyle(
                style: const TextStyle(
                    color: Color(0xffd4eee7), fontSize: 14, height: 1.5),
                child: ListView(padding: const EdgeInsets.all(18), children: [
                  Row(children: [
                    CupertinoButton(
                        onPressed: busy ? null : () => Navigator.pop(context),
                        child: const Icon(CupertinoIcons.chevron_back,
                            color: mint)),
                    const Expanded(
                        child: Text('LCD147  /  光栅工坊',
                            style: TextStyle(fontSize: 18))),
                    CupertinoButton(
                        onPressed: busy || prefs == null
                            ? null
                            : () {
                                source.text = LcdPanel.sample;
                                edit(source.text);
                              },
                        child: const Text('示例', style: TextStyle(color: mint)))
                  ]),
                  AspectRatio(
                      aspectRatio: 320 / 172,
                      child: CustomPaint(painter: _PanelPainter(panel))),
                  const SizedBox(height: 12),
                  Text(
                      error ??
                          '320 × 172   ·   RGB565   ·   ELF ${bytes?.length} B',
                      style: TextStyle(
                          color:
                              error == null ? mint : const Color(0xffffb276))),
                  const SizedBox(height: 16),
                  const Text('rect   左   上   宽   高   颜色 RRGGBB'),
                  CupertinoTextField(
                      controller: source,
                      onChanged: edit,
                      readOnly: busy || prefs == null,
                      autocorrect: false,
                      enableSuggestions: false,
                      minLines: 6,
                      maxLines: 12,
                      padding: const EdgeInsets.symmetric(vertical: 12),
                      decoration: null,
                      style: const TextStyle(
                          color: Color(0xffd4eee7),
                          fontFamily: 'monospace',
                          fontSize: 14)),
                  Text(status ??
                      (target == null
                          ? '本机预览 · 不会自动写入设备'
                          : 'LCD147 · ${target["device"]}  /  时停槽 7\n${target["release"] == 0 ? "空槽" : "将替换版本 ${target["release"]}"} → ${target["release"] + 1}')),
                  if (target != null && target['release'] != 0)
                    const Text('写入将替换时停应用，请先确认有可恢复的签名包。',
                        style: TextStyle(color: Color(0xffffb276))),
                  if (target != null && !trusted)
                    const Text('设备未授权这台手机。可将签名包交给自己的脊髓 MCP 核对，未写入。'),
                  if (target != null && bytes != null)
                    CupertinoButton(
                        onPressed:
                            busy ? null : () => connect(bytes, share: true),
                        child: const Text('复制签名应用包',
                            style: TextStyle(color: mint))),
                  CupertinoButton(
                      onPressed: busy || bytes == null || prefs == null
                          ? null
                          : () {
                              if (target != null && !trusted) plan = null;
                              connect(bytes);
                            },
                      child: Text(
                          busy
                              ? '正在通信…'
                              : trusted
                                  ? '签名并写入时停槽'
                                  : '通过 USB 核对目标',
                          style: const TextStyle(color: mint))),
                  if (target != null)
                    CupertinoButton(
                        onPressed: () => setState(() {
                              plan = null;
                              status = null;
                            }),
                        child: const Text('取消', style: TextStyle(color: mint)))
                ]))));
  }
}

/// A standalone drawing compiled in memory. It never opens a USB session or
/// loads a saved project, even if a device is connected during the preview.
class PanelTrial extends StatelessWidget {
  const PanelTrial({super.key, required this.palette, required this.smile});

  final int palette;
  final bool smile;

  @override
  Widget build(BuildContext context) {
    const colors = [
      ('56EFBA', 'FFBB66', '薄荷'),
      ('F996BA', 'FFD685', '蜜桃'),
      ('8BC8FF', 'FFE099', '冰蓝'),
    ];
    final (rim, mouth, name) = colors[palette % colors.length];
    final panel =
        LcdPanel.parse(LcdPanel.face(rim: rim, mouth: mouth, smile: smile));
    final bytes = panel.elf();
    return Column(children: [
      Expanded(
          child: Center(
              child: AspectRatio(
                  aspectRatio: 320 / 172,
                  child: Semantics(
                      image: true,
                      label: '$name色像素脸 · ${smile ? "微笑" : "平静"}',
                      child: CustomPaint(painter: _PanelPainter(panel)))))),
      const SizedBox(height: 6),
      FittedBox(
          fit: BoxFit.scaleDown,
          child: Text('本机编译完成 · 320 × 172 · ${bytes.length} B',
              style: TextStyle(color: Color(int.parse('ff$rim', radix: 16)))))
    ]);
  }
}

class _PanelPainter extends CustomPainter {
  final LcdPanel? panel;
  _PanelPainter(this.panel);
  @override
  void paint(Canvas canvas, Size size) {
    canvas.scale(size.width / 320, size.height / 172);
    final paint = Paint()..isAntiAlias = false;
    for (final tile in panel?.tiles ?? const <Tile>[]) {
      final c = tile.rgb565;
      paint.color = Color.fromARGB(255, (c >> 11) * 255 ~/ 31,
          ((c >> 5) & 63) * 255 ~/ 63, (c & 31) * 255 ~/ 31);
      canvas.drawRect(
          Rect.fromLTWH(tile.x.toDouble(), tile.y.toDouble(),
              tile.width.toDouble(), tile.height.toDouble()),
          paint);
    }
  }

  @override
  bool shouldRepaint(_PanelPainter oldDelegate) => oldDelegate.panel != panel;
}
