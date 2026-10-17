import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:docagent_mobile/analytics/expense_analytics.dart';
import 'package:docagent_mobile/widgets/category_distribution.dart';
import 'package:docagent_mobile/screens/analytics_screen.dart';
import 'package:docagent_mobile/api/api_client.dart';

void main() {
  final categories = List.generate(
    5,
    (i) => CategoryExpenses('category$i', 20, 1, 20),
  );
  for (final width in [320.0, 393.0, 430.0]) {
    testWidgets('collapse and expand without changing bar at $width', (
      t,
    ) async {
      await t.binding.setSurfaceSize(Size(width, 900));
      addTearDown(() => t.binding.setSurfaceSize(null));
      await t.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: SingleChildScrollView(
              child: CategoryDistribution(
                currency: 'EUR',
                categories: categories,
                monthlyTotal: 100,
                label: (id) => id,
              ),
            ),
          ),
        ),
      );
      expect(find.text('category2'), findsOneWidget);
      expect(find.text('category3'), findsNothing);
      expect(find.text('Показать ещё 2'), findsOneWidget);
      final sizes = [
        for (var i = 0; i < 5; i++)
          t.getSize(find.byKey(ValueKey('segment-category$i'))),
      ];
      await t.tap(find.text('Показать ещё 2'));
      await t.pumpAndSettle();
      expect(find.text('category4'), findsOneWidget);
      expect(find.text('Свернуть'), findsOneWidget);
      for (var i = 0; i < 5; i++) {
        expect(t.getSize(find.byKey(ValueKey('segment-category$i'))), sizes[i]);
      }
      expect(t.takeException(), isNull);
      await t.tap(find.text('Свернуть'));
      await t.pumpAndSettle();
      expect(find.text('category3'), findsNothing);
      expect(t.takeException(), isNull);
    });
  }
  for (final count in [0, 1, 3]) {
    testWidgets('no toggle for $count categories', (t) async {
      await t.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: CategoryDistribution(
              currency: 'EUR',
              categories: categories.take(count).toList(),
              monthlyTotal: 100,
              label: (id) => id,
            ),
          ),
        ),
      );
      expect(find.byType(TextButton), findsNothing);
    });
  }
  testWidgets('month change resets expansion', (t) async {
    await t.binding.setSurfaceSize(const Size(393, 1800));
    addTearDown(() => t.binding.setSurfaceSize(null));
    await t.pumpWidget(
      MaterialApp(
        home: AnalyticsScreen(
          now: DateTime(2026, 9, 24),
          expenses: [
            for (final month in ['08', '09'])
              for (var i = 0; i < 5; i++)
                Expense(
                  i,
                  '2026-$month-01',
                  'Shop $i',
                  'category$i',
                  20,
                  '',
                  currency: 'EUR',
                ),
          ],
          categories: const [],
        ),
      ),
    );
    await t.tap(find.text('Показать ещё 2'));
    await t.pumpAndSettle();
    expect(find.text('Свернуть'), findsOneWidget);
    await t.tap(find.byKey(const ValueKey('previous-month')));
    await t.pumpAndSettle();
    expect(find.text('Показать ещё 2'), findsOneWidget);
    expect(find.text('Свернуть'), findsNothing);
    await t.tap(find.byKey(const ValueKey('next-month')));
    await t.pumpAndSettle();
    expect(find.text('Показать ещё 2'), findsOneWidget);
  });
}
