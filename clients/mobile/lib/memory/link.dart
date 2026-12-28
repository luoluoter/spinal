import 'dart:convert';

/// A QR authorizes one short exchange, never an MCP address or a URL to open.
class ExchangeCode {
  final String host, pin, code;
  final int port;
  const ExchangeCode._(this.host, this.port, this.pin, this.code);

  factory ExchangeCode.parse(String raw) {
    const invalid = FormatException('请扫电脑神经地图里「海马体」生成的配对码');
    if (raw.length > 1024) throw invalid;
    try {
      final data = jsonDecode(raw);
      if (data is! Map ||
          data['kind'] != 'spinal-memory' ||
          data['v'] != 1 ||
          data['port'] is! int ||
          data['host'] is! String ||
          data['pin'] is! String ||
          data['code'] is! String) throw invalid;
      final host = data['host'] as String;
      final port = data['port'] as int;
      final ip = host.split('.').map(int.parse).toList();
      if (ip.length != 4 ||
          ip.join('.') != host ||
          ip.any((v) => v < 0 || v > 255) ||
          !(ip.first == 10 ||
              ip[0] == 192 && ip[1] == 168 ||
              ip[0] == 172 && ip[1] >= 16 && ip[1] <= 31) ||
          port < 1024 ||
          port > 65535 ||
          !RegExp(r'^[0-9a-f]{64}$').hasMatch(data['pin']) ||
          !RegExp(r'^[A-Za-z0-9_-]{43}$').hasMatch(data['code'])) throw invalid;
      return ExchangeCode._(host, port, data['pin'], data['code']);
    } catch (_) {
      throw invalid; // Do not put QR contents into exceptions or telemetry.
    }
  }
}

typedef ExchangePost = Future<Map> Function(ExchangeCode target, String path,
    Map<String, Object> payload, String? token);

/// The peer explicitly declined the request. A timeout has no such guarantee.
class ExchangeRefused extends FormatException {
  final int status;
  const ExchangeRefused(this.status, String message) : super(message);
}
