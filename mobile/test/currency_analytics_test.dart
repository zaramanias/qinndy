import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:docagent_mobile/api/api_client.dart';
import 'package:docagent_mobile/analytics/expense_analytics.dart';
import 'package:docagent_mobile/screens/analytics_screen.dart';
import 'package:docagent_mobile/widgets/category_distribution.dart';
import 'package:docagent_mobile/widgets/home_dashboard.dart';
import 'package:docagent_mobile/widgets/largest_expenses_summary.dart';

Expense row(
  int id,
  double amount,
  String? currency, {
  String category = 'food',
  String? date,
}) {
  final now = DateTime.now();
  return Expense(
    id,
    date ?? '${now.year}-${now.month.toString().padLeft(2, '0')}-01',
    'Synthetic $id',
    category,
    amount,
    '',
    currency: currency,
  );
}

ExpenseAnalytics analytics(List<Expense> rows) {
  final now = DateTime.now();
  return ExpenseAnalytics.forMonth(rows, now.year, now.month);
}

void main() {
  test(
    'known currency only; UNKNOWN excluded from all monetary calculations',
    () {
      final rows = [
        row(1, 30, 'GBP'),
        row(2, 10, 'GBP', category: 'home'),
        row(3, 999, null),
      ];
      final result = analytics(rows);
      expect(result.total, 40);
      expect(result.currency, 'GBP');
      expect(result.count, 3);
      expect(result.includedCount, 2);
      expect(result.unknownCount, 1);
      expect(result.categories.map((c) => c.total), [30, 10]);
      expect(result.categories.map((c) => c.percentage), [75, 25]);
      expect(result.largest.map((e) => e.id), [1, 2]);
      expect(rows.map((e) => e.id), [1, 2, 3]);
    },
  );
  test('mixed currencies suppress totals/categories/ranking, including zero-valued currencies', () {
    for (final rows in [
      [row(1, 10, 'EUR'), row(2, 20, 'GBP')],
      [row(1, 10, 'EUR'), row(2, 0, 'GBP'), row(3, 1000, null)],
    ]) {
      final result = analytics(rows);
      expect(result.total, isNull);
      expect(result.currency, isNull);
      expect(result.includedCount, 0);
      expect(result.mixedCurrencies, isTrue);
      expect(result.categories, isEmpty);
      expect(result.largest, isEmpty);
      expect(result.notice, contains('разных валютах'));
    }
  });
  test('empty / UNKNOWN-only do not imply EUR or a monetary zero', () {
    for (final rows in [
      <Expense>[],
      [row(1, 100, null)],
    ]) {
      final result = analytics(rows);
      expect(result.total, isNull);
      expect(result.totalLabel, '—');
      expect(result.categories, isEmpty);
      expect(result.largest, isEmpty);
      expect(result.mixedCurrencies, isFalse);
    }
    expect(analytics([row(1, 0, 'EUR')]).totalLabel, '0,00 EUR');
    expect(formatExpenseAmount(-1245.5, 'GBP'), '-1 245,50 GBP');
    expect(formatExpenseAmount(2, null), '2,00 —');
  });
  test('currency and unknown counts are month-scoped', () {
    final result = ExpenseAnalytics.forMonth(
      [
        row(1, 10, 'EUR', date: '2030-01-01'),
        row(2, 100, 'GBP', date: '2030-02-01'),
        row(3, 999, null, date: '2030-02-01'),
      ],
      2030,
      1,
    );
    expect(result.totalLabel, '10,00 EUR');
    expect(result.unknownCount, 0);
    expect(result.mixedCurrencies, isFalse);
  });

  final cases = <String, List<Expense>>{
    'empty': [],
    'unknown': [row(1, 999, null)],
    'EUR': [row(1, 30, 'EUR')],
    'GBP': [row(1, 30, 'GBP')],
    'EUR + UNKNOWN': [row(1, 30, 'EUR'), row(2, 999, null), row(3, 500, null)],
    'mixed': [row(1, 30, 'EUR'), row(2, 20, 'GBP'), row(3, 999, null)],
  };
  for (final entry in cases.entries) {
    for (final dashboard in [true, false]) {
      testWidgets(
        '${dashboard ? 'dashboard' : 'analytics'} ${entry.key} safe totals and notices',
        (t) async {
          await t.binding.setSurfaceSize(const Size(320, 1500));
          addTearDown(() => t.binding.setSurfaceSize(null));
          final result = analytics(entry.value);
          await t.pumpWidget(
            MaterialApp(
              home: Scaffold(
                body: dashboard
                    ? SingleChildScrollView(
                        child: HomeSummary(
                          expenses: entry.value,
                          labels: const {},
                          onAll: () {},
                        ),
                      )
                    : AnalyticsScreen(
                        expenses: entry.value,
                        categories: const [],
                      ),
              ),
            ),
          );
          await t.pumpAndSettle();
          if (result.total != null) {
            expect(find.text(result.totalLabel), findsWidgets);
            if (dashboard) {
              expect(
                find.text(
                  '•  Средний расход ${formatExpenseAmount(result.total! / result.includedCount, result.currency)}',
                ),
                findsOneWidget,
              );
            } else {
              expect(find.byType(CategoryDistribution), findsOneWidget);
              final distribution = t.widget<CategoryDistribution>(
                find.byType(CategoryDistribution),
              );
              expect(distribution.currency, result.currency);
              expect(distribution.monthlyTotal, 30);
            }
          } else {
            expect(find.text('—'), findsWidgets);
            expect(find.byType(CategoryDistribution), findsNothing);
            expect(find.byType(LargestExpensesSummary), findsNothing);
            expect(find.textContaining('0,00 EUR'), findsNothing);
            expect(find.textContaining('Средний расход'), findsNothing);
          }
          if (result.unknownCount > 0) {
            expect(find.text(result.unknownNotice!), findsOneWidget);
          }
          if (result.mixedCurrencies) {
            expect(
              find.textContaining('Расходы в разных валютах.'),
              findsWidgets,
            );
            expect(find.textContaining('50,00'), findsNothing);
          }
          expect(find.textContaining('€'), findsNothing);
          expect(t.takeException(), isNull);
        },
      );
    }
  }
  testWidgets(
    'previous-month currency and excluded UNKNOWN are independently visible',
    (t) async {
      final now = DateTime.now();
      final previous = DateTime(now.year, now.month - 1, 1);
      final date =
          '${previous.year}-${previous.month.toString().padLeft(2, '0')}-01';
      await t.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: SingleChildScrollView(
              child: HomeSummary(
                expenses: [
                  row(1, 10, 'EUR'),
                  row(2, 20, 'GBP', date: date),
                  row(3, 999, null, date: date),
                ],
                labels: const {},
                onAll: () {},
              ),
            ),
          ),
        ),
      );
      expect(find.text('10,00 EUR'), findsWidgets);
      expect(find.text('20,00 GBP'), findsOneWidget);
      expect(find.textContaining('Без указанной валюты: 1.'), findsOneWidget);
    },
  );
  testWidgets(
    'largest rows use own currency; mixed/UNKNOWN cannot get shares or summed top',
    (t) async {
      await t.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: SingleChildScrollView(
              child: LargestExpensesSummary(
                expenses: [
                  row(1, 30, 'GBP'),
                  row(2, 20, 'EUR'),
                  row(3, 10, null),
                ],
                monthlyTotal: 60,
                currency: 'GBP',
                categoryLabel: (s) => s,
              ),
            ),
          ),
        ),
      );
      expect(find.text('30,00 GBP'), findsOneWidget);
      expect(find.text('20,00 EUR'), findsOneWidget);
      expect(find.text('10,00 —'), findsOneWidget);
      expect(find.text('Самая крупная трата'), findsNothing);
      expect(find.textContaining('%'), findsNothing);
      expect(find.textContaining('Топ-'), findsNothing);
      expect(find.textContaining('€'), findsNothing);
    },
  );
}
