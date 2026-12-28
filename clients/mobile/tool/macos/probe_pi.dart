// Build in a scratch copy with flutter build macos --debug --target tool/macos/probe_pi.dart.
// Run the resulting executable directly. This uses the real WKWebView and
// packaged Pi core. Only the model response is substituted and no key is read.
import 'dart:io';
import 'dart:convert';
import 'package:body_mobile/models/ink_agent.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter_test/flutter_test.dart';

Future<void> main() async {
  TestWidgetsFlutterBinding.ensureInitialized();
  final messenger =
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger;
  runApp(const SizedBox.shrink());
  try {
    for (final response in [
      '{"action":"inventory"}',
      'paper white',
      'paper 000033'
    ]) {
      var calls = 0;
      messenger.setMockMethodCallHandler(inkModel, (call) async {
        if (call.method != 'generate' || call.arguments['profile'] != 'offline')
          throw StateError('Unexpected request');
        final messages = jsonDecode(call.arguments['messages']);
        if (messages.length != 2 + calls * 2)
          throw StateError('Missing correction');
        calls++;
        return calls == 1 ? 'invalid' : response;
      });
      final output = await InkAgent()
          .draw('offline', 'test', '检查任务', '{}', debugPrint,
              brain: response.startsWith('{'), lcd: response.endsWith('000033'))
          .timeout(const Duration(seconds: 15));
      if (output != response || calls != 2)
        throw StateError('Pi failed to correct the candidate');
    }
    debugPrint('Pi on macOS passed.');
    exit(0);
  } catch (error) {
    debugPrint('Pi on macOS failed: $error');
    exit(1);
  }
}
