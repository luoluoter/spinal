import 'dart:convert';

import '../brain/plan_usage.dart';
import '../models/codex_phone.dart';
import '../models/ink_agent.dart';

/// The macOS host implements the same channel as Android. Nothing here reads
/// credentials from other clients or saves them in user preferences.
class PiRuntime {
  static Future<String?> status(String profile) =>
      inkModel.invokeMethod<String>('status', {'profile': profile});

  static Future<String> save(String profile, String model,
      {String token = '', String url = ''}) async {
    final provider = inkProviders[profile];
    if (provider == null) throw const FormatException('请选择模型服务');
    model = model.trim();
    if (model.isEmpty ||
        model.length > 128 ||
        model.contains(RegExp(r'[\x00-\x20\x7f]'))) {
      throw const FormatException('请输入有效模型名称');
    }
    if (profile == 'codex') return PhoneCodex.login(model);
    if (token.trim().isEmpty) throw const FormatException('请输入 API Key');
    final label = await inkModel.invokeMethod<String>('save', {
      'profile': profile,
      'model': model,
      'token': token.trim(),
      'endpoint': profile == 'custom' ? url.trim() : provider.$3,
    });
    if (label == null) throw const FormatException('没有收到钥匙串保存结果');
    return label;
  }

  static Future<void> clear(String profile) async {
    if (profile == 'codex') cancelLogin();
    await inkModel.invokeMethod<void>('clear', {'profile': profile});
  }

  static void cancelLogin() => PhoneCodex.cancel();

  static Future<List<PlanWindow>> quota(String profile, String model) async {
    if (!const {'codex', 'zai-coding-cn', 'zai'}.contains(profile)) return [];
    final payload = profile == 'codex'
        ? await PhoneCodex.quota(model)
        : jsonDecode((await inkModel
            .invokeMethod<String>('quota', {'profile': profile}))!);
    return planWindows(profile, payload);
  }
}
