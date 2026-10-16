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
  final double total;
  final int count;
  final List<CategoryExpenses> categories;
  final List<Expense> largest;
  const ExpenseAnalytics(this.total, this.count, this.categories, this.largest);

  factory ExpenseAnalytics.forMonth(
    List<Expense> expenses,
    int year,
    int month,
  ) {
    // Compare date-only components directly: no UTC/local conversion.
    final prefix =
        '${year.toString().padLeft(4, '0')}-${month.toString().padLeft(2, '0')}-';
    final selected = expenses.where((e) => e.date.startsWith(prefix)).toList();
    final groups = <String, List<Expense>>{};
    var total = 0.0;
    for (final expense in selected) {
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
    selected.sort((a, b) {
      final result = b.total.abs().compareTo(a.total.abs());
      return result == 0 ? a.id.compareTo(b.id) : result;
    });
    return ExpenseAnalytics(
      total,
      selected.length,
      categories,
      selected.take(5).toList(),
    );
  }
}

String formatExpenseEuros(double value) {
  final parts = value.abs().toStringAsFixed(2).split('.');
  final digits = parts[0];
  final grouped = StringBuffer();
  for (var i = 0; i < digits.length; i++) {
    if (i > 0 && (digits.length - i) % 3 == 0) grouped.write(' ');
    grouped.write(digits[i]);
  }
  return '${value < 0 ? '-' : ''}$grouped,${parts[1]} €';
}
