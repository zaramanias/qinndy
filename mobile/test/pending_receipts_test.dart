import 'package:flutter/foundation.dart';

import 'ui_helpers.dart';

import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:docagent_mobile/api/api_client.dart';
import 'package:docagent_mobile/screens/login_screen.dart';
import 'package:docagent_mobile/screens/receipt_review_screen.dart';
import 'package:docagent_mobile/screens/expenses_screen.dart';

import 'add_expense_test.dart' show api, Store;
import 'receipt_flow_test.dart' show snapshot;

void _legacyWidgets(String name, Future<void> Function(WidgetTester) body) {
  testWidgets(
    name,
    body,
    variant: TargetPlatformVariant({TargetPlatform.linux}),
  );
}

void main() {
  test('pending list parses full ordered snapshots and empty', () async {
    var count = 0;
    final client = api((r) async {
      expect(r.url.path, '/receipts/pending');
      expect(r.headers['authorization'], 'Bearer token');
      return http.Response(
        jsonEncode(
          count++ == 0
              ? [
                  snapshot(),
                  {
                    ...snapshot(date: '2026-09-24'),
                    'pending_receipt_id': 'second',
                  },
                ]
              : [],
        ),
        200,
      );
    });
    addTearDown(client.close);
    final rows = await client.getPendingReceipts('token');
    expect(rows.map((r) => r.pendingReceiptId), ['opaque', 'second']);
    expect(rows.first.analysis.receipt.date, isNull);
    expect(await client.getPendingReceipts('token'), isEmpty);
  });
  for (final mode in ['malformed', '401', '500', 'network']) {
    test('pending error $mode', () async {
      final client = api((_) async {
        if (mode == 'network') throw http.ClientException('offline');
        return http.Response('{}', int.tryParse(mode) ?? 200);
      });
      addTearDown(client.close);
      await expectLater(
        client.getPendingReceipts('t'),
        throwsA(
          mode == '401'
              ? isA<AuthException>()
              : mode == '500'
              ? isA<ServerException>()
              : mode == 'network'
              ? isA<NetworkException>()
              : isA<ResponseException>(),
        ),
      );
    });
  }
  for (final mode in [
    'confirm',
    'cancel',
    '404',
    'network',
    '401',
    'empty',
    'multiple',
  ]) {
    _legacyWidgets('stored token restores pending $mode', (t) async {
      final store = Store();
      var pendingGets = 0, expenseGets = 0, finished = false;
      final client = api((r) async {
        if (r.url.path == '/auth/me') {
          return http.Response(
            '{"id":1,"email":"a@example.com","name":"Alice","primary_currency":"EUR","currency_selection_required":false,"currency_change_allowed":false}',
            200,
          );
        }
        if (r.url.path == '/categories') return http.Response('[]', 200);
        if (r.url.path == '/expenses') {
          expenseGets++;
          return http.Response(
            '[{"id":1,"merchant":"Expense","category":"clothing","total":10,"date":"2026-09-24","filename":"manual"}]',
            200,
          );
        }
        if (r.url.path == '/receipts/pending') {
          pendingGets++;
          if (mode == '401') return http.Response('{}', 401);
          if (mode == 'network' && pendingGets == 1) {
            throw http.ClientException('offline');
          }
          return http.Response(
            jsonEncode(
              finished || mode == 'empty'
                  ? []
                  : [
                      snapshot(date: '2026-09-24'),
                      if (mode == 'multiple')
                        {...snapshot(), 'pending_receipt_id': 'second'},
                    ],
            ),
            200,
          );
        }
        expect(r.url.path, isNot('/receipts/prepare'));
        if (r.method == 'POST') {
          expect(r.url.path, '/receipts/pending/opaque/confirm');
          finished = true;
          return http.Response(
            jsonEncode({
              'status': 'ok',
              'duplicate_purchase': false,
              'receipt': jsonDecode(r.body),
            }),
            200,
          );
        }
        expect(r.method, 'DELETE');
        finished = true;
        return http.Response('{"status":"ok"}', mode == '404' ? 404 : 200);
      });
      addTearDown(client.close);
      await t.pumpWidget(
        MaterialApp(
          home: LoginScreen(client: client, tokenStore: store),
        ),
      );
      await t.pumpAndSettle();
      if (mode == '401') {
        expect(store.token, isNull);
        expect(find.text('Войти'), findsOneWidget);
        return;
      }
      await t.tap(find.text('Расходы').last);
      await t.pumpAndSettle();
      expect(find.text('Expense'), findsOneWidget);
      if (mode == 'empty') {
        expect(find.text('Незавершённые чеки'), findsNothing);
        return;
      }
      if (mode == 'network') {
        expect(store.token, 'token');
        expect(
          find.text('Не удалось загрузить незавершённые чеки'),
          findsOneWidget,
        );
        await t.tap(find.byKey(const ValueKey('pending-retry')));
        await t.pumpAndSettle();
      }
      expect(find.text('Незавершённые чеки'), findsOneWidget);
      expect(find.text('12.50 · 2026-09-24'), findsOneWidget);
      if (mode == 'multiple') expect(find.text('12.50'), findsOneWidget);
      expect(find.byType(ReceiptReviewScreen), findsNothing);
      await t.tap(find.text('Продолжить').first);
      await t.pumpAndSettle();
      expect(find.byType(ReceiptReviewScreen), findsOneWidget);
      expect(find.text('Камера'), findsNothing);
      await reveal(
        t,
        find.text(mode == 'confirm' ? 'Подтвердить' : 'Отменить'),
      );
      await t.tap(find.text(mode == 'confirm' ? 'Подтвердить' : 'Отменить'));
      await t.pumpAndSettle();
      expect(find.byType(ReceiptReviewScreen), findsNothing);
      expect(find.text('Незавершённые чеки'), findsNothing);
      expect(expenseGets, mode == 'confirm' ? 2 : 1);
      expect(pendingGets, mode == 'network' ? 3 : 2);
    });
  }
  _legacyWidgets('concurrent 401 invokes auth callback once', (t) async {
    var calls = 0;
    final client = api(
      (r) async => http.Response(
        r.url.path == '/categories' ? '[]' : '{}',
        r.url.path == '/categories' ? 200 : 401,
      ),
    );
    addTearDown(client.close);
    await t.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: ExpensesScreen(
            client: client,
            token: 'token',
            onUnauthorized: () async {
              calls++;
            },
          ),
        ),
      ),
    );
    await t.pumpAndSettle();
    expect(calls, 1);
  });
}
