import 'dart:convert';

// ignore: deprecated_member_use
import 'package:flutter/cupertino.dart';
import 'package:flutter/foundation.dart';
// ignore: deprecated_member_use
import 'package:flutter/material.dart' show Icons;
import 'package:flutter/services.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../compiler/ee05_compiler.dart';
import '../devices/usb_channel.dart';
import '../models/codex_unavailable.dart'
    if (dart.library.io) '../models/codex_phone.dart';
import '../models/ink_agent.dart';

Uint8List _linkInk((String, Uint8List) input) =>
    InkProgram.compile(input.$1).firmware(input.$2);

class InkStudio extends StatefulWidget {
  const InkStudio(
      {super.key,
      this.ai = false,
      this.modelsOnly = false,
      this.compiled = false});
  final bool ai, modelsOnly, compiled;
  @override
  State<InkStudio> createState() => _InkStudioState();
}

class _InkStudioState extends State<InkStudio> {
  static const mint = Color(0xffa7f8cb);
  final source = TextEditingController(text: InkProgram.example);
  final prompt = TextEditingController();
  final token = TextEditingController();
  final model = TextEditingController();
  final endpoint = TextEditingController();
  String profile = 'codex';
  bool get codex => profile == 'codex';
  String? label, previous;
  late bool ai;
  bool settings = false;
  InkAgent? active;
  SharedPreferences? store;
  bool get coding => profile == 'zai-coding-cn' || profile == 'zai';
  static const note =
      TextStyle(color: Color(0xffb6cec3), fontSize: 13, height: 1.45);
  @override
  void initState() {
    super.initState();
    ai = widget.ai;
    settings = widget.modelsOnly;
    initDraft();
  }

  Future<void> initDraft() async {
    final saved = await SharedPreferences.getInstance();
    if (!mounted) return;
    store = saved;
    if (source.text == InkProgram.example && !busy) {
      source.text = saved.getString('ink.draft') ?? source.text;
      previous = saved.getString('ink.back');
      reset(slot);
      if (widget.compiled) await advance();
    }
    final id = saved.getString('ink.profile');
    if (!busy) await select(inkProviders.containsKey(id) ? id! : profile);
  }

  Future<void> select(String id) async {
    final preset = inkProviders[id]!;
    setState(() {
      profile = id;
      label = null;
      token.clear();
      endpoint.text = preset.$3;
      model.text = store?.getString('ink.model.$id') ?? preset.$2;
      message = null;
    });

    try {
      final value =
          await inkModel.invokeMethod<String>('status', {'profile': id});
      if (mounted && profile == id) setState(() => label = value);
    } on MissingPluginException {
      return;
    }
  }

  void replaceDraft(String next) {
    previous = source.text;
    store?.setString('ink.back', source.text);
    source.text = next;
    store?.setString('ink.draft', next);
    reset(slot);
  }

