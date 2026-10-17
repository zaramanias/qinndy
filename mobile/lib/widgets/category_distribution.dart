import 'package:flutter/material.dart';

import '../analytics/expense_analytics.dart';
import '../category_style.dart';
import 'home_dashboard.dart';

class CategoryDistribution extends StatefulWidget {
  final List<CategoryExpenses> categories;
  final double monthlyTotal;
  final String currency;
  final String Function(String) label;
  const CategoryDistribution({
    super.key,
    required this.categories,
    required this.monthlyTotal,
    required this.currency,
    required this.label,
  });

  @override
  State<CategoryDistribution> createState() => _CategoryDistributionState();
}

class _CategoryDistributionState extends State<CategoryDistribution> {
  bool _expanded = false;

  @override
  Widget build(BuildContext context) {
    final categories = widget.categories;
    final visibleCount = _expanded
        ? categories.length
        : categories.length.clamp(0, 3);
    final positive = categories
        .where((c) => c.percentage.isFinite && c.percentage > 0)
        .toList();
    final sum = positive.fold(0.0, (s, c) => s + c.percentage);
    return HomePanel(
      child: Column(
        children: [
          if (widget.monthlyTotal > 0 && sum > 0 && sum.isFinite) ...[
            LayoutBuilder(
              builder: (context, constraints) => ClipRRect(
                borderRadius: BorderRadius.circular(8),
                child: Row(
                  key: const ValueKey('category-segments'),
                  children: [
                    for (final c in positive)
                      SizedBox(
                        key: ValueKey('segment-${c.category}'),
                        width: constraints.maxWidth * (c.percentage / sum),
                        height: 16,
                        child: ColoredBox(
                          color: categoryStyle(c.category).color,
                        ),
                      ),
                  ],
                ),
              ),
            ),
            const SizedBox(height: 20),
          ],
          AnimatedSize(
            duration: const Duration(milliseconds: 200),
            alignment: Alignment.topCenter,
            child: Column(
              children: [
                for (var i = 0; i < visibleCount; i++) ...[
                  if (i > 0)
                    const Divider(height: 24, color: Color(0xFFE2EEE4)),
                  Row(
                    children: [
                      CategoryBadge(categories[i].category),
                      const SizedBox(width: 12),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              widget.label(categories[i].category),
                              style: const TextStyle(
                                fontWeight: FontWeight.w600,
                              ),
                            ),
                            const SizedBox(height: 6),
                            Wrap(
                              spacing: 12,
                              runSpacing: 4,
                              children: [
                                Text(
                                  '${categories[i].percentage.toStringAsFixed(1).replaceAll('.', ',').replaceAll(',0', '')}%',
                                  style: TextStyle(
                                    color: categoryStyle(categories[i].category)
                                        .color,
                                  ),
                                ),
                                Text(
                                  formatExpenseAmount(
                                    categories[i].total,
                                    widget.currency,
                                  ),
                                  style: const TextStyle(color: homeInk),
                                ),
                              ],
                            ),
                          ],
                        ),
                      ),
                    ],
                  ),
                ],
              ],
            ),
          ),
          if (categories.length > 3)
            TextButton.icon(
              onPressed: () => setState(() => _expanded = !_expanded),
              style: TextButton.styleFrom(foregroundColor: homeGreen),
              iconAlignment: IconAlignment.end,
              icon: Icon(
                _expanded
                    ? Icons.keyboard_arrow_up_rounded
                    : Icons.keyboard_arrow_down_rounded,
              ),
              label: Text(
                _expanded
                    ? 'Свернуть'
                    : 'Показать ещё ${categories.length - 3}',
              ),
            ),
        ],
      ),
    );
  }
}
