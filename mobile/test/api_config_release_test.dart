import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:docagent_mobile/config/api_config.dart';
import 'package:docagent_mobile/api/api_client.dart';

// Test-only release-mode simulation: production ApiConfig uses kReleaseMode.
class ReleaseTestConfig extends ApiConfig {
  const ReleaseTestConfig({required super.baseUrl});
  @override
  Uri endpoint(String path) {
    validateApiBaseUrl(baseUrl, releaseMode: true);
    return super.endpoint(path);
  }
}

void main() {
  for (final value in [
    'https://api.qinndy.com',
    'https://api.qinndy.com/',
    'https://api.qinndy.com:443',
    'HTTPS://API.QINNDY.COM',
  ]) {
    test('release accepts canonical production origin $value', () {
      final uri = validateApiBaseUrl(value, releaseMode: true);
      expect(uri.scheme, 'https');
      expect(uri.host, 'api.qinndy.com');
      expect(uri.port, 443);
    });
  }

  for (final value in [
    '',
    ' ',
    'http://localhost:8000',
    'https://localhost',
    'http://api.qinndy.com',
    'https://staging.qinndy.com',
    'https://example.test',
    'https://api.qinndy.com:8443',
    'https://api.qinndy.com/path',
    'https://api.qinndy.com/.',
    'https://api.qinndy.com/%2F',
    'https://api.qinndy.com//',
    'https://user@api.qinndy.com',
    'https://@api.qinndy.com',
    'https://api.qinndy.com?query=1',
    'https://api.qinndy.com?',
    'https://api.qinndy.com#fragment',
    'https://api.qinndy.com#',
    'https://api.qinndy.com.evil.test',
    'https://api.qinndy.com.',
    'not a URL',
  ]) {
    test('release rejects $value before HTTP client use', () async {
      expect(
        () => validateApiBaseUrl(value, releaseMode: true),
        throwsA(isA<ApiConfigurationException>()),
      );
      var calls = 0;
      final client = ApiClient(
        config: ReleaseTestConfig(baseUrl: value),
        client: MockClient((request) async {
          calls++;
          return http.Response('{"status":"ok"}', 200);
        }),
      );
      addTearDown(client.close);
      await expectLater(
        client.health(),
        throwsA(isA<ApiConfigurationException>()),
      );
      expect(calls, 0);
    });
  }

  for (final value in [
    'http://localhost:8000',
    'http://127.0.0.1:8000',
    'https://staging.qinndy.com/api/',
  ]) {
    test('debug/profile validation retains dev origin $value', () {
      final uri = validateApiBaseUrl(value, releaseMode: false);
      expect(uri, Uri.parse(value));
      expect(
        ApiConfig(baseUrl: value).endpoint('health').toString(),
        '${value.replaceFirst(RegExp(r'/+$'), '')}/health',
      );
    });
  }
  test('debug/profile still reject empty and malformed bases', () {
    for (final value in [
      '',
      'file:///tmp/api',
      'https://user@host',
      'https://host?query=1',
      'https://host#fragment',
    ]) {
      expect(
        () => validateApiBaseUrl(value, releaseMode: false),
        throwsA(isA<ApiConfigurationException>()),
      );
    }
  });
}
