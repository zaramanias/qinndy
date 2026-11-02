import 'ui_helpers.dart';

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
import 'package:docagent_mobile/screens/add_expense_screen.dart';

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

ApiClient api(Future<http.Response> Function(http.Request) handler) =>
    ApiClient(
      config: const ApiConfig(baseUrl: 'https://example.test'),
      client: MockClient(handler),
    );
Map<String, dynamic> expense(Map<String, dynamic> body) => {
  'id': 1,
  'merchant': body['merchant'],
  'category': body['category'],
  'total': body['total'],
  'date': body['date'],
  'filename': 'manual date',
};
void main() {
  test('201 contract default and confirmed', () async {
    final client = api((r) async {
      expect(r.headers['authorization'], 'Bearer token');
      final b = jsonDecode(r.body) as Map<String, dynamic>;
      expect(b.keys.toSet(), {
        'merchant',
        'category',
        'total',
        'date',
        'confirm_duplicate',
      });
      return http.Response(jsonEncode(expense(b)), 201);
    });
    addTearDown(client.close);
    expect(
      (await client.createExpense(
        'token',
        'Shop',
        'clothing',
        12.5,
        '2026-09-23',
      )).merchant,
      'Shop',
    );
    final confirmed = api((r) async {
      expect(jsonDecode(r.body)['confirm_duplicate'], true);
      return http.Response(jsonEncode(expense(jsonDecode(r.body))), 201);
    });
    addTearDown(confirmed.close);
    await confirmed.createExpense(
      'token',
      'Shop',
      'clothing',
      12.5,
      '2026-09-23',
      confirmDuplicate: true,
    );
  });
  for (final e in <int, Matcher>{
    409: isA<DuplicateExpenseException>(),
    401: isA<AuthException>(),
    422: isA<ValidationException>(),
    201: isA<ResponseException>(),
  }.entries) {
    test('status ${e.key}', () async {
      final client = api((_) async => http.Response('{}', e.key));
      addTearDown(client.close);
      await expectLater(
        client.createExpense('t', 's', 'clothing', 1, '2026-09-23'),
        throwsA(e.value),
      );
    });
  }
  for (final mode in ['success', 'cancel', 'confirm', 'network', '401']) {
    testWidgets('create $mode', (t) async {
      final store = Store();
      var gets = 0;
      final posts = <Map<String, dynamic>>[];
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
          return http.Response(
            jsonEncode([
              {
                'id': 'clothing',
                'labels': {'ru': 'Одежда'},
              },
            ]),
            200,
            headers: {'content-type': 'application/json; charset=utf-8'},
          );
        }
        if (r.method == 'GET') {
          gets++;
          return http.Response(
            jsonEncode(posts.isEmpty ? [] : [expense(posts.last)]),
            200,
          );
        }
        posts.add(jsonDecode(r.body) as Map<String, dynamic>);
        if (posts.length == 1) return gate.future;
        return http.Response(jsonEncode(expense(posts.last)), 201);
      });
      addTearDown(client.close);
      await t.pumpWidget(
        MaterialApp(
          home: LoginScreen(client: client, tokenStore: store),
        ),
      );
      await t.pumpAndSettle();
      await reveal(t, find.text('Добавить расход'));
      await t.tap(find.text('Добавить расход'));
      await t.pumpAndSettle();
      expect(find.byType(AddExpenseScreen), findsOneWidget);
      final submit = find.widgetWithText(ElevatedButton, 'Добавить');
      await reveal(t, submit);
      await t.tap(submit);
      await t.pumpAndSettle();
      expect(posts, isEmpty);
      await t.enterText(find.byKey(const ValueKey('merchant')), ' Shop ');
      await t.tap(find.byType(DropdownButtonFormField<String>));
      await t.pumpAndSettle();
      await t.tap(find.text('Одежда').last);
      await t.pumpAndSettle();
      for (final value in ['bad', '0', 'NaN', 'Infinity']) {
        await t.enterText(find.byKey(const ValueKey('total')), value);
        await reveal(t, submit);
        await t.tap(submit);
        await t.pumpAndSettle();
        expect(posts, isEmpty);
      }
      await t.tap(find.textContaining('Дата:'));
      await t.pumpAndSettle();
      await t.tap(find.text('15').last);
      await t.tap(find.text('OK'));
      await t.pumpAndSettle();
      await t.enterText(find.byKey(const ValueKey('total')), '12,50');
      await reveal(t, submit);
      await t.tap(submit);
      await t.pump();
      expect(t.widget<ElevatedButton>(submit).onPressed, isNull);
      expect(posts.length, 1);
      expect(posts.first['confirm_duplicate'], false);
      expect(posts.first['category'], 'clothing');
      expect((posts.first['date'] as String).endsWith('-15'), true);
      expect(posts.first['merchant'], 'Shop');
      expect(posts.first['total'], 12.5);
      expect(posts.first['date'], matches(r'^\d{4}-\d{2}-\d{2}$'));
      if (mode == 'network') {
        gate.completeError(http.ClientException('offline'));
      } else {
        gate.complete(
          http.Response(
            jsonEncode(expense(posts.first)),
            mode == '401'
                ? 401
                : (mode == 'confirm' || mode == 'cancel')
                ? 409
                : 201,
          ),
        );
      }
      await t.pumpAndSettle();
      if (mode == 'cancel' || mode == 'confirm') {
        expect(
          find.text('Похожий расход уже существует. Всё равно добавить?'),
          findsOneWidget,
        );
        await t.tap(
          find.widgetWithText(
            TextButton,
            mode == 'cancel' ? 'Отмена' : 'Добавить',
          ),
        );
        await t.pumpAndSettle();
        expect(posts.length, mode == 'cancel' ? 1 : 2);
        if (mode == 'confirm') {
          expect(posts.last, {...posts.first, 'confirm_duplicate': true});
        }
      }
      if (mode == 'success' || mode == 'confirm') {
        expect(find.byType(AddExpenseScreen), findsNothing);
        expect(gets, 2);
        await reveal(t, find.text('Shop'));
        expect(find.text('Shop'), findsOneWidget);
      }
      if (mode == 'network' || mode == 'cancel') {
        expect(find.byType(AddExpenseScreen), findsOneWidget);
        expect(store.token, 'token');
        expect(
          t
              .widget<TextField>(find.byKey(const ValueKey('total')))
              .controller!
              .text,
          '12,50',
        );
      }
      if (mode == '401') {
        expect(store.token, isNull);
        expect(find.text('Войти'), findsOneWidget);
      }
    });
  }
}
