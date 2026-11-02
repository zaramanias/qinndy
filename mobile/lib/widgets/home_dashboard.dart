import '../category_style.dart';

import 'package:flutter/material.dart';

import '../api/api_client.dart';
import '../analytics/expense_analytics.dart';

const homeGreen = Color(0xFF3FAE68);
const homeInk = Color(0xFF1C2A21);
const homeMuted = Color(0xFF738078);
const homeMonths = [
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

class HomePanel extends StatelessWidget {
  final Widget child;
  final Color color;
  const HomePanel({super.key, required this.child, this.color = Colors.white});
  @override
  Widget build(BuildContext context) => Container(
    width: double.infinity,
    padding: const EdgeInsets.all(20),
    decoration: BoxDecoration(
      color: color,
      borderRadius: BorderRadius.circular(22),
      border: Border.all(color: const Color(0xFFEAF0EB)),
      boxShadow: const [
        BoxShadow(
          color: Color(0x100F2918),
          blurRadius: 3,
          offset: Offset(0, 2),
        ),
      ],
    ),
    child: child,
  );
}

class HomeAction extends StatelessWidget {
  final String title, subtitle;
  final IconData icon;
  final VoidCallback? onTap;
  const HomeAction({
    super.key,
    required this.title,
    required this.subtitle,
    required this.icon,
    this.onTap,
  });
  @override
  Widget build(BuildContext context) => Semantics(
    button: true,
    enabled: onTap != null,
    child: InkWell(
      onTap: onTap,
      borderRadius: BorderRadius.circular(22),
      child: HomePanel(
        color: const Color(0xFFECF8E9),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Container(
              padding: const EdgeInsets.all(12),
              decoration: BoxDecoration(
                color: const Color(0xFFD4F0DF),
                borderRadius: BorderRadius.circular(14),
              ),
              child: Icon(
                icon,
                color: onTap == null ? homeMuted : homeGreen,
                size: 24,
              ),
            ),
            const SizedBox(height: 14),
            SizedBox(
              width: double.infinity,
              height: 20,
              child: FittedBox(
                fit: BoxFit.scaleDown,
                alignment: Alignment.centerLeft,
                child: Text(
                  title,
                  maxLines: 1,
                  style: const TextStyle(
                    fontSize: 16,
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ),
            ),

            const SizedBox(height: 4),
            Text(
              subtitle,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: const TextStyle(color: homeMuted, fontSize: 13),
            ),
          ],
        ),
      ),
    ),
  );
}

class HomeExpenseRow extends StatelessWidget {
  final Expense expense;
  final String label;
  final VoidCallback onTap;
  const HomeExpenseRow({
    super.key,
    required this.expense,
    required this.label,
    required this.onTap,
  });
  @override
  Widget build(BuildContext context) {
    return InkWell(
      onTap: onTap,
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 14),
        child: Row(
          children: [
            CategoryBadge(expense.category),
            const SizedBox(width: 12),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    expense.merchant,
                    style: const TextStyle(
                      fontSize: 15,
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                  const SizedBox(height: 3),
                  Text(
                    '$label · ${expense.date}',
                    style: const TextStyle(fontSize: 12, color: homeMuted),
                  ),
                ],
              ),
            ),
            const SizedBox(width: 8),
            Text(
              formatExpenseAmount(expense.total, expense.currency),
              style: const TextStyle(fontWeight: FontWeight.w600, fontSize: 14),
            ),
          ],
        ),
      ),
    );
  }
}

