// ignore: deprecated_member_use
import 'package:flutter/cupertino.dart';
import 'package:flutter/services.dart';

import '../brain/pi_brain.dart' show PlanOrbit;
import '../map/sky.dart';
import '../models/ink_agent.dart' show inkProviders;
import 'pi_runtime.dart';

/// Selecting a provider inspects only its local configuration. A separate
/// action activates it, so browsing never silently changes billing providers.
class PiSettings extends StatefulWidget {
  const PiSettings(
      {super.key,
      required this.accent,
      required this.profile,
      required this.model,
      required this.onChanged});
  final Color accent;
  final String profile, model;
  final void Function(String profile, String model, bool connected) onChanged;
  @override
  State<PiSettings> createState() => _PiSettingsState();
}

class _PiSettingsState extends State<PiSettings> {
  final model = TextEditingController(),
      token = TextEditingController(),
      url = TextEditingController();
  String provider = 'zai-coding-cn';
  String? label, note;
  int sequence = 0;
  bool busy = false,
      editing = false,
      removing = false,
      login = false,
      shown = false,
      checking = false;
  bool get codex => provider == 'codex';
  bool get plan => codex || provider == 'zai' || provider == 'zai-coding-cn';
  Color get glow => widget.accent;
  String get keyModel => label?.split(' · ').last ?? model.text.trim();

  @override
  void initState() {
    super.initState();
    select(widget.profile);
  }

