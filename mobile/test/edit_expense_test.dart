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
import 'package:docagent_mobile/screens/edit_expense_screen.dart';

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
  test('PATCH contract and partial fields', () async {
    final client = api((r) async {
      expect(r.method, 'PATCH');
      expect(r.url.path, '/expenses/1');
      expect(r.headers['authorization'], 'Bearer token');
      expect(r.headers['content-type'], 'application/json');
      expect(jsonDecode(r.body), {'merchant': 'Updated'});
      return http.Response(
        jsonEncode(
          expense({
            'merchant': 'Updated',
            'category': 'clothing',
            'total': -12.5,
            'date': '2026-09-23',
          }),
        ),
        200,
      );
    });
    addTearDown(client.close);
    expect(
      (await client.updateExpense('token', 1, merchant: 'Updated')).total,
      -12.5,
    );
  });
  for (final e in <int, Matcher>{
    401: isA<AuthException>(),
    404: isA<ExpenseNotFoundException>(),
    409: isA<ExpenseConflictException>(),
    422: isA<ValidationException>(),
    500: isA<ServerException>(),
    200: isA<ResponseException>(),
  }.entries) {
    test('PATCH status ${e.key}', () async {
      final client = api((_) async => http.Response('{}', e.key));
      addTearDown(client.close);
      await expectLater(
        client.updateExpense('token', 1, merchant: 'Shop'),
        throwsA(e.value),
      );
    });
  }
  for (final mode in ['success', 'custom', 'network', '401', '404', '409']) {
    testWidgets('edit $mode', (t) async {
      final store = Store();
      var gets = 0;
      final patches = <Map<String, dynamic>>[];
      final gate = Completer<http.Response>();
      final original = {
        'merchant': 'Shop',
        'category': mode == 'custom' ? 'My category' : 'clothing',
        'total': 12.5,
        'date': '2026-09-23',
      };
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
            '[{"id":"clothing","labels":{"ru":"Одежда"}}]',
            200,
            headers: {'content-type': 'application/json; charset=utf-8'},
          );
        }
        if (r.method == 'GET') {
          gets++;
          return http.Response(
            jsonEncode([expense(patches.isEmpty ? original : patches.last)]),
            200,
          );
        }
        patches.add(jsonDecode(r.body) as Map<String, dynamic>);
        return gate.future;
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
      await reveal(t, find.text('Shop'));
      await t.tap(find.text('Shop'));
      await t.pumpAndSettle();
      expect(find.byType(EditExpenseScreen), findsOneWidget);
      expect(
        t
            .widget<TextField>(find.byKey(const ValueKey('merchant')))
            .controller!
            .text,
        'Shop',
      );
      expect(
        t
            .widget<TextField>(find.byKey(const ValueKey('total')))
            .controller!
            .text,
        '12.5',
      );
      expect(find.text('Дата: 2026-09-23'), findsOneWidget);
      expect(
        find.text(mode == 'custom' ? 'My category' : 'Одежда'),
        findsOneWidget,
      );
      final submit = find.widgetWithText(ElevatedButton, 'Сохранить');
      await t.enterText(find.byKey(const ValueKey('merchant')), ' ');
      await reveal(t, submit);
      await t.tap(submit);
      await t.pumpAndSettle();
      expect(patches, isEmpty);
      await t.enterText(find.byKey(const ValueKey('merchant')), ' Updated ');
      for (final value in ['bad', 'NaN', 'Infinity', '0']) {
        await t.enterText(find.byKey(const ValueKey('total')), value);
        await reveal(t, submit);
        await t.tap(submit);
        await t.pumpAndSettle();
        expect(patches, isEmpty);
      }
      await t.tap(find.textContaining('Дата:'));
      await t.pumpAndSettle();
      await t.tap(find.text('15').last);
      await t.tap(find.text('OK'));
      await t.pumpAndSettle();
      await t.enterText(find.byKey(const ValueKey('total')), '-12,50');
      await reveal(t, submit);
      await t.tap(submit);
      await t.pump();
      expect(t.widget<ElevatedButton>(submit).onPressed, isNull);
      expect(patches.length, 1);
      expect(patches.single, {
        'merchant': 'Updated',
        'category': original['category'],
        'total': -12.5,
        'date': '2026-09-15',
      });
      if (mode == 'network') {
        gate.completeError(http.ClientException('offline'));
      } else {
        gate.complete(
          http.Response(
            jsonEncode(expense(patches.single)),
            int.tryParse(mode) ?? 200,
          ),
        );
      }
      await t.pumpAndSettle();
      if (mode == 'success' || mode == 'custom') {
        expect(find.byType(EditExpenseScreen), findsNothing);
        expect(gets, 2);
        expect(find.text('Updated'), findsOneWidget);
      } else if (mode == '401') {
        expect(store.token, isNull);
        expect(find.text('Войти'), findsOneWidget);
      } else {
        expect(store.token, 'token');
        expect(find.byType(EditExpenseScreen), findsOneWidget);
        expect(patches.length, 1);
        expect(
          t
              .widget<TextField>(find.byKey(const ValueKey('total')))
              .controller!
              .text,
          '-12,50',
        );
        if (mode == 'network') {
          expect(t.widget<ElevatedButton>(submit).onPressed, isNotNull);
        } else {
          expect(t.widget<ElevatedButton>(submit).onPressed, isNull);
          await reveal(t, find.text('К списку'));
          await t.tap(find.text('К списку'));
          await t.pumpAndSettle();
          expect(gets, 2);
        }
      }
    });
  }
}
