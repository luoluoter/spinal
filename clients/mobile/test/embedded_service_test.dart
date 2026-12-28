import 'dart:ffi';
import 'dart:io';

import 'package:body_mobile/desktop/embedded_service.dart';
import 'package:flutter_test/flutter_test.dart';

Future<void> _waitFor(bool Function() ready) async {
  for (var i = 0; i < 200; i++) {
    if (ready()) return;
    await Future<void>.delayed(const Duration(milliseconds: 20));
  }
  fail('Child process did not reach the expected state');
}

void main() {
  if (Platform.isWindows) return;
  late Directory temp;
  late Map<String, String> env;
  late File launched, stopped;

  setUp(() async {
    temp = await Directory.systemTemp.createTemp('Spinal App ');
    env = {
      'PATH': '/usr/bin:/bin',
      'HOME': temp.path,
      'TMPDIR': temp.path,
      'SPINAL_PROFILE_DIR': temp.path,
      'SPINAL_NO_DEVICE_WORKERS': '1',
    };
    launched = File('${temp.path}/started');
    stopped = File('${temp.path}/stopped');
  });
  tearDown(() => temp.delete(recursive: true));

  EmbeddedService service({
    Abi abi = Abi.macosArm64,
    Duration timeout = const Duration(seconds: 5),
  }) {
    final s = EmbeddedService.forTesting(
        runtime: temp, environment: env, abi: abi, timeout: timeout);
    addTearDown(s.dispose);
    return s;
  }

  Future<void> script(String body, {String arch = 'aarch64'}) async {
    final file = File('${temp.path}/$arch/bin/python3.12');
    await file.parent.create(recursive: true);
    await file.writeAsString(r'''#!/bin/sh
set -eu
[ "$1" = -IB ]
[ "$2" = "$SPINAL_PROFILE_DIR/source/spinal-cord/runtime/desktop_service.py" ]
echo "$#" >> "$SPINAL_PROFILE_DIR/started"
''' +
        body);
    expect((await Process.run('chmod', ['700', file.path])).exitCode, 0);
  }

  const waitForEof = r'''
read -r line || touch "$SPINAL_PROFILE_DIR/stopped"
''';

  test('refuses invalid profile overrides instead of using the default',
      () async {
    await script('exit 1');
    for (final value in ['', 'relative/profile']) {
      env['SPINAL_PROFILE_DIR'] = value;
      await expectLater(
          service().start(), throwsA(predicate((e) => '$e'.contains('绝对目录'))));
    }
    expect(launched.existsSync(), isFalse);
  });

  test('concurrent launches share the child and stop on stdin EOF', () async {
    await script(r'''
[ "$3" = --no-device-workers ]
dd if=/dev/zero bs=8192 count=64 >&2
echo SPINAL_READY
''' +
        waitForEof);
    final s = service();
    expect(s.running, isFalse);
    await Future.wait([s.start(), s.start()]);
    await s.start();
    expect(s.running, isTrue);
    expect(launched.readAsLinesSync(), ['3']);
    s.dispose();
    s.dispose();
    expect(s.running, isFalse);
    await _waitFor(stopped.existsSync);
    await expectLater(s.start(), throwsException);
  });

  test('Intel path and worker defaults survive a child exit and restart',
      () async {
    env['SPINAL_NO_DEVICE_WORKERS'] = '0';
    await script(r'''
echo SPINAL_READY
while [ ! -f "$SPINAL_PROFILE_DIR/stopped" ]; do sleep 0.03; done
''', arch: 'x86_64');
    final s = service(abi: Abi.macosX64);
    await s.start();
    expect(s.running, isTrue);
    await stopped.create();
    await _waitFor(() => !s.running);
    await stopped.delete();
    await script('echo SPINAL_READY\n' + waitForEof, arch: 'x86_64');
    await s.start();
    expect(launched.readAsLinesSync(), ['2', '2']);
    s.dispose();
    await _waitFor(stopped.existsSync);
  });

  test('rejects failed launch without echoing paths, stdout or stderr',
      () async {
    final s = service();
    final safeError = throwsA(isA<Exception>().having(
        (e) => e.toString(),
        'message',
        allOf(contains('脊髓'), isNot(contains(temp.path)),
            isNot(contains('private')))));
    await expectLater(s.start(), safeError);
    for (final refusal in ['echo SPINAL_UNAVAILABLE', 'exit 1']) {
      await script('echo private >&2\necho private\n$refusal\nexit 1');
      await expectLater(s.start(), safeError);
      expect(s.running, isFalse);
    }
  });

  test('timeout closes the waiting child before allowing another launch',
      () async {
    await script(waitForEof);
    final s = service(timeout: const Duration(milliseconds: 250));
    await expectLater(
        s.start(), throwsA(predicate((e) => '$e'.contains('超时'))));
    expect(s.running, isFalse);
    expect(stopped.existsSync(), isTrue);
  });

  test('dispose during startup cancels the pending operation', () async {
    await script(waitForEof);
    final s = service();
    final pending = expectLater(s.start(), throwsException);
    await _waitFor(launched.existsSync);
    s.dispose();
    await pending;
    expect(stopped.existsSync(), isTrue);
    expect(s.running, isFalse);
  });
}
