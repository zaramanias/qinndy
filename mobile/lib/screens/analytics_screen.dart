import '../widgets/category_distribution.dart';

import 'package:flutter/material.dart';

import '../api/api_client.dart';
import '../analytics/expense_analytics.dart';
import '../widgets/home_dashboard.dart';
import '../widgets/largest_expenses_summary.dart';

class AnalyticsScreen extends StatefulWidget {
  final List<Expense> expenses;
  final List<CategoryInfo> categories;
  final DateTime? now;
  final Future<void> Function()? onRefresh;
  const AnalyticsScreen({
    super.key,
    required this.expenses,
    required this.categories,
    this.now,
    this.onRefresh,
  });
  @override
  State<AnalyticsScreen> createState() => _AnalyticsScreenState();
}

class _AnalyticsScreenState extends State<AnalyticsScreen> {
  late final DateTime _current;
  late DateTime _month;
  static const _months = [
    'январь',
    'февраль',
    'март',
    'апрель',
    'май',
    'июнь',
    'июль',
    'август',
    'сентябрь',
    'октябрь',
    'ноябрь',
    'декабрь',
  ];
  @override
  void initState() {
    super.initState();
    final now = widget.now ?? DateTime.now();
    _current = DateTime(now.year, now.month);
    _month = _current;
  }

  void _move(int offset) {
    final next = DateTime(_month.year, _month.month + offset);
    if (!next.isAfter(_current)) {
      setState(() {
        _month = next;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final analytics = ExpenseAnalytics.forMonth(
      widget.expenses,
      _month.year,
      _month.month,
    );
    final labels = {for (final c in widget.categories) c.id: c.labels['ru']};
    String label(String id) => (labels[id] ?? '').isEmpty ? id : labels[id]!;
    return Scaffold(
      backgroundColor: Colors.transparent,
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          Row(
            children: [
              IconButton(
                key: const ValueKey('previous-month'),
                tooltip: 'Предыдущий месяц',
                onPressed: () => _move(-1),
                icon: const Icon(Icons.chevron_left),
              ),
              Expanded(
                child: Text(
                  'Расходы за ${_months[_month.month - 1]} ${_month.year}',
                ),
              ),
              IconButton(
                key: const ValueKey('next-month'),
                tooltip: 'Следующий месяц',
                onPressed: _month.isBefore(_current) ? () => _move(1) : null,
                icon: const Icon(Icons.chevron_right),
              ),
            ],
          ),
          HomePanel(
            color: const Color(0xFFECF8E9),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Icon(
                  Icons.insert_chart_outlined,
                  color: homeGreen,
                  size: 36,
                ),
                const SizedBox(height: 16),
                const Text('Общая сумма', style: TextStyle(color: homeMuted)),
                Text(
                  analytics.totalLabel,
                  key: const ValueKey('monthly-total'),
                  style: const TextStyle(
                    fontSize: 32,
                    fontWeight: FontWeight.w800,
                    color: homeInk,
                  ),
                ),
                if (analytics.notice != null) Text(analytics.notice!),
                if (analytics.unknownNotice != null)
                  Text(analytics.unknownNotice!),
                const SizedBox(height: 8),
                const Text(
                  'Количество расходов',
                  style: TextStyle(color: homeMuted),
                ),
                Text(
                  '${analytics.count} расходов',
                  key: const ValueKey('monthly-count'),
                ),
              ],
            ),
          ),
          const SizedBox(height: 24),
          if (analytics.count == 0)
            const Text('За этот месяц расходов нет')
          else if (analytics.total != null) ...[
            const Text('Расходы по категориям'),
            const SizedBox(height: 12),
            CategoryDistribution(
              key: ValueKey(_month),
              categories: analytics.categories,
              monthlyTotal: analytics.total!,
              currency: analytics.currency!,
              label: label,
            ),
            const SizedBox(height: 24),
            const Text('Крупнейшие расходы'),
            const SizedBox(height: 12),
            LargestExpensesSummary(
              expenses: analytics.largest,
              monthlyTotal: analytics.total!,
              currency: analytics.currency!,
              categoryLabel: label,
            ),
          ],
        ],
      ),
    );
  }
}
