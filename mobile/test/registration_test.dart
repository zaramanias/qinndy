import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:docagent_mobile/api/api_client.dart';
import 'package:docagent_mobile/config/api_config.dart';
import 'package:docagent_mobile/auth/token_store.dart';
import 'package:docagent_mobile/screens/login_screen.dart';
import 'package:docagent_mobile/screens/registration_screen.dart';

class NoWriteStore implements TokenStore {
  @override
  Future<String?> readToken() async => null;
  @override
  Future<void> saveToken(String token) async =>
      throw StateError('Registration must not save token');
  @override
  Future<void> deleteToken() async =>
      throw StateError('Registration must not use token store');
}

ApiClient client(Future<http.Response> Function(http.Request) handler) =>
    ApiClient(
      config: const ApiConfig(baseUrl: 'https://example.test'),
      client: MockClient(handler),
    );
http.Response challenge([String id = 'first']) => http.Response(
  jsonEncode({'challenge_id': id, 'expires_in': 900, 'resend_after': 60}),
  200,
);
void main() {
  test('start and verify contracts', () async {
    final api = client((r) async {
      expect(r.headers['authorization'], isNull);
      if (r.url.path.endsWith('start')) {
        expect(jsonDecode(r.body), {'email': 'a@example.com'});
        return challenge();
      }
      expect(jsonDecode(r.body), {
        'challenge_id': 'first',
        'code': '012345',
        'name': 'Alice',
        'password': 'secret',
      });
      return http.Response('{"status":"ok"}', 200);
    });
    addTearDown(api.close);
    final result = await api.startRegistration('a@example.com');
    expect(
      [result.challengeId, result.expiresIn, result.resendAfter],
      ['first', 900, 60],
    );
    await api.verifyRegistration('first', '012345', 'Alice', 'secret');
  });
  for (final entry in <int, Matcher>{
    409: isA<RegistrationEmailExistsException>(),
    429: isA<RateLimitException>(),
    503: isA<RegistrationDeliveryException>(),
    400: isA<RegistrationCodeException>(),
    200: isA<ResponseException>(),
  }.entries) {
    test('typed error ${entry.key}', () async {
      final api = client((_) async => http.Response('{}', entry.key));
      addTearDown(api.close);
      await expectLater(api.startRegistration('a'), throwsA(entry.value));
      await expectLater(
        api.verifyRegistration('id', '012345', 'A', 'secret'),
        throwsA(entry.value),
      );
    });
  }
  testWidgets(
    'validation, resend replacement, success to login without token',
    (t) async {
      var starts = 0;
      var verifies = 0;
      String? verifiedId;
      final api = client((r) async {
        if (r.url.path.endsWith('start')) {
          starts++;
          return challenge('id$starts');
        }
        verifies++;
        verifiedId = (jsonDecode(r.body) as Map)['challenge_id'] as String;
        expect((jsonDecode(r.body) as Map).containsKey('confirmation'), false);
        return http.Response('{"status":"ok"}', 200);
      });
      addTearDown(api.close);
      await t.pumpWidget(
        MaterialApp(
          home: LoginScreen(client: api, tokenStore: NoWriteStore()),
        ),
      );
      await t.pumpAndSettle();
      await t.tap(find.text('Создать аккаунт'));
      await t.pumpAndSettle();
      expect(find.byType(RegistrationScreen), findsOneWidget);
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
      expect(find.byKey(const ValueKey('Код')), findsOneWidget);
      final resend = find.widgetWithText(TextButton, 'Отправить код ещё раз');
      expect(t.widget<TextButton>(resend).onPressed, isNull);
      Future<void> submit() async {
        final button = find.widgetWithText(ElevatedButton, 'Создать аккаунт');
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
      await submit();
      expect(verifies, 0);
      await t.enterText(find.byKey(const ValueKey('Имя')), 'Alice');
      await t.enterText(find.byKey(const ValueKey('Пароль')), 'short');
      await submit();
      expect(verifies, 0);
      await t.enterText(
        find.byKey(const ValueKey('Пароль')),
        List.filled(37, 'я').join(),
      );
      await submit();
      expect(verifies, 0);
      await t.enterText(find.byKey(const ValueKey('Пароль')), 'secret');
      await t.enterText(
        find.byKey(const ValueKey('Подтверждение пароля')),
        'different',
      );
      await submit();
      expect(verifies, 0);
      await t.pump(const Duration(seconds: 60));
      await t.pumpAndSettle();
      expect(t.widget<TextButton>(resend).onPressed, isNotNull);
      await t.ensureVisible(resend);
      await t.tap(resend);
      await t.pumpAndSettle();
      expect(starts, 2);
      expect(t.widget<TextButton>(resend).onPressed, isNull);
      await t.enterText(find.byKey(const ValueKey('Код')), '012345');
      await t.enterText(
        find.byKey(const ValueKey('Подтверждение пароля')),
        'secret',
      );
      await submit();
      expect(verifies, 1);
      expect(verifiedId, 'id2');
      expect(find.byType(RegistrationScreen), findsNothing);
      expect(find.text('Аккаунт создан. Теперь войдите.'), findsOneWidget);
      expect(
        t.widget<TextField>(find.byType(TextField).at(0)).controller!.text,
        'a@example.com',
      );
      expect(
        t.widget<TextField>(find.byType(TextField).at(1)).controller!.text,
        isEmpty,
      );
    },
  );
}
