import '../api/api_client.dart';

class CategoryExpenses {
  final String category;
  final double total;
  final int count;
  final double percentage;
  const CategoryExpenses(
    this.category,
    this.total,
    this.count,
    this.percentage,
  );
}

class ExpenseAnalytics {
  final double? total;
  final String? currency;
  final int unknownCount;
  final int includedCount;
  final bool mixedCurrencies;
  final int count;
  final List<CategoryExpenses> categories;
  final List<Expense> largest;
  const ExpenseAnalytics(
    this.total,
    this.count,
    this.categories,
    this.largest, {
    required this.currency,
    required this.unknownCount,
    required this.includedCount,
    required this.mixedCurrencies,
  });

  String get totalLabel =>
      total == null ? '—' : formatExpenseAmount(total!, currency);
  String? get notice => mixedCurrencies
      ? 'Расходы в разных валютах. Общая сумма и сравнение категорий недоступны.'
      : count > 0 && currency == null
      ? 'Нет расходов с указанной валютой.'
      : null;
  String? get unknownNotice => unknownCount == 0
      ? null
      : 'Без указанной валюты: $unknownCount. Эти расходы не включены в сумму.';

  factory ExpenseAnalytics.forMonth(
    List<Expense> expenses,
    int year,
    int month,
  ) {
    // Compare date-only components directly: no UTC/local conversion.
    final prefix =
        '${year.toString().padLeft(4, '0')}-${month.toString().padLeft(2, '0')}-';
    final selected = expenses.where((e) => e.date.startsWith(prefix)).toList();
    final currencies = selected
        .map((e) => e.currency)
        .whereType<String>()
        .toSet();
    final currency = currencies.length == 1 ? currencies.single : null;
    final included = currency == null
        ? <Expense>[]
        : selected.where((e) => e.currency == currency).toList();
    final unknownCount = selected.where((e) => e.currency == null).length;
    final groups = <String, List<Expense>>{};
    var total = 0.0;
    for (final expense in included) {
      total += expense.total;
      groups.putIfAbsent(expense.category, () => []).add(expense);
    }
    final categories =
        groups.entries.map((entry) {
          final sum = entry.value.fold(0.0, (sum, e) => sum + e.total);
          return CategoryExpenses(
            entry.key,
            sum,
            entry.value.length,
            total > 0 ? sum / total * 100 : 0,
          );
        }).toList()..sort((a, b) {
          final result = b.total.compareTo(a.total);
          return result == 0 ? a.category.compareTo(b.category) : result;
        });
    included.sort((a, b) {
      final result = b.total.abs().compareTo(a.total.abs());
      return result == 0 ? a.id.compareTo(b.id) : result;
    });
    return ExpenseAnalytics(
      currency == null ? null : total,
      selected.length,
      categories,
      included.take(5).toList(),
      currency: currency,
      unknownCount: unknownCount,
      includedCount: included.length,
      mixedCurrencies: currencies.length > 1,
    );
  }
}

String formatExpenseAmount(double value, String? currency) {
  final parts = value.abs().toStringAsFixed(2).split('.');
  final digits = parts[0];
  final grouped = StringBuffer();
  for (var i = 0; i < digits.length; i++) {
    if (i > 0 && (digits.length - i) % 3 == 0) grouped.write(' ');
    grouped.write(digits[i]);
  }
  return '${value < 0 ? '-' : ''}$grouped,${parts[1]} ${currency ?? '—'}';
}