  @override
  void didUpdateWidget(PiSettings oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.profile != widget.profile &&
        provider != widget.profile &&
        !busy) select(widget.profile);
  }

  @override
  void dispose() {
    if (login) PiRuntime.cancelLogin();
    token.dispose();
    model.dispose();
    url.dispose();
    super.dispose();
  }

  Future<void> select(String id) async {
    if (busy) return;
    final attempt = ++sequence;
    setState(() {
      provider = inkProviders.containsKey(id) ? id : 'zai-coding-cn';
      final preset = inkProviders[provider]!;
      removing = editing = shown = false;
      label = note = null;
      checking = true;
      token.clear();
      url.text = preset.$3;
      model.text = provider == widget.profile && widget.model.isNotEmpty
          ? widget.model
          : preset.$2;
    });
    try {
      final saved = await PiRuntime.status(provider);
      if (!mounted || sequence != attempt) return;
      setState(() {
        label = saved;
        if (saved != null) model.text = keyModel;
        editing = saved == null;
      });
    } catch (_) {
      if (mounted && attempt == sequence)
        setState(() => note = '无法读取本机钥匙串，请检查授权后重试。');
    } finally {
      if (mounted && attempt == sequence) setState(() => checking = false);
    }
  }

  Future<void> save({bool clear = false}) async {
    if (busy || checking) return;
    final selected = model.text.trim();
    setState(() {
      login = codex && !clear;
      busy = true;
      shown = false;
      note = login ? '请在系统浏览器登录 ChatGPT，完成后返回 Spinal。' : null;
    });
    try {
      if (clear) {
        await PiRuntime.clear(provider);
      } else {
        label = await PiRuntime.save(provider, selected,
            token: token.text, url: url.text);
      }
      if (!mounted) return;
      setState(() {
        removing = false;
        editing = clear;
        token.clear();
        if (clear) label = null;
        note = clear
            ? '已移除本机凭据。'
            : codex
                ? '已登录 ChatGPT。'
                : '已保存到本机钥匙串，下次任务会使用这个模型。';
      });
      if (!clear || widget.profile == provider)
        widget.onChanged(provider, selected, !clear);
    } on PlatformException catch (e) {
      if (mounted) setState(() => note = e.message ?? '模型设置失败，请重试。');
    } on FormatException catch (e) {
      if (mounted)
        setState(() => note = codex ? 'ChatGPT 登录未完成，可重新登录。' : e.message);
    } catch (_) {
      if (mounted)
        setState(() => note = codex ? '登录未完成，请检查网络和本机回调端口。' : '未完成设置，请重试。');
    } finally {
      if (mounted)
        setState(() {
          busy = false;
          login = false;
        });
    }
  }

  Widget command(String name, VoidCallback action, {Color? color}) =>
      CupertinoButton(
          minimumSize: const Size(0, 34),
          padding: EdgeInsets.zero,
          onPressed: busy || checking ? null : action,
          child: Text(name,
              style: TextStyle(
                  color: color ?? glow,
                  fontWeight: FontWeight.w600,
                  fontSize: 13)));
  Widget service(String id, String name) {
    final selected = provider == id;
    return Semantics(
        selected: selected,
        child: CupertinoButton(
            minimumSize: const Size(0, 32),
            padding: const EdgeInsets.symmetric(horizontal: 4),
            onPressed: busy ? null : () => select(id),
            child: Row(mainAxisSize: MainAxisSize.min, children: [
              if (selected) ...[
                Icon(CupertinoIcons.smallcircle_fill_circle,
                    size: 12, color: glow),
                const SizedBox(width: 4)
              ],
              Text(name,
                  style:
                      TextStyle(color: selected ? glow : mist, fontSize: 12.5))
            ])));
  }

  Widget field(TextEditingController c, String hint, {bool secret = false}) =>
      Padding(
          padding: const EdgeInsets.only(top: 8),
          child: CupertinoTextField(
              controller: c,
              placeholder: hint,
              obscureText: secret,
              enabled: !busy,
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 9),
              style: const TextStyle(color: paper, fontSize: 13),
              placeholderStyle: const TextStyle(color: mist, fontSize: 13),
              autocorrect: false,
              enableSuggestions: false,
              enableIMEPersonalizedLearning: false,
              decoration: BoxDecoration(
                  color: glow.withValues(alpha: .055),
                  borderRadius: BorderRadius.circular(11),
                  border: Border.all(color: glow.withValues(alpha: .25)))));
  Widget hint(String text, {Color color = mist}) => Padding(
      padding: const EdgeInsets.only(top: 6, bottom: 4),
      child: Text(text,
          style: TextStyle(color: color, fontSize: 12.5, height: 1.45)));

  @override
  Widget build(BuildContext context) {
    final active = provider == widget.profile && widget.model == keyModel;
    return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        mainAxisSize: MainAxisSize.min,
        children: [
          Wrap(spacing: 5, children: [
            service('zai-coding-cn', '智谱套餐'),
            service('zai', 'Z.AI 套餐'),
            service('codex', 'ChatGPT'),
          ]),
          Wrap(spacing: 5, children: [
            service('glm', '智谱 API'),
            service('openai', 'OpenAI API'),
            service('custom', '自定义'),
          ]),
          const SizedBox(height: 8),
          Text(inkProviders[provider]!.$1,
              style: const TextStyle(
                  color: paper, fontSize: 15, fontWeight: FontWeight.w600)),
          if (checking)
            CupertinoActivityIndicator(color: glow)
          else if (editing) ...[
            hint(
                codex
                    ? '使用自己的 ChatGPT 订阅，授权后返回这里。'
                    : plan
                        ? '填写对应地区的 Coding Plan 密钥，套餐失败时不会转为按量计费。'
                        : '使用独立 API 密钥，费用由所选服务计收。',
                color: plan ? mist : gold),
            if (provider == 'custom')
              field(url, '完整 HTTPS Chat Completions 地址'),
            field(model, '模型 ID'),
            if (!codex) field(token, 'API Key · 仅存本机钥匙串', secret: true),
            if (login)
              CupertinoButton(
                  padding: EdgeInsets.zero,
                  onPressed: PiRuntime.cancelLogin,
                  child:
                      Text('取消登录', style: TextStyle(color: glow, fontSize: 13)))
            else
              Wrap(spacing: 15, children: [
                command(codex ? '登录 ChatGPT' : '保存并启用', save),
                if (label != null)
                  command('取消', () => select(provider), color: mist)
              ])
          ] else if (label != null) ...[
            hint((active ? '当前使用  ·  ' : '已保存  ·  ') + label!),
            if (removing) ...[
              hint('仅移除这台 Mac 上的凭据。再次使用时需要重新授权。'),
              Wrap(spacing: 15, children: [
                command('确认移除', () => save(clear: true), color: rose),
                command('取消', () => setState(() => removing = false))
              ])
            ] else ...[
              Wrap(spacing: 15, children: [
                if (!active)
                  command('设为当前模型',
                      () => widget.onChanged(provider, keyModel, true)),
                command(
                    '更换配置',
                    () => setState(() {
                          editing = true;
                          shown = false;
                          note = null;
                        })),
                command(
                    '移除凭据',
                    () => setState(() {
                          removing = true;
                          shown = false;
                          note = null;
                        }),
                    color: mist),
              ]),
              if (plan) ...[
                Align(
                    alignment: Alignment.centerLeft,
                    child: command(shown ? '收起额度' : '查看剩余额度',
                        () => setState(() => shown = !shown))),
                if (shown)
                  PlanOrbit(provider, keyModel, glow == jade, sequence),
              ]
            ],
          ] else
            Align(
                alignment: Alignment.centerLeft,
                child: command('重试', () => select(provider))),
          if (busy) CupertinoActivityIndicator(color: glow),
          if (note != null)
            Semantics(liveRegion: true, child: hint(note!, color: glow)),
        ]);
  }
}