class HomeSummary extends StatelessWidget {
  final List<Expense> expenses;
  final Map<String, String> labels;
  final VoidCallback onAll;
  final Widget? afterHero;
  const HomeSummary({
    super.key,
    required this.expenses,
    required this.labels,
    required this.onAll,
    this.afterHero,
  });
  @override
  Widget build(BuildContext context) {
    final now = DateTime.now();
    final current = ExpenseAnalytics.forMonth(expenses, now.year, now.month);
    final previousDate = DateTime(now.year, now.month - 1);
    final previous = ExpenseAnalytics.forMonth(
      expenses,
      previousDate.year,
      previousDate.month,
    );
    final top = current.categories.firstOrNull;
    return Column(
      children: [
        Container(
          width: double.infinity,
          clipBehavior: Clip.antiAlias,
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(26),
            gradient: const LinearGradient(
              begin: Alignment.topLeft,
              end: Alignment.bottomRight,
              colors: [Color(0xFF67B975), Color(0xFFB5ED67)],
            ),
          ),
          child: CustomPaint(
            painter: _HeroShapes(),
            child: Padding(
              padding: const EdgeInsets.all(24),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    'РАСХОДЫ ЗА ${homeMonths[now.month - 1].toUpperCase()}',
                    style: const TextStyle(
                      color: Color(0xDDFFFFFF),
                      letterSpacing: 1.6,
                      fontSize: 11,
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                  const SizedBox(height: 14),
                  FittedBox(
                    fit: BoxFit.scaleDown,
                    child: Text(
                      current.totalLabel,
                      style: const TextStyle(
                        color: Colors.white,
                        fontSize: 42,
                        fontWeight: FontWeight.w800,
                        letterSpacing: -1,
                      ),
                    ),
                  ),
                  const SizedBox(height: 16),
                  Text(
                    '•  ${current.count} операций в этом месяце',
                    style: const TextStyle(color: Colors.white, fontSize: 14),
                  ),
                  const SizedBox(height: 8),
                  if (current.total != null)
                    Text(
                      '•  Средний расход ${formatExpenseAmount(current.total! / current.includedCount, current.currency)}',
                      style: const TextStyle(color: Colors.white, fontSize: 14),
                    ),
                  if (current.notice != null)
                    Text(
                      current.notice!,
                      style: const TextStyle(color: Colors.white),
                    ),
                  if (current.unknownNotice != null)
                    Text(
                      current.unknownNotice!,
                      style: const TextStyle(color: Colors.white),
                    ),
                  const SizedBox(height: 20),
                  TextButton(
                    style: TextButton.styleFrom(
                      backgroundColor: const Color(0x35FFFFFF),
                      foregroundColor: Colors.white,
                      padding: const EdgeInsets.symmetric(
                        horizontal: 18,
                        vertical: 12,
                      ),
                    ),
                    onPressed: onAll,
                    child: const Text('Все операции →'),
                  ),
                ],
              ),
            ),
          ),
        ),
        if (afterHero != null) afterHero!,
        const SizedBox(height: 16),
        HomePanel(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text(
                'ПРОШЛЫЙ МЕСЯЦ',
                style: TextStyle(
                  color: homeMuted,
                  letterSpacing: 1.3,
                  fontSize: 11,
                  fontWeight: FontWeight.w600,
                ),
              ),
              const SizedBox(height: 10),
              Text(
                previous.totalLabel,
                style: const TextStyle(
                  fontSize: 28,
                  fontWeight: FontWeight.w800,
                ),
              ),
              if (previous.notice != null) Text(previous.notice!),
              if (previous.unknownNotice != null) Text(previous.unknownNotice!),
              const SizedBox(height: 6),
              Text(
                '${homeMonths[previousDate.month - 1]} ${previousDate.year}',
                style: const TextStyle(color: homeMuted),
              ),
            ],
          ),
        ),
        const SizedBox(height: 14),
        HomePanel(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text(
                'ТОП КАТЕГОРИЯ ТРАТ',
                style: TextStyle(
                  color: homeMuted,
                  letterSpacing: 1.3,
                  fontSize: 11,
                  fontWeight: FontWeight.w600,
                ),
              ),
              const SizedBox(height: 12),
              Row(
                children: [
                  CategoryBadge(top?.category ?? 'other', size: 28),
                  const SizedBox(width: 16),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          top == null
                              ? '—'
                              : formatExpenseAmount(
                                  top.total,
                                  current.currency,
                                ),
                          style: const TextStyle(
                            fontSize: 28,
                            fontWeight: FontWeight.w800,
                          ),
                        ),
                        Text(
                          top == null
                              ? (current.notice ??
                                    (current.count == 0
                                        ? 'За этот месяц расходов нет'
                                        : 'Нет данных для категории'))
                              : labels[top.category] ?? top.category,
                          style: const TextStyle(color: homeMuted),
                        ),
                      ],
                    ),
                  ),
                ],
              ),
            ],
          ),
        ),
      ],
    );
  }
}

class _HeroShapes extends CustomPainter {
  @override
  void paint(Canvas canvas, Size size) {
    final paint = Paint()..color = const Color(0x16FFFFFF);
    canvas.drawCircle(
      Offset(size.width * .94, size.height * .18),
      size.width * .31,
      paint,
    );
    canvas.drawCircle(
      Offset(size.width * .76, size.height * .93),
      size.width * .35,
      paint,
    );
    canvas.drawCircle(Offset(-10, size.height * .36), size.width * .28, paint);
  }

  @override
  bool shouldRepaint(covariant CustomPainter oldDelegate) => false;
}
