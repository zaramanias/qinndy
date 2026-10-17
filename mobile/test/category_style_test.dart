import 'package:docagent_mobile/widgets/home_dashboard.dart';
import 'package:docagent_mobile/api/api_client.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:docagent_mobile/category_style.dart';
import 'package:docagent_mobile/analytics/expense_analytics.dart';
import 'package:docagent_mobile/widgets/category_distribution.dart';

void main() {
  for (final id in ['groceries', 'custom']) {
    testWidgets('shared expense row uses style for $id', (t) async {
      await t.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: HomeExpenseRow(
              expense: Expense(
                1,
                '2026-09-01',
                'Shop',
                id,
                12,
                '',
                currency: 'EUR',
              ),
              label: id,
              onTap: () {},
            ),
          ),
        ),
      );
      final icon = t.widget<Icon>(find.byIcon(categoryStyle(id).icon));
      expect(icon.color, categoryStyle(id).color);
      expect(find.text('Shop'), findsOneWidget);
      expect(t.takeException(), isNull);
    });
  }
  testWidgets('zero shares have no bar', (t) async {
    await t.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: CategoryDistribution(
            currency: 'EUR',
            categories: const [CategoryExpenses('other', 0, 1, 0)],
            monthlyTotal: 1,
            label: (id) => id,
          ),
        ),
      ),
    );
    expect(find.byKey(const ValueKey('category-segments')), findsNothing);
  });

  test('all canonical styles and fallback', () {
    expect(
      categoryStyles.keys.toSet(),
      'groceries restaurants beauty sports books home clothing transport housing subscriptions travel education school child gifts work health pets electronics other'
          .split(' ')
          .toSet(),
    );
    expect(categoryStyle('custom'), same(categoryStyle('other')));
    expect(categoryStyle('groceries').icon, Icons.shopping_basket_rounded);
    expect(categoryStyle('groceries').color, const Color(0xFF63A86B));
    expect(categoryStyle('transport').icon, Icons.directions_car_rounded);
    expect(categoryStyle('transport').color, const Color(0xFF527FA8));
  });
  const categories = [
    CategoryExpenses('groceries', 60, 1, 60),
    CategoryExpenses('transport', 30, 1, 30),
    CategoryExpenses('other', 0, 1, 0),
    CategoryExpenses('custom', -10, 1, -10),
  ];
  for (final width in [320.0, 393.0, 430.0]) {
    testWidgets('proportional positive segments fit $width', (t) async {
      await t.binding.setSurfaceSize(Size(width, 900));
      addTearDown(() => t.binding.setSurfaceSize(null));
      await t.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: CategoryDistribution(
              currency: 'EUR',
              categories: categories,
              monthlyTotal: 80,
              label: (id) => id,
            ),
          ),
        ),
      );
      final first = t
          .getSize(find.byKey(const ValueKey('segment-groceries')))
          .width;
      final second = t
          .getSize(find.byKey(const ValueKey('segment-transport')))
          .width;
      expect(first / second, closeTo(2, 0.0001));
      expect(
        first + second,
        closeTo(
          t.getSize(find.byKey(const ValueKey('category-segments'))).width,
          0.0001,
        ),
      );
      expect(find.byKey(const ValueKey('segment-other')), findsNothing);
      expect(find.byKey(const ValueKey('segment-custom')), findsNothing);
      await t.tap(find.text('Показать ещё 1'));
      await t.pumpAndSettle();
      expect(find.text('-10%'), findsOneWidget);
      expect(t.takeException(), isNull);
    });
  }
  for (final total in [0.0, -10.0]) {
    testWidgets('no bar at $total', (t) async {
      await t.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: CategoryDistribution(
              currency: 'EUR',
              categories: categories,
              monthlyTotal: total,
              label: (id) => id,
            ),
          ),
        ),
      );
      expect(find.byKey(const ValueKey('category-segments')), findsNothing);
      expect(t.takeException(), isNull);
    });
  }
}
