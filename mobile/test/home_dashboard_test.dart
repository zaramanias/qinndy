import 'package:docagent_mobile/widgets/home_dashboard.dart';
import 'package:docagent_mobile/widgets/qinndy_header.dart';

import 'ui_helpers.dart';

import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:docagent_mobile/screens/login_screen.dart';
import 'package:docagent_mobile/screens/add_expense_screen.dart';
import 'package:docagent_mobile/screens/receipt_review_screen.dart';
import 'package:docagent_mobile/screens/analytics_screen.dart';
import 'package:docagent_mobile/screens/edit_expense_screen.dart';

import 'add_expense_test.dart' show api, Store;

void main() {
  for (final platform in [TargetPlatform.iOS, TargetPlatform.android]) {
    for (final width in [320.0, 393.0, 430.0]) {
      testWidgets('home layout safe scroll and real data $width $platform', (
        t,
      ) async {
        t.view.physicalSize = Size(width, 852);
        t.view.devicePixelRatio = 1;
        t.view.padding = const FakeViewPadding(top: 59, bottom: 34);
        addTearDown(t.view.reset);
        final now = DateTime.now();
        final date = '${now.year}-${now.month.toString().padLeft(2, '0')}-01';
        final client = api((r) async {
          if (r.url.path == '/auth/me') {
            return http.Response(
              '{"id":1,"email":"alice@example.com","name":"Alice","primary_currency":"EUR","currency_selection_required":false,"currency_change_allowed":false}',
              200,
            );
          }
          if (r.url.path == '/categories') {
            return http.Response(
              '[{"id":"groceries","labels":{"ru":"Продукты"}}]',
              200,
              headers: {'content-type': 'application/json; charset=utf-8'},
            );
          }
          if (r.url.path == '/receipts/pending') {
            return http.Response('[]', 200);
          }
          return http.Response(
            jsonEncode(
              List.generate(
                6,
                (i) => {
                  'id': i,
                  'merchant': 'Real shop $i',
                  'category': 'groceries',
                  'total': 10.0,
                  'date': date,
                  'filename': '',
                  'currency': 'EUR',
                },
              ),
            ),
            200,
          );
        });
        addTearDown(client.close);
        await t.pumpWidget(
          MaterialApp(
            theme: ThemeData(platform: platform),
            home: LoginScreen(client: client, tokenStore: Store()),
          ),
        );
        await t.pumpAndSettle();
        expect(find.textContaining('Alice'), findsOneWidget);
        expect(find.byType(QinndyHeader), findsOneWidget);

        expect(find.text('60,00 EUR'), findsWidgets);
        expect(find.text('•  6 операций в этом месяце'), findsOneWidget);
        final headerY = t.getTopLeft(find.text('Расходы').first).dy;
        final navY = t.getTopLeft(find.text('Главная')).dy;
        await t.drag(
          find.byKey(const ValueKey('home-scroll')),
          const Offset(0, -650),
        );
        await t.pumpAndSettle();
        expect(t.getTopLeft(find.text('Расходы').first).dy, headerY);
        expect(t.getTopLeft(find.text('Главная')).dy, navY);
        expect(headerY, greaterThanOrEqualTo(59));
        expect(t.takeException(), isNull);
        await t.tap(find.text('Расходы').last);
        await t.pumpAndSettle();
        expect(find.text('Все расходы'), findsOneWidget);
        expect(find.byType(QinndyHeader), findsOneWidget);
        expect(t.takeException(), isNull);
        expect(find.text('Real shop 0'), findsOneWidget);
        await t.tap(find.text('Real shop 0'));
        await t.pumpAndSettle();
        expect(find.byType(EditExpenseScreen), findsOneWidget);
        await t.binding.handlePopRoute();
        await t.pumpAndSettle();
        await t.tap(find.text('Главная'));
        await t.pumpAndSettle();

        await reveal(t, find.text('Добавить расход'));
        await t.tap(find.text('Добавить расход').last);
        await t.pumpAndSettle();
        expect(find.byType(AddExpenseScreen), findsOneWidget);
        await t.binding.handlePopRoute();
        await t.pumpAndSettle();

        await reveal(t, find.text('Добавить чек'));
        await t.tap(find.text('Добавить чек').last);
        await t.pumpAndSettle();
        expect(find.byType(ReceiptReviewScreen), findsOneWidget);
        await t.binding.handlePopRoute();
        await t.pumpAndSettle();
        await t.tap(find.text('Статистика').last);
        await t.pumpAndSettle();
        expect(find.byType(AnalyticsScreen), findsOneWidget);
        expect(find.byType(QinndyHeader), findsOneWidget);
        expect(find.text('Аналитика'), findsNothing);
        expect(t.takeException(), isNull);
        expect(
          t.getTopLeft(find.byKey(const ValueKey('previous-month'))).dy,
          greaterThan(t.getBottomLeft(find.byType(QinndyHeader)).dy),
        );
        expect(find.text('Главная'), findsOneWidget);
        await t.tap(find.text('Главная'));
        await t.pumpAndSettle();
        await t.tap(find.text('Ассистент'));
        await t.pumpAndSettle();
        expect(find.text('Ассистент qinndy'), findsOneWidget);
        expect(find.byTooltip('Отправить'), findsOneWidget);
        expect(t.takeException(), isNull);
        await t.tap(find.byType(CircleAvatar));
        await t.pumpAndSettle();
        expect(find.text('alice@example.com'), findsOneWidget);
        expect(find.byType(QinndyHeader), findsOneWidget);
        expect(
          t
              .getSize(
                find
                    .ancestor(
                      of: find.text('Выйти'),
                      matching: find.byType(HomePanel),
                    )
                    .first,
              )
              .height,
          lessThan(350),
        );
        await t.binding.handlePopRoute();
        await t.pumpAndSettle();
        expect(find.text('Ассистент qinndy'), findsOneWidget);
        await t.tap(find.byType(CircleAvatar));
        await t.pumpAndSettle();
        expect(find.text('Выйти'), findsOneWidget);
        expect(t.takeException(), isNull);
      });
    }
  }
}
