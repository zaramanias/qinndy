import 'package:flutter_test/flutter_test.dart';
import 'package:docagent_mobile/api/api_client.dart';
import 'package:docagent_mobile/analytics/expense_analytics.dart';

Expense e(int id, String date, double total, [String category = 'food']) =>
    Expense(id, date, 'Shop $id', category, total, '', currency: 'EUR');
void main() {
  test('calendar boundaries, totals, groups, percentages and no mutation', () {
    final rows = [
      e(1, '2026-08-31', 100),
      e(2, '2026-09-01', 30),
      e(3, '2026-09-30', 10),
      e(4, '2026-10-01', 100),
      e(5, '2026-09-15', 60, 'home'),
    ];
    final result = ExpenseAnalytics.forMonth(rows, 2026, 9);
    expect(result.total, 100);
    expect(result.count, 3);
    expect(result.categories.map((c) => c.category), ['home', 'food']);
    expect(result.categories.last.count, 2);
    expect(result.categories.map((c) => c.percentage), [60, 40]);
    expect(rows.map((r) => r.id), [1, 2, 3, 4, 5]);
    expect(result.largest.map((r) => r.date), [
      '2026-09-15',
      '2026-09-01',
      '2026-09-30',
    ]);
  });
  test('negative totals, absolute largest limited to five', () {
    final rows = [
      e(1, '2026-09-01', -100, 'refund'),
      for (var i = 2; i < 9; i++) e(i, '2026-09-01', i.toDouble()),
    ];
    final result = ExpenseAnalytics.forMonth(rows, 2026, 9);
    expect(result.total, -65);
    expect(result.largest.map((e) => e.id), [1, 8, 7, 6, 5]);
    expect(result.categories.every((c) => c.percentage == 0), true);
  });
  test('zero and negative category percentages with positive month', () {
    final zero = ExpenseAnalytics.forMonth(
      [e(1, '2026-09-01', 10), e(2, '2026-09-02', -10)],
      2026,
      9,
    );
    expect(zero.total, 0);
    expect(zero.categories.single.percentage, 0);
    final positive = ExpenseAnalytics.forMonth(
      [e(1, '2026-09-01', 20), e(2, '2026-09-02', -10, 'other')],
      2026,
      9,
    );
    expect(positive.categories.map((c) => c.percentage), [200, -100]);
    final empty = ExpenseAnalytics.forMonth([], 2026, 9);
    expect(empty.count, 0);
    expect(empty.categories, isEmpty);
    expect(formatExpenseAmount(1245.5, 'EUR'), '1 245,50 EUR');
    expect(formatExpenseAmount(-12.5, 'EUR'), '-12,50 EUR');
  });
}
