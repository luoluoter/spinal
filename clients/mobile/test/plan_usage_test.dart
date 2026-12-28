import 'package:body_mobile/brain/plan_usage.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('GLM keeps token windows separate and skips tool quotas', () {
    final data = {
      'data': {
        'limits': [
          {'type': 'TIME_LIMIT', 'unit': 3, 'percentage': 3},
          {
            'type': 'TOKENS_LIMIT',
            'unit': 3,
            'number': 5,
            'percentage': 72,
            'nextResetTime': 1800000000000
          },
          {'type': 'TOKENS_LIMIT', 'unit': 6, 'percentage': 100},
          {'type': 'TOKENS_LIMIT', 'unit': 6, 'percentage': -1},
        ]
      }
    };
    for (final provider in ['zai', 'zai-coding-cn']) {
      final rows = planWindows(provider, data);
      expect(rows.map((w) => w.left), [28, 0]);
      expect(rows.first.reset!.millisecondsSinceEpoch, 1800000000000);
      expect(rows.last.label, '每周');
    }
    expect(planWindows('glm', data), isEmpty);
  });
  test('Codex converts Unix seconds and never assumes missing usage is zero',
      () {
    final rows = planWindows('codex', {
      'rate_limit': {
        'primary_window': {
          'used_percent': 0,
          'reset_at': 1800000000,
          'limit_window_seconds': 18000
        },
        'secondary_window': {'limit_window_seconds': 604800}
      }
    });
    expect(rows.single.left, 100);
    expect(rows.single.reset!.millisecondsSinceEpoch, 1800000000000);
    expect(planWindows('codex', {}), isEmpty);
  });
}
