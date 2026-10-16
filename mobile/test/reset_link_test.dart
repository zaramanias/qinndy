import 'dart:convert';
import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:docagent_mobile/auth/reset_link.dart';
import 'package:docagent_mobile/auth/token_store.dart';
import 'package:docagent_mobile/api/api_client.dart';
import 'package:docagent_mobile/config/api_config.dart';
import 'package:docagent_mobile/main.dart';
import 'package:docagent_mobile/screens/password_reset_screen.dart';
import 'package:docagent_mobile/screens/login_screen.dart';

class Store implements TokenStore {
  int deletions = 0;
  @override
  Future<String?> readToken() async => null;
  @override
  Future<void> saveToken(String token) async => throw StateError('No login');
  @override
  Future<void> deleteToken() async {
    deletions++;
  }
}

void main() {
  final token = 'a' * 43;
  final link = 'https://api.qinndy.com/auth/email/reset#$token';
  test('only exact trusted fragment links accepted', () {
    expect(resetLinkToken(link), token);
    for (final bad in [
      null,
      '/',
      link.replaceFirst('https', 'http'),
      link.replaceFirst('api.qinndy.com', 'evil.example'),
      link.replaceFirst('/reset', '/registration'),
      link.replaceFirst('#', '?token='),
      '$link&bad',
      link.replaceFirst('api.', 'user@api.'),
      link.replaceFirst('#', '?x=1#'),
    ]) {
      expect(resetLinkToken(bad), isNull);
    }
  });
  test('wrong API origin cannot receive token', () async {
    final client = ApiClient(
      config: const ApiConfig(baseUrl: 'https://evil.example'),
      client: MockClient((_) async => throw StateError('Must not send')),
    );
    addTearDown(client.close);
    await expectLater(
      client.resetPasswordFromLink(token, 'secret'),
      throwsA(isA<ApiConfigurationException>()),
    );
  });
  for (final cold in [true, false]) {
    testWidgets('reset link cold=$cold validates and returns to login', (
      t,
    ) async {
      var calls = 0;
      final store = Store();
      final client = ApiClient(
        config: const ApiConfig(baseUrl: 'https://api.qinndy.com'),
        client: MockClient((r) async {
          calls++;
          expect(r.url.toString(), 'https://api.qinndy.com/auth/email/reset');
          expect(r.method, 'POST');
          expect(r.headers['authorization'], isNull);
          expect(jsonDecode(r.body), {
            'token': token,
            'password': 'new-secret',
          });
          return http.Response('{"status":"ok"}', 200);
        }),
      );
      addTearDown(client.close);
      if (cold) t.binding.platformDispatcher.defaultRouteNameTestValue = link;
      addTearDown(t.binding.platformDispatcher.clearDefaultRouteNameTestValue);
      await t.pumpWidget(DocAgentApp(client: client, tokenStore: store));
      await t.pumpAndSettle();
      if (!cold) {
        await t.binding.handlePushRoute(link);
        await t.pumpAndSettle();
      }
      expect(find.byType(PasswordResetScreen), findsOneWidget);
      expect(find.byKey(const ValueKey('Код')), findsNothing);
      expect(
        ModalRoute.of(t.element(find.byType(PasswordResetScreen)))!
            .settings
            .name,
        '/reset-password',
      );
      Future<void> submit() async {
        await t.ensureVisible(find.text('Сменить пароль'));
        await t.tap(find.text('Сменить пароль'));
        await t.pumpAndSettle();
      }

      await submit();
      expect(calls, 0);
      await t.enterText(
        find.byKey(const ValueKey('Новый пароль')),
        'new-secret',
      );
      await t.enterText(
        find.byKey(const ValueKey('Подтверждение нового пароля')),
        'different',
      );
      await submit();
      expect(calls, 0);
      await t.enterText(
        find.byKey(const ValueKey('Подтверждение нового пароля')),
        'new-secret',
      );
      await submit();
      expect(calls, 1);
      expect(
        find.text('Пароль изменён. Войдите с новым паролем.'),
        findsOneWidget,
      );
      await t.ensureVisible(find.text('Перейти ко входу'));
      await t.tap(find.text('Перейти ко входу'));
      await t.pumpAndSettle();
      expect(store.deletions, 1);
      expect(find.byType(LoginScreen), findsOneWidget);
      expect(find.byType(PasswordResetScreen), findsNothing);
    });
  }
  testWidgets(
    'loading disables resubmission and expired link shows safe error',
    (t) async {
      final response = Completer<http.Response>();
      var calls = 0;
      final client = ApiClient(
        config: const ApiConfig(baseUrl: 'https://api.qinndy.com'),
        client: MockClient((_) {
          calls++;
          return response.future;
        }),
      );
      addTearDown(client.close);
      await t.pumpWidget(
        MaterialApp(
          home: PasswordResetScreen(client: client, linkToken: token),
        ),
      );
      await t.pumpAndSettle();
      await t.enterText(
        find.byKey(const ValueKey('Новый пароль')),
        'new-secret',
      );
      await t.enterText(
        find.byKey(const ValueKey('Подтверждение нового пароля')),
        'new-secret',
      );
      await t.ensureVisible(find.text('Сменить пароль'));
      await t.tap(find.text('Сменить пароль'));
      await t.pump();
      expect(calls, 1);
      expect(
        t
            .widget<ElevatedButton>(
              find.widgetWithText(ElevatedButton, 'Сменить пароль'),
            )
            .onPressed,
        isNull,
      );
      response.complete(http.Response('{"detail":"private-token"}', 400));
      await t.pumpAndSettle();
      expect(
        find.text(
          'Ссылка уже использована или срок её действия истёк. Запросите новую',
        ),
        findsOneWidget,
      );
      expect(find.textContaining('private-token'), findsNothing);
      expect(find.text('Перейти ко входу'), findsNothing);
    },
  );
  for (final status in [400, 429, 500]) {
    test('safe error $status', () async {
      final client = ApiClient(
        config: const ApiConfig(baseUrl: 'https://api.qinndy.com'),
        client: MockClient(
          (_) async => http.Response('{"detail":"sensitive"}', status),
        ),
      );
      addTearDown(client.close);
      try {
        await client.resetPasswordFromLink(token, 'secret');
        fail('Expected error');
      } on ApiException catch (error) {
        expect(error.message, isNot(contains('sensitive')));
      }
    });
  }
}
