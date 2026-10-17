import 'ui_helpers.dart';

import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:docagent_mobile/api/api_client.dart';
import 'package:docagent_mobile/screens/analytics_screen.dart';
import 'package:docagent_mobile/screens/login_screen.dart';

import 'add_expense_test.dart' show api, Store;

void main() {
  testWidgets('local summary labels navigation and empty month', (t) async {
    await t.pumpWidget(
      MaterialApp(
        home: AnalyticsScreen(
          now: DateTime(2026, 9, 24),
          expenses: const [
            Expense(
              1,
              '2026-09-01',
              'Shop',
              'groceries',
              100,
              '',
              currency: 'EUR',
            ),
            Expense(
              2,
              '2026-09-30',
              'Other',
              'custom',
              -20,
              '',
              currency: 'EUR',
            ),
          ],
          categories: const [
            CategoryInfo('groceries', {'ru': 'Продукты'}),
          ],
        ),
      ),
    );
    expect(find.text('Расходы за сентябрь 2026'), findsOneWidget);
    expect(find.text('80,00 EUR'), findsOneWidget);
    expect(find.text('2 расходов'), findsOneWidget);
    expect(find.text('Продукты'), findsOneWidget);
    expect(find.text('custom'), findsOneWidget);
    expect(find.text('125%'), findsOneWidget);
    await reveal(t, find.text('Крупнейшие расходы'));
    expect(find.text('Крупнейшие расходы'), findsOneWidget);
    expect(find.text('Shop'), findsOneWidget);
    await t.scrollUntilVisible(
      find.byKey(const ValueKey('next-month')),
      -250,
      scrollable: find.byType(Scrollable).last,
    );
    expect(
      t.widget<IconButton>(find.byKey(const ValueKey('next-month'))).onPressed,
      isNull,
    );
    await reveal(t, find.byKey(const ValueKey('previous-month')));
    await t.tap(find.byKey(const ValueKey('previous-month')));
    await t.pumpAndSettle();
    expect(find.text('Расходы за август 2026'), findsOneWidget);
    expect(find.text('За этот месяц расходов нет'), findsOneWidget);
    expect(find.text('—'), findsOneWidget);
    expect(find.text('0 расходов'), findsOneWidget);
    expect(find.text('Крупнейшие расходы'), findsNothing);
    await t.tap(find.byKey(const ValueKey('next-month')));
    await t.pumpAndSettle();
    expect(find.text('Расходы за сентябрь 2026'), findsOneWidget);
  });
  testWidgets('opens without GET, category failure fallback, refresh parent', (
    t,
  ) async {
    var expenseGets = 0;
    final requests = <String>[];
    final now = DateTime.now();
    final date = '${now.year}-${now.month.toString().padLeft(2, '0')}-01';
    final client = api((r) async {
      requests.add(r.url.path);
      if (r.url.path == '/auth/me') {
        return http.Response(
          '{"id":1,"email":"a@example.com","name":"Alice","primary_currency":"EUR","currency_selection_required":false,"currency_change_allowed":false}',
          200,
        );
      }
      if (r.url.path == '/categories') return http.Response('{}', 500);
      if (r.url.path == '/receipts/pending') return http.Response('[]', 200);
      expenseGets++;
      return http.Response(
        jsonEncode([
          {
            'id': 1,
            'merchant': 'Shop',
            'category': 'groceries',
            'total': 12.5,
            'date': date,
            'filename': '',
            'currency': 'EUR',
          },
        ]),
        200,
      );
    });
    addTearDown(client.close);
    await t.pumpWidget(
      MaterialApp(
        home: LoginScreen(client: client, tokenStore: Store()),
      ),
    );
    await t.pumpAndSettle();
    final count = requests.length;
    await t.tap(find.text('Статистика'));
    await t.pumpAndSettle();
    expect(find.byType(AnalyticsScreen), findsOneWidget);
    expect(requests.length, count);
    expect(find.text('groceries'), findsOneWidget);
    expect(find.text('12,50 EUR'), findsWidgets);
    expect(find.text('Обновить данные'), findsNothing);
    expect(expenseGets, 1);
  });
}
