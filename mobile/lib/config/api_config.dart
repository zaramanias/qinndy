import 'package:flutter/foundation.dart';

class ApiConfig {
  static const environmentBaseUrl = String.fromEnvironment('API_BASE_URL');
  final String baseUrl;

  const ApiConfig({this.baseUrl = environmentBaseUrl});

  Uri get healthUri => endpoint('health');

  Uri endpoint(String path) {
    final uri = validateApiBaseUrl(baseUrl, releaseMode: kReleaseMode);
    return uri.replace(
      path: '${uri.path.replaceFirst(RegExp(r'/+$'), '')}/$path',
    );
  }
}

/// Pure validation for tests; ApiConfig always supplies compile-time kReleaseMode.
Uri validateApiBaseUrl(String baseUrl, {required bool releaseMode}) {
  final value = baseUrl.trim();
  final uri = Uri.tryParse(value);
  if (value.isEmpty) {
    throw const ApiConfigurationException(
      'Укажите API_BASE_URL через --dart-define.',
    );
  }
  if (uri == null ||
      !['http', 'https'].contains(uri.scheme) ||
      uri.host.isEmpty ||
      uri.userInfo.isNotEmpty ||
      uri.hasQuery ||
      uri.hasFragment) {
    throw const ApiConfigurationException(
      'API_BASE_URL должен быть HTTP/HTTPS адресом сервера.',
    );
  }
  if (releaseMode &&
      (uri.scheme != 'https' ||
          uri.host != 'api.qinndy.com' ||
          uri.port != 443 ||
          // Uri normalizes empty userinfo and dot paths; reject those raw forms.
          !RegExp(
            r'^https://api\.qinndy\.com(?::443)?/?$',
            caseSensitive: false,
          ).hasMatch(value) ||
          (uri.path.isNotEmpty && uri.path != '/'))) {
    throw const ApiConfigurationException(
      'Для release нужен API https://api.qinndy.com.',
    );
  }
  return uri;
}

class ApiConfigurationException implements Exception {
  final String message;
  const ApiConfigurationException(this.message);
}