  Future<void> configure(bool clear) async {
    if (busy) return;
    setState(() => busy = true);
    try {
      if (codex && !clear) {
        if (model.text.trim().isEmpty) throw const FormatException('请输入模型名称');
        setState(() {
          settings = true;
          message = '请在系统浏览器登录 ChatGPT，完成后返回 Body';
        });
        label = await PhoneCodex.login(model.text.trim());
      } else {
        if (codex) PhoneCodex.cancel();
        if (coding && !clear) setState(() => message = '正在检查内置 Pi…');
        label = await inkModel.invokeMethod<String>(clear ? 'clear' : 'save', {
          'profile': profile,
          'token': token.text.trim(),
          'endpoint': endpoint.text.trim(),
          'model': model.text.trim()
        });
        token.clear();
      }
      await store?.setString('ink.profile', profile);
      await store?.setString('ink.model.$profile', model.text.trim());
      settings = clear || widget.modelsOnly;
      message = clear
          ? '已移除本机凭证'
          : widget.modelsOnly
              ? '已启用 ${inkProviders[profile]!.$1}'
              : null;
    } on PlatformException catch (e) {
      message = e.message;
    } on FormatException catch (e) {
      message = e.message.startsWith('已取消') ? e.message : '登录失败，请检查授权后重试';
    } catch (_) {
      message = '登录未完成，请检查网络、浏览器或本机 1455 端口后重试';
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  Future<void> generate() async {
    if (busy) return;
    if (label == null) {
      setState(() => settings = true);
      return;
    }
    if (prompt.text.trim().isEmpty) return;
    FocusScope.of(context).unfocus();
    final agent = InkAgent();
    setState(() {
      active = agent;
      busy = true;
      plan = null;
      bytes = null;
      message = '正在唤醒 Pi…';
    });
    try {
      final next = await agent.draw(
          profile, model.text.trim(), prompt.text.trim(), source.text, (s) {
        if (mounted) setState(() => message = s);
      });
      if (!mounted) return;
      replaceDraft(next);
      prompt.clear();
      message = '预览已更新 · 尚未写入 EE05';
    } on PlatformException catch (e) {
      message = e.message ?? '模型未响应';
      if (codex) settings = true;
      if (coding) settings = true;
    } on FormatException catch (e) {
      message = codex && e.source != null ? 'Codex 返回格式异常' : e.message;
    } catch (_) {
      message = codex ? 'Codex 连接失败，请检查网络或重新登录' : 'Pi 启动失败，请检查系统 WebView';
    } finally {
      if (mounted)
        setState(() {
          busy = false;
          active = null;
        });
    }
  }

  Widget link(String name, VoidCallback fn) => CupertinoButton(
      padding: const EdgeInsets.symmetric(horizontal: 6),
      onPressed: busy ? null : fn,
      child: Text(name, style: const TextStyle(color: mint, fontSize: 14)));
  Widget field(TextEditingController c, String hint, {bool secret = false}) =>
      Padding(
          padding: const EdgeInsets.only(bottom: 8),
          child: CupertinoTextField(
              controller: c,
              readOnly: busy,
              placeholder: hint,
              obscureText: secret,
              autocorrect: false,
              enableSuggestions: false,
              maxLength: secret ? 1024 : 512,
              style: const TextStyle(color: Color(0xffedfff5)),
              padding: const EdgeInsets.all(12),
              decoration: BoxDecoration(
                  color: const Color(0xff17342e),
                  borderRadius: BorderRadius.circular(14))));
  List<Widget> assistant() {
    final preset = inkProviders[profile]!;
    return [
      if (!widget.modelsOnly)
        Row(children: [
          const Icon(Icons.auto_awesome, color: mint, size: 18),
          Expanded(
              child: link(settings ? '收起模型设置' : preset.$1,
                  () => setState(() => settings = !settings))),
          if (previous != null) link('撤销', () => replaceDraft(previous!)),
          link('源码', () => setState(() => ai = false))
        ]),
      if (settings) ...[
        Wrap(children: [
          for (final entry in inkProviders.entries)
            link('${profile == entry.key ? "● " : ""}${entry.value.$1}',
                () => select(entry.key))
        ]),
        if (label != null)
          link('使用已保存的 $label', () async {
            await store?.setString('ink.profile', profile);
            if (mounted)
              setState(() {
                settings = widget.modelsOnly;
                message = '已启用 ${preset.$1}';
              });
          }),
        if (codex) ...[
          const Text('使用 ChatGPT 订阅的 Codex 额度。仅在系统浏览器登录，无需 API Key、电脑或 Termux。',
              style: note),
          if (label != null) link('退出本机登录', () => configure(true)),
          if (busy)
            CupertinoButton(
                onPressed: PhoneCodex.cancel,
                child: const Text('取消登录', style: note)),
        ] else if (coding) ...[
          Text(
              profile == 'zai'
                  ? 'Z.AI 国际套餐 · 仅使用 Coding Plan'
                  : '智谱国内套餐 · 仅使用 Coding Plan',
              style: note),
          if (label != null) link('移除 $label', () => configure(true)),
          field(token, 'Coding Plan API Key', secret: true),
          const Text('内置 Pi 会在本机启动。密钥加密保存，首次生成时验证套餐权限。', style: note),
        ] else ...[
          if (label != null) link('移除 $label', () => configure(true)),
          if (profile == 'custom')
            field(endpoint, '完整 HTTPS Chat Completions 地址')
          else
            Text(preset.$3, style: note),
          field(token, 'API Key · 仅在本机加密保存', secret: true)
        ],
        field(model, '模型 ID'),
        link(
            codex
                ? '用 ChatGPT 登录'
                : coding
                    ? '保存并启用套餐'
                    : '保存接口',
            () => configure(false)),
      ] else ...[
        Text(
            '${label ?? (codex ? "使用订阅额度" : coding ? "请先填写套餐 Key" : "请先配置接口")}  ·  需求和当前画稿会发给所选模型',
            style: note),
        const SizedBox(height: 8),
        field(prompt, '画一个眨眼的像素猫，保留边框'),
        if (codex && label == null)
          link('用 ChatGPT 登录', () => configure(false))
        else if (active != null)
          CupertinoButton(
              onPressed: active!.cancel, child: const Text('停止等待', style: note))
        else
          link('✦  生成黑白预览', generate),
      ],
      if (message != null && (active != null || settings || bytes == null))
        Text(message!, style: note),
    ];
  }

  int slot = 37;
  Uint8List? bytes;
  Map? plan;
  String? message;
  bool busy = false;
  bool get firmware => slot == 0;
  static const targets = {37: '今日 ELF', 34: '月历 ELF', 0: '整机固件'};
  @override
  void dispose() {
    for (final c in [prompt, token, model, endpoint]) {
      c.dispose();
    }
    source.dispose();
    super.dispose();
  }

  void reset(int next) => setState(() {
        slot = next;
        bytes = null;
        plan = null;
        message = null;
      });

  Future<void> advance() async {
    if (busy) return;
    FocusScope.of(context).unfocus();
    const channel = usbChannel;
    final payload = bytes, target = plan;
    setState(() {
      busy = true;
      message = payload == null
          ? '本机编译中…'
          : target == null
              ? '正在读取 EE05…'
              : firmware
                  ? '写入备用分区并等待重启确认，保持 USB 连接…'
                  : target['policy'] == 'owner'
                      ? '签名写入中…'
                      : '请按 EE05 屏幕提示长按 B2 确认，保持 USB 连接';
    });
    try {
      if (payload == null) {
        if (firmware) {
          final sdk = await rootBundle.load('assets/ee05.sdk');
          bytes = await compute(
              _linkInk, (source.text, Uint8List.sublistView(sdk)));
        } else {
          bytes = InkProgram.compile(source.text).elf();
        }
        message = '编译完成 · 还没有写入设备';
      } else if (target == null) {
        plan = await channel.invokeMapMethod('inkPlan', {'slot': slot});
        if (plan == null) throw const FormatException('没有读到设备信息');
        message = null;
      } else {
        final result = await channel.invokeMapMethod(
            firmware ? 'ee05FirmwareUpgrade' : 'inkInstall', {
          'plan': target,
          if (firmware) 'image': payload else 'elf': payload
        });
        if (firmware) {
          message = switch (result?['status']) {
            'applied' => '已确认重启 · ${result?['firmware']}',
            'rolled_back' => '启动验证失败，已回到 ${result?['firmware']}',
            _ => '未确认启动，请重新连接核对版本'
          };
        } else {
          final release = result?['releases']?['$slot'];
          message = release == null
              ? '未确认写入，请重新读取槽位'
              : '已读回版本 $release · 在设备上打开对应槽位查看';
        }
        plan = null;
      }
    } catch (e) {
      plan = null;
      message = e is PlatformException ? e.message ?? e.code : e.toString();
    } finally {
      if (mounted)
        setState(() {
          busy = false;
        });
    }
  }

  @override
  Widget build(BuildContext context) {
    if (widget.modelsOnly)
      return PopScope(
          canPop: !busy,
          child: CupertinoPageScaffold(
              backgroundColor: const Color(0xff071612),
              child: SafeArea(
                  child: ListView(padding: const EdgeInsets.all(18), children: [
                link('‹  Pi 大脑  /  模型与登录', () => Navigator.pop(context)),
                ...assistant(),
              ]))));
    InkProgram? program;
    String? error;
    try {
      program = InkProgram.compile(source.text);
    } on FormatException catch (e) {
      error = e.message;
    }
    final target = plan;
    final policy = target?['policy'];
    return PopScope(
        canPop: !busy,
        child: CupertinoPageScaffold(
            backgroundColor: const Color(0xff071612),
            child: SafeArea(
                child: Center(
                    child: ConstrainedBox(
                        constraints: const BoxConstraints(maxWidth: 540),
                        child: ListView(
                            padding: const EdgeInsets.symmetric(
                                horizontal: 16, vertical: 10),
                            children: [
                              Row(children: [
                                CupertinoButton(
                                    padding: EdgeInsets.zero,
                                    onPressed: busy
                                        ? null
                                        : () => Navigator.pop(context),
                                    child: const Icon(Icons.arrow_back,
                                        color: mint)),
                                const Expanded(
                                    child: Text('EE05  /  墨水工坊',
                                        style: TextStyle(
                                            color: mint,
                                            fontWeight: FontWeight.bold))),
                                CupertinoButton(
                                    padding: EdgeInsets.zero,
                                    onPressed: busy
                                        ? null
                                        : () {
                                            replaceDraft(InkProgram.example);
                                          },
                                    child: const Text('示例',
                                        style: TextStyle(color: mint)))
                              ]),
                              AspectRatio(
                                  aspectRatio: 800 / 480,
                                  child: program == null
                                      ? Center(
                                          child: Text(error!,
                                              style: const TextStyle(
                                                  color: Color(0xffffbf86))))
                                      : CustomPaint(
                                          painter: _InkPreview(program))),
                              const SizedBox(height: 14),
                              if (ai)
                                ...assistant()
                              else ...[
                                link(
                                    '✦ Pi 画图', () => setState(() => ai = true)),
                                const Text(
                                    '800 × 480    /    rect  左  上  宽  高  black 或 white',
                                    style:
                                        TextStyle(fontSize: 13, color: mint)),
                                const SizedBox(height: 8),
                                CupertinoTextField(
                                    controller: source,
                                    readOnly: busy,
                                    onChanged: (text) {
                                      reset(slot);
                                      if (text.length <= 8192)
                                        store?.setString('ink.draft', text);
                                    },
                                    autocorrect: false,
                                    enableSuggestions: false,
                                    keyboardType: TextInputType.multiline,
                                    style: const TextStyle(
                                        fontFamily: 'monospace',
                                        fontSize: 13,
                                        height: 1.5,
                                        color: Color(0xffd9eee3)),
                                    minLines: 6,
                                    maxLines: 8,
                                    decoration: const BoxDecoration(
                                        color: Color(0xff10271f))),
                                const SizedBox(height: 14),
                              ],
                              if (!ai || !settings) ...[
                                CupertinoSlidingSegmentedControl<int>(
                                    groupValue: slot,
                                    thumbColor: const Color(0xff275844),
                                    children: {
                                      for (final e in targets.entries)
                                        e.key: Padding(
                                            padding: const EdgeInsets.symmetric(
                                                vertical: 6),
                                            child: Text(e.value,
                                                style: const TextStyle(
                                                    color: mint, fontSize: 14)))
                                    },
                                    onValueChanged: (v) {
                                      if (!busy && v != null) reset(v);
                                    }),
                                const SizedBox(height: 10),
                                Text(
                                    firmware
                                        ? '需 USB 模式和已确认的 0.5.30–0.5.36 正式版或 0.5.36-rc1。写入备用分区，本地版启动后使用串口。重启时按住 B1 + B3 至少 3 秒可尝试返回原版。'
                                        : '需支持认主的基座，如 0.5.36、0.5.36-rc1 或本地版。请先停止正在运行的应用。',
                                    style: const TextStyle(
                                        color: Color(0xffadc6bb),
                                        fontSize: 14)),
                                if (bytes != null)
                                  Text(
                                      '${bytes!.length} B  ·  ${firmware ? ascii.decode(bytes!.sublist(48, 68)) : "Xtensa ELF"}',
                                      style: const TextStyle(
                                          color: mint, fontSize: 14)),
                                if (target != null && !busy)
                                  Text(
                                      'EE05 ${target["device"]}\n${firmware ? "当前 ${target["version"]} · 将覆盖备用固件，保留当前分区" : "${targets[slot]} · ${target["release"] == 0 ? "空槽" : "将覆盖版本 ${target["release"]}"}\n${policy == "bind" ? "将认这台手机为主人，卸载 App 会丢失密钥。" : policy == "guest" ? "其他主人，请在设备上授权本次写入。" : "由本机签名。"}"}',
                                      style: const TextStyle(
                                          color: Color(0xffffcc91))),
                                if (message != null && (!ai || bytes != null))
                                  Text(message!,
                                      style: const TextStyle(color: mint)),
                                const SizedBox(height: 12),
                                if (busy)
                                  const CupertinoActivityIndicator(color: mint)
                                else
                                  CupertinoButton(
                                      color: mint,
                                      onPressed: error == null ? advance : null,
                                      child: Text(
                                          bytes == null
                                              ? '本地编译'
                                              : target == null
                                                  ? '核对 USB 设备'
                                                  : firmware
                                                      ? '写入备用分区并重启'
                                                      : policy == 'bind'
                                                          ? '认主并安装'
                                                          : '签名并安装',
                                          style: const TextStyle(
                                              color: Color(0xff082219))))
                              ]
                            ]))))));
  }
}

class _InkPreview extends CustomPainter {
  final InkProgram program;
  _InkPreview(this.program);
  @override
  void paint(Canvas canvas, Size size) {
    canvas.scale(size.width / 800, size.height / 480);
    final paint = Paint()..isAntiAlias = false;
    for (final r in program.shapes) {
      paint.color = r.black ? const Color(0xff101813) : const Color(0xffedf2e8);
      canvas.drawRect(
          Rect.fromLTWH(
              r.x.toDouble(), r.y.toDouble(), r.w.toDouble(), r.h.toDouble()),
          paint);
    }
  }

  @override
  bool shouldRepaint(_InkPreview old) => program != old.program;
}
