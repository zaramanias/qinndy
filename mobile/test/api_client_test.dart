import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:docagent_mobile/api/api_client.dart';
import 'package:docagent_mobile/config/api_config.dart';

void main() {
  test('ApiConfig uses dart-define', () {
    expect(const ApiConfig().baseUrl, 'https://config.example.test');
    expect(
      const ApiConfig().healthUri.toString(),
      'https://config.example.test/health',
    );
  });
  test('invalid config', () {
    for (final value in ['', 'not-a-url', 'ftp://example.test']) {
      expect(
        () => ApiConfig(baseUrl: value).healthUri,
        throwsA(isA<ApiConfigurationException>()),
      );
    }
  });
  test('health success and configured URL', () async {
    final client = ApiClient(
      config: const ApiConfig(baseUrl: 'https://example.test/api/'),
      client: MockClient((request) async {
        expect(request.url.toString(), 'https://example.test/api/health');
        expect(request.method, 'GET');
        return http.Response('{"status":"ok"}', 200);
      }),
    );
    addTearDown(client.close);
    await client.health();
  });
  for (final entry in {
    'non-200': http.Response('error', 503),
    'invalid JSON': http.Response('bad', 200),
    'wrong status': http.Response('{"status":"bad"}', 200),
  }.entries) {
    test(entry.key, () async {
      final client = ApiClient(
        config: const ApiConfig(baseUrl: 'https://example.test'),
        client: MockClient((_) async => entry.value),
      );
      addTearDown(client.close);
      await expectLater(client.health(), throwsA(isA<ApiException>()));
    });
  }
  test('client exception', () async {
    final client = ApiClient(
      config: const ApiConfig(baseUrl: 'https://example.test'),
      client: MockClient((_) async => throw http.ClientException('network')),
    );
    addTearDown(client.close);
    await expectLater(client.health(), throwsA(isA<ApiException>()));
  });
  test('timeout', () async {
    final client = ApiClient(
      config: const ApiConfig(baseUrl: 'https://example.test'),
      timeout: const Duration(milliseconds: 1),
      client: MockClient((_) => Completer<http.Response>().future),
    );
    addTearDown(client.close);
    await expectLater(client.health(), throwsA(isA<ApiException>()));
  });
}
