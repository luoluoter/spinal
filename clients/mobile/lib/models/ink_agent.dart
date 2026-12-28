import 'dart:async';
import 'dart:convert';
import 'package:flutter/foundation.dart'
    show defaultTargetPlatform, TargetPlatform;
import 'package:flutter/services.dart';
import 'package:webview_flutter/webview_flutter.dart';
import '../compiler/ee05_compiler.dart';
import '../compiler/lcd147_compiler.dart';
import 'codex_unavailable.dart' if (dart.library.io) 'codex_phone.dart';

const inkModel = MethodChannel('body/ink_model');
const inkProviders = {
  'codex': ('ChatGPT · Codex', 'gpt-6-sol', ''),
  'zai-coding-cn': ('智谱 Coding Plan', 'glm-5.3', ''),
  'zai': ('Z.AI Coding Plan', 'glm-5.3', ''),
  'glm': (
    '智谱普通 API · 按量',
    'glm-4.7',
    'https://open.bigmodel.cn/api/paas/v4/chat/completions'
  ),
  'openai': (
    'OpenAI API',
    'gpt-4.1-mini',
    'https://api.openai.com/v1/chat/completions'
  ),
  'custom': ('其他兼容接口', '', ''),
};

/// Only the bundled script runs here. The model returns data, never JS.
class InkAgent {
  final _result = Completer<String>();
  WebViewController? _web;
  int _turns = 0;

  void cancel() {
    if (!_result.isCompleted)
      _result.completeError(const FormatException('已停止，保留当前画稿'));
  }

  Future<String> draw(String profile, String model, String prompt,
      String source, void Function(String) status,
      {bool brain = false, bool lcd = false}) async {
    void validate(String text) {
      if (lcd) {
        LcdPanel.parse(text).elf();
      } else {
        InkProgram.compile(text).elf();
      }
    }

    final web = _web = WebViewController();
    Future<void> handle(JavaScriptMessage event) async {
      if (_result.isCompleted) return;
      try {
        final msg = jsonDecode(event.message);
        final value = msg['data'];
        String reply;
        switch (msg['kind']) {
          case 'ready':
            final args = jsonEncode({
              'prompt': prompt,
              'source': source,
              'brain': brain,
              'lcd': lcd
            });
            await web.runJavaScript('window.draw($args);void 0');
            return;
          case 'model':
            if (++_turns > 2) throw const FormatException('已达重试上限');
            status(brain
                ? (_turns == 1 ? 'Pi 正在分析器官能力…' : 'Pi 正在修正任务参数…')
                : _turns == 1
                    ? 'Pi 正在绘制…'
                    : '正在修正画稿…');
            reply = profile == "codex"
                ? await PhoneCodex.generate(model, value)
                : (await inkModel.invokeMethod<String>('generate', {
                    'profile': profile,
                    'model': model,
                    'messages': jsonEncode(value)
                  }))!;
          case 'plan':
            status('核对任务参数');
            if (!brain) throw const FormatException('任务不匹配');
            try {
              parsePlan(value);
              reply = '';
            } on FormatException {
              reply = '请输出单个有效 JSON 任务';
            }
          case 'compile':
            status('本机检查图形…');
            try {
              validate(value as String);
              reply = '';
            } on FormatException catch (e) {
              reply = e.message;
            }
          case 'done':
            if (brain) {
              parsePlan(value);
            } else {
              validate(value as String);
            }
            _result.complete(value);
            return;
          case 'error':
            throw FormatException(value as String);
          default:
            throw const FormatException('Pi 返回未知指令');
        }
        if (!_result.isCompleted)
          await web.runJavaScript('window.reply(${jsonEncode(reply)});void 0');
      } catch (e) {
        if (!_result.isCompleted) _result.completeError(e);
      }
    }

    Future<void> start() async {
      try {
        final script = await rootBundle.loadString('assets/ink_pi.js');
        await web.setJavaScriptMode(JavaScriptMode.unrestricted);
        await web.addJavaScriptChannel('BodyInk', onMessageReceived: handle);
        // WKWebView asks permission for loadHtmlString's own blank frame.
        // Allow that bootstrap once. External and subsequent navigation is blocked.
        var bootstrap = defaultTargetPlatform == TargetPlatform.macOS;
        await web
            .setNavigationDelegate(NavigationDelegate(onNavigationRequest: (r) {
          if (bootstrap && r.isMainFrame && r.url == 'about:blank') {
            bootstrap = false;
            return NavigationDecision.navigate;
          }
          return NavigationDecision.prevent;
        }, onPageFinished: (_) async {
          if (_result.isCompleted) return;
          try {
            if (defaultTargetPlatform == TargetPlatform.macOS) {
              // Earlier system WebKit lacks structuredClone. Pi's validated
              // tool arguments here are JSON only.
              await web.runJavaScript(
                  'globalThis.structuredClone ??= value => JSON.parse(JSON.stringify(value)); void 0');
            }
            await web.runJavaScript(script);
          } catch (e) {
            if (!_result.isCompleted) _result.completeError(e);
          }
        }));
        await web.loadHtmlString(
            '''<!doctype html><meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-eval'">''');
      } catch (e) {
        if (!_result.isCompleted) _result.completeError(e);
      }
    }

    unawaited(start());
    try {
      return await _result.future.timeout(const Duration(seconds: 190),
          onTimeout: () {
        cancel();
        throw const FormatException('等待超时，画稿未改动');
      });
    } finally {
      await _web?.removeJavaScriptChannel('BodyInk');
      _web = null;
    }
  }
}

Map parsePlan(String text) {
  final a = jsonDecode(text);
  if (a is! Map || text.length > 4096) throw const FormatException('任务格式异常');
  bool id(String k) =>
      a[k] is String && RegExp(r'^[a-zA-Z0-9_./:@-]{1,128}$').hasMatch(a[k]);
  final valid = switch (a['action']) {
    'usb' => a['slot'] is int && ['start', 'stop'].contains(a['operation']),
    'answer' => a['text'] is String,
    'inventory' || 'develop' => true,
    'invoke' => id('organ_id') && id('capability') && a['arguments'] is Map,
    'install' => id('organ_id') && id('item_id'),
    _ => false
  };
  if (!valid) throw const FormatException('不支持的任务');
  return a;
}
