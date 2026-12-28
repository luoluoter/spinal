import 'dart:io';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('mobile features keep their dependency direction', () {
    const allowed = <String, Set<String>>{
      'desktop': {'map', 'brain', 'models', 'phone', 'compiler'},
      'main.dart': {
        'desktop',
        'shell',
        'devices',
        'preview',
        'phone',
        'shared'
      },
      'shell': {
        'brain',
        'memory',
        'map',
        'workshop',
        'models',
        'devices',
        'shared',
        'preview'
      },
      'brain': {'map', 'models', 'workshop', 'compiler', 'memory'},
      'memory': {},
      'workshop': {'models', 'compiler', 'devices'},
      'models': {'compiler'},
      'devices': {'shared'},
      'shared': {},
      'compiler': {},
      'preview': {},
      'map': {},
      'phone': {},
    };
    final root = Directory('lib').absolute.uri;
    final directives = RegExp(
        r'''^\s*(import|export|part(?: of)?)\s+([^;]+);''',
        multiLine: true);
    final paths = RegExp(r"""['"]([^'"]+\.dart)['"]""");
    for (final source
        in Directory('lib').listSync(recursive: true).whereType<File>()) {
      if (!source.path.endsWith('.dart')) continue;
      final from = source.absolute.uri;
      String feature(Uri file) =>
          file.pathSegments[root.pathSegments.length - 1];
      final module = feature(from);
      expect(allowed, contains(module), reason: source.path);
      for (final directive
          in directives.allMatches(source.readAsStringSync())) {
        for (final match in paths.allMatches(directive[2]!)) {
          final path = match[1]!;
          if (path.startsWith('package:') &&
              !path.startsWith('package:body_mobile/')) continue;
          final dest = path.startsWith('package:')
              ? root.resolve(path.substring('package:body_mobile/'.length))
              : from.resolve(path);
          final reason = '${source.path} → $path';
          expect(dest.path, startsWith(root.path), reason: reason);
          final target = feature(dest);
          if (module == target) continue;
          expect(directive[1], isNot(startsWith('part')), reason: reason);
          expect(allowed[module], contains(target), reason: reason);
        }
      }
    }
  });
}
