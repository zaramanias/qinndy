import 'ui_helpers.dart';

import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:docagent_mobile/api/api_client.dart';
import 'package:docagent_mobile/screens/login_screen.dart';
import 'package:docagent_mobile/screens/edit_expense_screen.dart';

import 'add_expense_test.dart' show api, Store, expense;

void main() {
  for (final file in [true, null, false]) {
    test('delete result $file', () async {
      final client = api((r) async {
        expect(r.method, 'DELETE');
        expect(r.url.path, '/expenses/1');
        expect(r.headers['authorization'], 'Bearer token');
        expect(r.body, isEmpty);
        return http.Response(
          jsonEncode({
            'status': file == false ? 'partial' : 'ok',
            'expense_deleted': true,
            'file_deleted': file,
          }),
          200,
        );
      });
      addTearDown(client.close);
      final result = await client.deleteExpense('token', 1);
      expect(result.expenseDeleted, true);
      expect(result.fileDeleted, file);
    });
  }
  for (final e in <int, Matcher>{
    401: isA<AuthException>(),
    404: isA<ExpenseNotFoundException>(),
    409: isA<ExpenseConflictException>(),
    422: isA<ValidationException>(),
    500: isA<ServerException>(),
    200: isA<ResponseException>(),
  }.entries) {
    test('delete status ${e.key}', () async {
      final client = api((_) async => http.Response('{}', e.key));
      addTearDown(client.close);
      await expectLater(client.deleteExpense('t', 1), throwsA(e.value));
    });
  }
  for (final mode in [
    'ok',
    'manual',
    'partial',
    '401',
    '404',
    'network',
    '500',
    '409',
    '422',
    'save',
  ]) {
    testWidgets('delete UI $mode', (t) async {
      final store = Store();
      var gets = 0, deletes = 0;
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
          return http.Response('[]', 200);
        }
        if (r.method == 'GET') {
          gets++;
          return http.Response(
            jsonEncode(
              gets > 1
                  ? []
                  : [
                      expense({
                        'merchant': 'Shop',
                        'category': 'clothing',
                        'total': 12.5,
                        'date': '2026-09-23',
                      }),
                    ],
            ),
            200,
          );
        }
        if (r.method == 'DELETE') deletes++;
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
      final delete = find.widgetWithText(TextButton, 'Удалить расход');
      final save = find.widgetWithText(ElevatedButton, 'Сохранить');
      expect(delete, findsOneWidget);
      if (mode == 'save') {
        await reveal(t, save);
        await t.tap(save);
        await t.pump();
        expect(t.widget<TextButton>(delete).onPressed, isNull);
        gate.complete(http.Response('{}', 500));
        await t.pumpAndSettle();
        expect(deletes, 0);
        return;
      }
      await reveal(t, delete);
      await t.tap(delete);
      await t.pumpAndSettle();
      expect(find.text('Удалить этот расход?'), findsOneWidget);
      expect(find.text('Это действие нельзя отменить.'), findsOneWidget);
      expect(deletes, 0);
      await t.tap(find.text('Отмена'));
      await t.pumpAndSettle();
      expect(deletes, 0);
      await reveal(t, delete);
      await t.tap(delete);
      await t.pumpAndSettle();
      await t.tap(find.widgetWithText(TextButton, 'Удалить'));
      await t.pumpAndSettle();
      expect(deletes, 1);
      expect(t.widget<TextButton>(delete).onPressed, isNull);
      expect(t.widget<ElevatedButton>(save).onPressed, isNull);
      if (mode == 'network') {
        gate.completeError(http.ClientException('offline'));
      } else {
        gate.complete(
          http.Response(
            jsonEncode({
              'status': mode == 'partial' ? 'partial' : 'ok',
              'expense_deleted': true,
              'file_deleted': mode == 'manual' ? null : mode != 'partial',
            }),
            int.tryParse(mode) ?? 200,
          ),
        );
      }
      await t.pumpAndSettle();
      expect(deletes, 1);
      if (mode == '401') {
        expect(store.token, isNull);
        expect(find.text('Войти'), findsOneWidget);
      } else if (['ok', 'manual', 'partial', '404'].contains(mode)) {
        expect(find.byType(EditExpenseScreen), findsNothing);
        expect(gets, 2);
        expect(store.token, 'token');
        if (mode == 'partial') {
          expect(
            find.text('Расход удалён, но файл чека не удалось очистить.'),
            findsOneWidget,
          );
        }
        if (mode == '404') {
          expect(find.text('Расход уже недоступен.'), findsOneWidget);
        }
      } else {
        expect(store.token, 'token');
        expect(find.byType(EditExpenseScreen), findsOneWidget);
        expect(gets, 1);
        await reveal(t, find.text('К списку'));
        await t.tap(find.text('К списку'));
        await t.pumpAndSettle();
        expect(gets, 2);
      }
    });
  }
}
