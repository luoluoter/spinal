import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:shared_preferences/shared_preferences.dart';

typedef MobileInvoke = Future<Map<String, Object>> Function(
    String, Map<String, dynamic>);

class MobileOrgan {
  static const port = 17889;
  static const _identityKey = 'mobile_organ_id';

  MobileOrgan._(this.id, this._server, this._invoke, this._onTopology);

  final String id;
  final HttpServer _server;
  final MobileInvoke _invoke;
  final void Function(Map<String, dynamic>) _onTopology;
  InternetAddress? _spinalPeer;
  bool _pending = false;
  bool visible = true;

  static Future<MobileOrgan> start(
    MobileInvoke invoke,
    void Function(Map<String, dynamic>) onTopology,
  ) async {
    final preferences = SharedPreferencesAsync();
    var id = await preferences.getString(_identityKey);
    if (id == null) {
      final random = Random.secure();
      final suffix = List.generate(
        16,
        (_) => random.nextInt(256).toRadixString(16).padLeft(2, '0'),
      ).join();
      id = 'mobile-$suffix';
      await preferences.setString(_identityKey, id);
    }

    final server = await HttpServer.bind(InternetAddress.anyIPv4, port);
    final organ = MobileOrgan._(id, server, invoke, onTopology);
    server.listen(organ._respond);
    return organ;
  }

  Future<void> _respond(HttpRequest request) async {
    if (request.method == 'POST' && request.uri.path == '/v1/topology') {
      await _respondTopology(request);
      return;
    }
    if (request.method == 'POST' && request.uri.path == '/v1/invoke') {
      await _respondInvoke(request);
      return;
    }
    final response = request.response;
    if (request.method != 'GET' || request.uri.path != '/health') {
      response.statusCode = HttpStatus.notFound;
    } else if (!visible) {
      response.statusCode = HttpStatus.serviceUnavailable;
    } else {
      _spinalPeer = request.connectionInfo?.remoteAddress;
      response.headers.contentType = ContentType.json;
      response.write(jsonEncode({
        'kind': 'mobile',
        'organ_id': id,
        'version': 1,
        'topology_snapshot': true,
        if (Platform.isAndroid) 'usb_debug': true,
      }));
    }
    response.close();
  }

  Future<void> _respondTopology(HttpRequest request) async {
    final response = request.response;
    try {
      if (!visible ||
          _spinalPeer == null ||
          request.connectionInfo?.remoteAddress != _spinalPeer) {
        response.statusCode = HttpStatus.forbidden;
        return;
      }
      if (request.contentLength <= 0 || request.contentLength > 1000000) {
        throw const FormatException('拓扑大小无效');
      }
      final body = jsonDecode(await utf8.decoder
          .bind(request)
          .join()
          .timeout(const Duration(seconds: 3)));
      if (body is! Map<String, dynamic> || body['organ_id'] != id) {
        throw const FormatException('手机器官标识无效');
      }
      final snapshot = body['snapshot'];
      if (snapshot is! Map<String, dynamic> ||
          snapshot['topology'] is! Map ||
          snapshot['devices'] is! List ||
          snapshot['capability_organs'] is! List) {
        throw const FormatException('脊髓拓扑格式无效');
      }
      _onTopology(snapshot);
      response.statusCode = HttpStatus.noContent;
    } on FormatException {
      response.statusCode = HttpStatus.badRequest;
    } on TimeoutException {
      response.statusCode = HttpStatus.requestTimeout;
    } finally {
      await response.close();
    }
  }

  Future<void> _respondInvoke(HttpRequest request) async {
    final response = request.response;
    response.headers.contentType = ContentType.json;
    if (!visible || _pending) {
      response.statusCode =
          visible ? HttpStatus.conflict : HttpStatus.serviceUnavailable;
      response.write(jsonEncode({'error': visible ? '手机正在处理请求' : '请打开手机器官模式'}));
      await response.close();
      return;
    }

    _pending = true;
    try {
      if (request.contentLength <= 0 || request.contentLength > 1400000) {
        throw const FormatException('请求大小无效');
      }
      final body = jsonDecode(await utf8.decoder
          .bind(request)
          .join()
          .timeout(const Duration(seconds: 3)));
      if (body is! Map<String, dynamic> ||
          body['organ_id'] != id ||
          body['capability'] is! String ||
          body['arguments'] is! Map<String, dynamic>) {
        throw const FormatException('请求格式或器官 ID 无效');
      }
      final output = await _invoke(body['capability'], body['arguments']);
      response.write(jsonEncode(output));
    } catch (error) {
      response.statusCode = HttpStatus.badRequest;
      response.write(jsonEncode({'error': error.toString()}));
    } finally {
      _pending = false;
      await response.close();
    }
  }

  Future<void> close() async {
    await _server.close(force: true);
  }
}
