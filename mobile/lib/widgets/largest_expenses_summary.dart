import '../category_style.dart';

import 'package:flutter/material.dart';

import '../analytics/expense_analytics.dart';
import '../api/api_client.dart';
import 'home_dashboard.dart';

/// Presents the existing absolute-value ranking; all amounts remain signed.
class LargestExpensesSummary extends StatelessWidget {
  final List<Expense> expenses;
  final double? monthlyTotal;
  final String? currency;
  final String Function(String) categoryLabel;

  const LargestExpensesSummary({
    super.key,
    required this.expenses,
    required this.monthlyTotal,
    this.currency,
    required this.categoryLabel,
  });

  String _percentage(double amount) {
    final value = (amount / monthlyTotal! * 100).toStringAsFixed(1);
    return '${value.endsWith('.0') ? value.substring(0, value.length - 2) : value.replaceAll('.', ',')}%';
  }

  String _details(Expense expense) =>
      '${categoryLabel(expense.category)} · ${expense.date}';

  @override
  Widget build(BuildContext context) {
    final top = expenses.take(5).toList();
    if (top.isEmpty) return const SizedBox.shrink();
    final hero = top.first;
    final comparable =
        currency != null &&
        monthlyTotal != null &&
        monthlyTotal! > 0 &&
        expenses.every((e) => e.currency == currency);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        HomePanel(
          color: const Color(0xFFECF8E9),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              CategoryBadge(hero.category),
              const SizedBox(height: 12),
              Text(
                currency != null &&
                        expenses.every((e) => e.currency == currency)
                    ? 'Самая крупная трата'
                    : 'Расход',
                style: const TextStyle(color: homeMuted),
              ),
              const SizedBox(height: 16),
              Text(
                hero.merchant,
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(
                  fontSize: 20,
                  fontWeight: FontWeight.w600,
                  color: homeInk,
                ),
              ),
              const SizedBox(height: 8),
              FittedBox(
                fit: BoxFit.scaleDown,
                alignment: Alignment.centerLeft,
                child: Text(
                  formatExpenseAmount(hero.total, hero.currency),
                  style: const TextStyle(
                    fontSize: 36,
                    fontWeight: FontWeight.w800,
                    color: homeInk,
                  ),
                ),
              ),
              const SizedBox(height: 12),
              Text(_details(hero), style: const TextStyle(color: homeMuted)),
              if (comparable) ...[
                const SizedBox(height: 12),
                Text(
                  '${_percentage(hero.total)} расходов месяца',
                  style: const TextStyle(
                    color: homeInk,
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ],
            ],
          ),
        ),
        if (top.length > 1) ...[
          const SizedBox(height: 12),
          HomePanel(
            child: Column(
              children: [
                for (var i = 1; i < top.length; i++) ...[
                  if (i > 1)
                    const Divider(height: 28, color: Color(0xFFE2EEE4)),
                  Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      CategoryBadge(top[i].category, size: 16),
                      const SizedBox(width: 8),
                      Expanded(
                        flex: 3,
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              top[i].merchant,
                              maxLines: 2,
                              overflow: TextOverflow.ellipsis,
                              style: const TextStyle(
                                fontWeight: FontWeight.w600,
                                color: homeInk,
                              ),
                            ),
                            const SizedBox(height: 6),
                            Text(
                              _details(top[i]),
                              style: const TextStyle(
                                fontSize: 12,
                                color: homeMuted,
                              ),
                            ),
                          ],
                        ),
                      ),
                      const SizedBox(width: 12),
                      Expanded(
                        flex: 2,
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.end,
                          children: [
                            FittedBox(
                              fit: BoxFit.scaleDown,
                              child: Text(
                                formatExpenseAmount(
                                  top[i].total,
                                  top[i].currency,
                                ),
                                style: const TextStyle(
                                  fontWeight: FontWeight.w700,
                                  color: homeInk,
                                ),
                              ),
                            ),
                            if (comparable) ...[
                              const SizedBox(height: 6),
                              Text(
                                _percentage(top[i].total),
                                style: const TextStyle(
                                  color: homeMuted,
                                  fontSize: 12,
                                ),
                              ),
                            ],
                          ],
                        ),
                      ),
                    ],
                  ),
                ],
              ],
            ),
          ),
        ],
        if (comparable)
          Padding(
            padding: const EdgeInsets.fromLTRB(4, 16, 4, 0),
            child: Text(
              'Топ-${top.length} расходов составили ${_percentage(top.fold<double>(0, (sum, e) => sum + e.total))} всех затрат месяца',
              style: const TextStyle(color: homeMuted, height: 1.5),
            ),
          ),
      ],
    );
  }
}
