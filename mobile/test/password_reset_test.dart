import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:docagent_mobile/api/api_client.dart';
import 'package:docagent_mobile/config/api_config.dart';
import 'package:docagent_mobile/auth/token_store.dart';
import 'package:docagent_mobile/screens/login_screen.dart';
import 'package:docagent_mobile/screens/password_reset_screen.dart';

class NoWriteStore implements TokenStore {
  @override
  Future<String?> readToken() async => null;
  @override
  Future<void> saveToken(String token) async =>
      throw StateError('No token writes');
  @override
  Future<void> deleteToken() async => throw StateError('No token deletion');
}

ApiClient api(Future<http.Response> Function(http.Request) handler) =>
    ApiClient(
      config: const ApiConfig(baseUrl: 'https://example.test'),
      client: MockClient(handler),
    );
void main() {
  test('start and verify contract', () async {
    final client = api((r) async {
      expect(r.headers['authorization'], isNull);
      if (r.url.path.endsWith('start')) {
        expect(jsonDecode(r.body), {'email': 'a@example.com'});
        return http.Response('{"challenge_id":"opaque","expires_in":900}', 200);
      }
      expect(jsonDecode(r.body), {
        'challenge_id': 'opaque',
        'code': '012345',
        'new_password': 'new-secret',
      });
      return http.Response('{"status":"ok"}', 200);
    });
    addTearDown(client.close);
    final result = await client.startPasswordReset('a@example.com');
    expect(result.challengeId, 'opaque');
    expect(result.expiresIn, 900);
    await client.verifyPasswordReset('opaque', '012345', 'new-secret');
  });
  for (final entry in <int, Matcher>{
    422: isA<ValidationException>(),
    429: isA<RateLimitException>(),
    400: isA<PasswordResetCodeException>(),
    500: isA<ServerException>(),
    200: isA<ResponseException>(),
  }.entries) {
    test('typed error ${entry.key}', () async {
      final client = api((_) async => http.Response('{}', entry.key));
      addTearDown(client.close);
      await expectLater(client.startPasswordReset('a'), throwsA(entry.value));
      await expectLater(
        client.verifyPasswordReset('id', '012345', 'secret'),
        throwsA(entry.value),
      );
    });
  }
  testWidgets('reset validation and success without token or auto-login', (
    t,
  ) async {
    var starts = 0;
    var verifies = 0;
    final client = api((r) async {
      if (r.url.path == '/auth/password-reset/start') {
        starts++;
        return http.Response('{"challenge_id":"opaque","expires_in":900}', 200);
      }
      expect(r.url.path, '/auth/password-reset/verify');
      verifies++;
      expect(jsonDecode(r.body), {
        'challenge_id': 'opaque',
        'code': '012345',
        'new_password': 'new-secret',
      });
      return http.Response('{"status":"ok"}', 200);
    });
    addTearDown(client.close);
    await t.pumpWidget(
      MaterialApp(
        home: LoginScreen(client: client, tokenStore: NoWriteStore()),
      ),
    );
    await t.pumpAndSettle();
    await t.tap(find.text('Забыли пароль?'));
    await t.pumpAndSettle();
    expect(find.byType(PasswordResetScreen), findsOneWidget);
    await t.tap(find.text('Получить код'));
    await t.pumpAndSettle();
    expect(starts, 0);
    await t.enterText(find.byKey(const ValueKey('Email')), 'invalid');
    await t.tap(find.text('Получить код'));
    await t.pumpAndSettle();
    expect(starts, 0);
    await t.enterText(find.byKey(const ValueKey('Email')), 'a@example.com');
    await t.tap(find.text('Получить код'));
    await t.pumpAndSettle();
    expect(starts, 1);
    expect(
      find.text('Если аккаунт с таким email существует, код отправлен.'),
      findsOneWidget,
    );
    expect(find.text('пользователь найден'), findsNothing);
    expect(find.text('email не существует'), findsNothing);
    Future<void> submit() async {
      final button = find.text('Сменить пароль');
      await t.ensureVisible(button);
      await t.tap(button);
      await t.pumpAndSettle();
    }

    await submit();
    expect(verifies, 0);
    await t.enterText(find.byKey(const ValueKey('Код')), '12345');
    await submit();
    expect(verifies, 0);
    await t.enterText(find.byKey(const ValueKey('Код')), '012345');
    await t.enterText(find.byKey(const ValueKey('Новый пароль')), 'short');
    await submit();
    expect(verifies, 0);
    await t.enterText(
      find.byKey(const ValueKey('Новый пароль')),
      List.filled(37, 'я').join(),
    );
    await submit();
    expect(verifies, 0);
    await t.enterText(find.byKey(const ValueKey('Новый пароль')), 'new-secret');
    await t.enterText(
      find.byKey(const ValueKey('Подтверждение нового пароля')),
      'different',
    );
    await submit();
    expect(verifies, 0);
    await t.enterText(
      find.byKey(const ValueKey('Подтверждение нового пароля')),
      'new-secret',
    );
    await submit();
    expect(verifies, 1);
    expect(find.byType(PasswordResetScreen), findsNothing);
    expect(
      find.text('Пароль изменён. Войдите с новым паролем.'),
      findsOneWidget,
    );
    expect(
      t.widget<TextField>(find.byType(TextField).at(0)).controller!.text,
      'a@example.com',
    );
    expect(
      t.widget<TextField>(find.byType(TextField).at(1)).controller!.text,
      isEmpty,
    );
  });
}
