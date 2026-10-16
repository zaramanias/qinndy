import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:docagent_mobile/api/api_client.dart';
import 'package:docagent_mobile/auth/token_store.dart';
import 'package:docagent_mobile/config/api_config.dart';
import 'package:docagent_mobile/screens/login_screen.dart';

class MemoryStore implements TokenStore {
  String? token;
  MemoryStore([this.token]);
  @override
  Future<void> saveToken(String value) async {
    token = value;
  }

  @override
  Future<String?> readToken() async => token;
  @override
  Future<void> deleteToken() async {
    token = null;
  }
}

ApiClient api(Future<http.Response> Function(http.Request) handler) =>
    ApiClient(
      config: const ApiConfig(baseUrl: 'https://example.test'),
      client: MockClient(handler),
    );
http.Response me() =>
    http.Response('{"id":1,"email":"a@example.com","name":"Alice","primary_currency":"EUR","currency_selection_required":false,"currency_change_allowed":false}', 200);
void main() {
  test('login parses token, JSON and Bearer requests', () async {
    final client = api((r) async {
      if (r.url.path == '/auth/login') {
        expect(r.headers['content-type'], contains('application/json'));
        expect(jsonDecode(r.body), {
          'email': 'a@example.com',
          'password': 'secret',
        });
        return http.Response(
          '{"access_token":"token","token_type":"bearer","expires_in":86400}',
          200,
        );
      }
      expect(r.headers['authorization'], 'Bearer token');
      return r.url.path == '/auth/me'
          ? me()
          : http.Response('{"status":"ok"}', 200);
    });
    addTearDown(client.close);
    expect(await client.login('a@example.com', 'secret'), 'token');
    expect((await client.getMe('token')).name, 'Alice');
    await client.logout('token');
  });
  for (final entry in <int, Matcher>{
    401: isA<AuthException>(),
    422: isA<ValidationException>(),
    429: isA<RateLimitException>(),
    500: isA<ServerException>(),
    200: isA<ResponseException>(),
  }.entries) {
    test('typed response ${entry.key}', () async {
      final client = api((_) async => http.Response('invalid JSON', entry.key));
      addTearDown(client.close);
      await expectLater(client.login('a', 'b'), throwsA(entry.value));
    });
  }
  testWidgets('empty then successful login saves token and shows user', (
    t,
  ) async {
    var calls = 0;
    final store = MemoryStore();
    final client = api((r) async {
      calls++;
      return r.url.path == '/auth/login'
          ? http.Response(
              '{"access_token":"token","token_type":"bearer","expires_in":86400}',
              200,
            )
          : me();
    });
    addTearDown(client.close);
    await t.pumpWidget(
      MaterialApp(
        home: LoginScreen(client: client, tokenStore: store),
      ),
    );
    await t.pumpAndSettle();
    await t.tap(find.text('Войти'));
    await t.pumpAndSettle();
    expect(calls, 0);
    await t.enterText(find.byType(TextField).at(0), 'a@example.com');
    await t.enterText(find.byType(TextField).at(1), 'secret');
    expect(t.widget<TextField>(find.byType(TextField).at(1)).obscureText, true);
    await t.tap(find.text('Войти'));
    await t.pumpAndSettle();
    expect(store.token, 'token');
    expect(find.textContaining('Alice'), findsOneWidget);
    await t.tap(find.byType(CircleAvatar));
    await t.pumpAndSettle();
    expect(find.text('a@example.com'), findsOneWidget);
  });
  testWidgets('wrong credentials', (t) async {
    final store = MemoryStore();
    final client = api((_) async => http.Response('', 401));
    addTearDown(client.close);
    await t.pumpWidget(
      MaterialApp(
        home: LoginScreen(client: client, tokenStore: store),
      ),
    );
    await t.pumpAndSettle();
    await t.enterText(find.byType(TextField).at(0), 'a');
    await t.enterText(find.byType(TextField).at(1), 'bad');
    await t.tap(find.text('Войти'));
    await t.pumpAndSettle();
    expect(store.token, isNull);
    expect(find.textContaining('Неверный email'), findsOneWidget);
  });
  for (final outcome in ['ok', '401', 'network', '500']) {
    testWidgets('restore $outcome', (t) async {
      final store = MemoryStore('token');
      final client = api((_) async {
        if (outcome == 'network') throw http.ClientException('offline');
        return outcome == 'ok' ? me() : http.Response('', int.parse(outcome));
      });
      addTearDown(client.close);
      await t.pumpWidget(
        MaterialApp(
          home: LoginScreen(client: client, tokenStore: store),
        ),
      );
      await t.pumpAndSettle();
      expect(store.token, outcome == '401' ? isNull : 'token');
      expect(
        find.textContaining(
          outcome == 'ok'
              ? 'Alice'
              : outcome == '401'
              ? 'Войти'
              : 'Повторить',
        ),
        findsOneWidget,
      );
    });
    testWidgets('logout $outcome', (t) async {
      final store = MemoryStore('token');
      final client = api((r) async {
        if (r.url.path == '/auth/me') return me();
        if (r.url.path == '/expenses' ||
            r.url.path == '/categories' ||
            r.url.path == '/receipts/pending') {
          return http.Response('[]', 200);
        }
        if (outcome == 'network') throw http.ClientException('offline');
        return http.Response(
          '{"status":"ok"}',
          outcome == 'ok' ? 200 : int.parse(outcome),
        );
      });
      addTearDown(client.close);
      await t.pumpWidget(
        MaterialApp(
          home: LoginScreen(client: client, tokenStore: store),
        ),
      );
      await t.pumpAndSettle();
      await t.tap(find.byType(CircleAvatar));
      await t.pumpAndSettle();
      await t.tap(find.text('Выйти'));
      await t.pumpAndSettle();
      final cleared = outcome == 'ok' || outcome == '401';
      expect(store.token, cleared ? isNull : 'token');
      if (!cleared) {
        await t.tap(find.byType(CircleAvatar));
        await t.pumpAndSettle();
      }
      expect(find.text(cleared ? 'Войти' : 'Выйти'), findsOneWidget);
    });
  }
}
