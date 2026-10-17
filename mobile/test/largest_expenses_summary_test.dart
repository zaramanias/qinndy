import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:docagent_mobile/api/api_client.dart';
import 'package:docagent_mobile/widgets/largest_expenses_summary.dart';

void main() {
  Future<void> show(WidgetTester t, List<Expense> expenses, double total) =>
      t.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: SingleChildScrollView(
              padding: const EdgeInsets.all(16),
              child: LargestExpensesSummary(
                currency: 'EUR',
                expenses: expenses,
                monthlyTotal: total,
                categoryLabel: (id) => id == 'groceries' ? 'Продукты' : id,
              ),
            ),
          ),
        ),
      );
  const first = Expense(
    1,
    '2026-09-16',
    'Repsol Energia',
    'groceries',
    198,
    '',
    currency: 'EUR',
  );
  testWidgets('hero details, signed shares and actual top count', (t) async {
    await show(t, const [
      first,
      Expense(2, '2026-09-08', 'Amazon', 'custom', -50, '', currency: 'EUR'),
    ], 2000);
    expect(find.text('Самая крупная трата'), findsOneWidget);
    expect(find.text('Repsol Energia'), findsOneWidget);
    expect(find.text('198,00 EUR'), findsOneWidget);
    expect(find.text('Продукты · 2026-09-16'), findsOneWidget);
    expect(find.text('9,9% расходов месяца'), findsOneWidget);
    expect(find.text('custom · 2026-09-08'), findsOneWidget);
    expect(find.text('-50,00 EUR'), findsOneWidget);
    expect(find.text('-2,5%'), findsOneWidget);
    expect(
      find.text('Топ-2 расходов составили 7,4% всех затрат месяца'),
      findsOneWidget,
    );
  });
  testWidgets('at most five and signed top sum', (t) async {
    await show(t, [
      for (var i = 1; i <= 6; i++)
        Expense(i, '2026-09-01', 'Shop $i', 'custom', 10, '', currency: 'EUR'),
    ], 100);
    expect(find.text('Shop 5'), findsOneWidget);
    expect(find.text('Shop 6'), findsNothing);
    expect(
      find.text('Топ-5 расходов составили 50% всех затрат месяца'),
      findsOneWidget,
    );
  });
  for (final total in [0.0, -10.0]) {
    testWidgets('no percentages for monthly total $total', (t) async {
      await show(t, const [
        Expense(1, '2026-09-01', 'Refund', 'custom', -10, '', currency: 'EUR'),
      ], total);
      expect(find.text('-10,00 EUR'), findsOneWidget);
      expect(find.textContaining('%'), findsNothing);
      expect(find.textContaining('NaN'), findsNothing);
      expect(find.textContaining('Infinity'), findsNothing);
    });
  }
  for (final width in [320.0, 393.0, 430.0]) {
    testWidgets('long merchants fit at $width', (t) async {
      await t.binding.setSurfaceSize(Size(width, 900));
      addTearDown(() => t.binding.setSurfaceSize(null));
      await show(t, [
        for (var i = 0; i < 5; i++)
          Expense(
            i,
            '2026-09-16',
            'Очень длинное название магазина с несколькими словами $i',
            'groceries',
            1234567.89,
            '',
            currency: 'EUR',
          ),
      ], 7000000);
      await t.pumpAndSettle();
      expect(t.takeException(), isNull);
      expect(find.text('Самая крупная трата'), findsOneWidget);
    });
  }
}
