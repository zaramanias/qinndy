import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:docagent_mobile/api/api_client.dart';
import 'package:docagent_mobile/config/api_config.dart';
import 'package:docagent_mobile/auth/token_store.dart';
import 'package:docagent_mobile/screens/login_screen.dart';

class Store implements TokenStore {
  String? token = 'token';
  @override
  Future<String?> readToken() async => token;
  @override
  Future<void> saveToken(String value) async {
    token = value;
  }

  @override
  Future<void> deleteToken() async {
    token = null;
  }
}

const expense = {
  'id': 1,
  'date': '2026-09-21',
  'merchant': 'Mercadona',
  'category': 'groceries',
  'total': 12.5,
  'filename': 'private.jpg',
};
ApiClient api(Future<http.Response> Function(http.Request) handler) =>
    ApiClient(
      config: const ApiConfig(baseUrl: 'https://example.test'),
      client: MockClient(handler),
    );
void main() {
  test('list parsing and headers', () async {
    final client = api((r) async {
      if (r.url.path == '/expenses') {
        expect(r.headers['authorization'], 'Bearer token');
        return http.Response(jsonEncode([expense]), 200);
      }
      expect(r.headers['authorization'], isNull);
      return http.Response('{"bad":true}', 200);
    });
    addTearDown(client.close);
    final result = await client.getExpenses('token');
    expect(result.single.total, 12.5);
    expect(result.single.filename, 'private.jpg');
    await expectLater(
      client.getCategories(),
      throwsA(isA<ResponseException>()),
    );
  });
  test('empty and categories', () async {
    final client = api(
      (r) async => http.Response(
        r.url.path == '/expenses'
            ? '[]'
            : '[{"id":"groceries","labels":{"ru":"Продукты"}}]',
        200,
        headers: {'content-type': 'application/json; charset=utf-8'},
      ),
    );
    addTearDown(client.close);
    expect(await client.getExpenses('t'), isEmpty);
    expect((await client.getCategories()).single.labels['ru'], 'Продукты');
  });
  for (final body in ['{}', '[{}]', 'bad']) {
    test('invalid expenses $body', () async {
      final client = api((_) async => http.Response(body, 200));
      addTearDown(client.close);
      await expectLater(
        client.getExpenses('t'),
        throwsA(isA<ResponseException>()),
      );
    });
  }
  test('401', () async {
    final client = api((_) async => http.Response('', 401));
    addTearDown(client.close);
    await expectLater(client.getExpenses('t'), throwsA(isA<AuthException>()));
  });
  for (final mode in [
    'success',
    'empty',
    'network',
    '401',
    'categories failure',
    'missing label',
  ]) {
    testWidgets('expenses $mode', (t) async {
      var calls = 0;
      final store = Store();
      final gate = Completer<http.Response>();
      final client = api((r) async {
        if (r.url.path == '/receipts/pending') {
          return http.Response('[]', 200);
        }
        if (r.url.path == '/auth/me') {
          return http.Response(
            '{"id":1,"email":"a@example.com","name":"Alice","primary_currency":"EUR","currency_selection_required":false,"currency_change_allowed":false}',
            200,
          );
        }
        if (r.url.path == '/categories') {
          if (mode == 'categories failure') {
            throw http.ClientException('offline');
          }
          return http.Response(
            jsonEncode([
              {
                'id': 'groceries',
                'labels': mode == 'missing label'
                    ? {'en': 'Groceries'}
                    : {'ru': 'Продукты'},
              },
            ]),
            200,
            headers: {'content-type': 'application/json; charset=utf-8'},
          );
        }
        calls++;
        if (calls == 1) return gate.future;
        return http.Response(jsonEncode([expense]), 200);
      });
      addTearDown(client.close);
      await t.pumpWidget(
        MaterialApp(
          home: LoginScreen(client: client, tokenStore: store),
        ),
      );
      await t.pumpAndSettle();
      await t.tap(find.text('Расходы').last);
      await t.pumpAndSettle();
      expect(find.text('Загружаем расходы...'), findsOneWidget);
      if (mode == 'network') {
        gate.completeError(http.ClientException('offline'));
      } else {
        gate.complete(
          http.Response(
            mode == 'empty' ? '[]' : jsonEncode([expense]),
            mode == '401' ? 401 : 200,
          ),
        );
      }
      await t.pumpAndSettle();
      if (mode == '401') {
        expect(store.token, isNull);
        expect(find.text('Войти'), findsOneWidget);
        return;
      }
      expect(store.token, 'token');
      if (mode == 'empty') {
        expect(find.text('Расходов пока нет'), findsOneWidget);
      } else if (mode == 'network') {
        expect(find.text('Повторить'), findsOneWidget);
      } else {
        expect(find.text('Mercadona'), findsOneWidget);
        expect(find.text('12,50 —'), findsOneWidget);
        expect(
          find.textContaining(
            mode == 'categories failure' || mode == 'missing label'
                ? 'groceries'
                : 'Продукты',
          ),
          findsOneWidget,
        );
        expect(find.textContaining('private.jpg'), findsNothing);
      }
      final refresh = find.text(mode == 'network' ? 'Повторить' : 'Обновить');
      await t.ensureVisible(refresh);
      await t.tap(refresh);
      await t.pumpAndSettle();
      expect(calls, 2);
    });
  }
}
