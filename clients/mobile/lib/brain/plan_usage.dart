typedef PlanWindow = ({String label, double left, DateTime? reset});
List<PlanWindow> planWindows(String profile, Map payload) {
  final result = <PlanWindow>[];
  void add(String label, dynamic used, dynamic time, {bool seconds = false}) {
    if (used is! num || !used.isFinite || used < 0 || used > 100) return;
    final ms =
        time is num && time.isFinite ? time.toInt() * (seconds ? 1000 : 1) : 0;
    result.add((
      label: label,
      left: 100.0 - used,
      reset: ms > 0 && ms < 8640000000000000
          ? DateTime.fromMillisecondsSinceEpoch(ms)
          : null
    ));
  }

  if (profile == 'codex') {
    final rate = payload['rate_limit'];
    if (rate is Map) {
      for (final key in ['primary_window', 'secondary_window']) {
        final w = rate[key];
        if (w is! Map) continue;
        final label = switch (w['limit_window_seconds']) {
          18000 => '5 小时',
          604800 => '每周',
          86400 => '每日',
          _ => key == 'primary_window' ? '主额度' : '次额度'
        };
        add(label, w['used_percent'], w['reset_at'], seconds: true);
      }
    }
  } else if (['zai', 'zai-coding-cn'].contains(profile) &&
      payload['success'] != false) {
    final limits = payload['data'] is Map ? payload['data']['limits'] : null;
    if (limits is List) {
      for (final w in limits.whereType<Map>()) {
        if (w['type'] != 'TOKENS_LIMIT') continue;
        final label = switch (w['unit']) {
          3 => '${w["number"] is int && w["number"] > 0 ? w["number"] : 5} 小时',
          6 => '每周',
          _ => '套餐'
        };
        add(label, w['percentage'], w['nextResetTime']);
      }
    }
  }
  return result;
}
