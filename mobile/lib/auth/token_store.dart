import 'package:flutter_secure_storage/flutter_secure_storage.dart';

abstract interface class TokenStore {
  Future<void> saveToken(String token);
  Future<String?> readToken();
  Future<void> deleteToken();
}

class SecureTokenStore implements TokenStore {
  final FlutterSecureStorage _storage;
  static const _key = 'docagent_access_token';
  const SecureTokenStore({this._storage = const FlutterSecureStorage()});
  @override
  Future<void> saveToken(String token) =>
      _storage.write(key: _key, value: token);
  @override
  Future<String?> readToken() => _storage.read(key: _key);
  @override
  Future<void> deleteToken() => _storage.delete(key: _key);
}
