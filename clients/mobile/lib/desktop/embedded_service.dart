import 'dart:async';
import 'dart:convert';
import 'dart:ffi';
import 'dart:io';

/// Owns only the MCP process launched from this app bundle. The runtime locks
/// the profile and binds its registered port before starting device workers.
/// LocalSpinal still verifies the live identity before any device operation.
class EmbeddedService {
  EmbeddedService()
      : _runtime = File(Platform.resolvedExecutable)
            .parent
            .parent
            .uri
            .resolve('Resources/SpinalRuntime/'),
        _abi = Abi.current(),
        _environment = Platform.environment,
        _timeout = const Duration(seconds: 30);

  /// A separate bundle and environment keep subprocess tests off the user's
  /// devices and profile. Production never takes a runtime path from settings.
  EmbeddedService.forTesting({
    required Directory runtime,
    required Map<String, String> environment,
    Abi abi = Abi.macosArm64,
    Duration timeout = const Duration(seconds: 5),
  })  : _runtime = runtime.absolute.uri,
        _abi = abi,
        _environment = Map.unmodifiable(environment),
        _timeout = timeout;

  final Uri _runtime;
  final Abi _abi;
  final Map<String, String> _environment;
  final Duration _timeout;
  Future<void>? _starting;
  _Child? _child;
  bool _disposed = false;

  bool get running => !_disposed && (_child?.running ?? false);

  Future<void> start() {
    if (_disposed) return Future.error(Exception('本机连接已关闭'));
    if (running) return Future.value();
    return _starting ??= _launch().whenComplete(() => _starting = null);
  }

  Future<void> _launch() async {
    final architecture = switch (_abi) {
      Abi.macosArm64 => 'aarch64',
      Abi.macosX64 => 'x86_64',
      _ => throw Exception('本机脊髓当前支持 macOS'),
    };
    final root = _environment['SPINAL_PROFILE_DIR'] ?? _environment['HOME'];
    if (root == null || !root.startsWith('/')) {
      throw Exception('请为机体指定绝对目录');
    }
    final Process process;
    try {
      process = await Process.start(
        _runtime.resolve('$architecture/bin/python3.12').toFilePath(),
        [
          '-IB',
          _runtime
              .resolve('source/spinal-cord/runtime/desktop_service.py')
              .toFilePath(),
          if (_environment['SPINAL_NO_DEVICE_WORKERS'] == '1')
            '--no-device-workers',
        ],
        workingDirectory: _runtime.toFilePath(),
        environment: _environment,
        includeParentEnvironment: false,
      );
    } catch (_) {
      throw Exception('无法启动内置脊髓，请检查应用是否完整');
    }

    final child = _child = _Child(process);
    try {
      if (_disposed) throw Exception('本机连接已关闭');
      final ready = await child.ready.future.timeout(_timeout);
      if (_disposed) throw Exception('本机连接已关闭');
      if (!ready || !child.running) {
        throw Exception('本机脊髓未启动，请检查机体登记和端口占用');
      }
    } on TimeoutException {
      throw Exception('本机脊髓启动超时，请稍后重试');
    } finally {
      if (!running) await child.stop();
    }
  }

  void dispose() {
    _disposed = true;
    unawaited(_child?.stop());
  }
}

class _Child {
  _Child(this.process) {
    // Never expose service logs, including file paths or credentials, to UI.
    process.stderr.drain<void>().ignore();
    process.stdout
        .transform(const Utf8Decoder(allowMalformed: true))
        .transform(const LineSplitter())
        .listen((line) {
      if (ready.isCompleted) return;
      if (line == 'SPINAL_READY') {
        running = true;
        ready.complete(true);
      } else if (line == 'SPINAL_UNAVAILABLE') {
        _reject();
      }
    }, onError: (Object _) => _reject(), onDone: _reject);
    process.exitCode.then((_) {
      running = false;
      _reject();
    });
  }

  final Process process;
  final ready = Completer<bool>();
  bool running = false;
  Future<void>? _stopping;

  void _reject() {
    if (!ready.isCompleted) ready.complete(false);
  }

  Future<void> stop() => _stopping ??= _close();

  Future<void> _close() async {
    running = false;
    _reject();
    // EOF is also the shutdown path when macOS terminates the parent app.
    process.stdin.close().ignore();
    try {
      await process.exitCode.timeout(const Duration(seconds: 3));
    } on TimeoutException {
      process.kill(ProcessSignal.sigkill);
      await process.exitCode;
    }
  }
}
