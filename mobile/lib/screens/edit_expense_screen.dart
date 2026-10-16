import '../category_style.dart';

import 'package:flutter/material.dart';

import '../widgets/soft_page.dart';

import '../widgets/form_style.dart';

import '../api/api_client.dart';
import '../config/api_config.dart';

enum EditExpenseResult {
  saved,
  unauthorized,
  deleted,
  partialCleanup,
  notFound,
}

class EditExpenseScreen extends StatefulWidget {
  final ApiClient client;
  final String token;
  final List<CategoryInfo> categories;
  final Expense expense;
  const EditExpenseScreen({
    super.key,
    required this.client,
    required this.token,
    required this.categories,
    required this.expense,
  });
  @override
  State<EditExpenseScreen> createState() => _EditExpenseScreenState();
}

class _EditExpenseScreenState extends State<EditExpenseScreen> {
  final _merchant = TextEditingController();
  final _total = TextEditingController();
  DateTime _date = DateUtils.dateOnly(DateTime.now());
  String? _category;
  bool _unavailable = false;
  List<CategoryInfo> get _categories => [
    ...widget.categories,
    if (!widget.categories.any((c) => c.id == widget.expense.category))
      CategoryInfo(widget.expense.category, const {}),
  ];
  @override
  void initState() {
    super.initState();
    _merchant.text = widget.expense.merchant;
    _total.text = widget.expense.total.toString();
    _category = widget.expense.category;
    _date = DateTime.parse(widget.expense.date);
  }

  ExpenseReceiptImage? _receiptImage;
  bool _imageLoading = false;
  bool _imageVisible = false;
  bool _imageMissing = false;
  String? _imageError;

  Future<void> _showReceipt() async {
    if (_busy || _imageLoading) return;
    if (_receiptImage != null) {
      setState(() {
        _imageVisible = true;
      });
      return;
    }
    setState(() {
      _imageLoading = true;
      _imageError = null;
      _imageMissing = false;
    });
    try {
      final image = await widget.client.getExpenseReceipt(
        widget.token,
        widget.expense.id,
      );
      if (mounted) {
        setState(() {
          _receiptImage = image;
          _imageVisible = true;
        });
      }
    } on AuthException {
      if (mounted) Navigator.pop(context, EditExpenseResult.unauthorized);
    } on ReceiptImageNotFoundException {
      if (mounted) {
        setState(() {
          _imageMissing = true;
        });
      }
    } on ApiException {
      if (mounted) {
        setState(() {
          _imageError = 'Не удалось загрузить изображение чека.';
        });
      }
    } on ApiConfigurationException {
      if (mounted) {
        setState(() {
          _imageError = 'Не удалось загрузить изображение чека.';
        });
      }
    } finally {
      if (mounted) {
        setState(() {
          _imageLoading = false;
        });
      }
    }
  }

  String? _error;
  bool _busy = false;
  String get _dateText =>
      '${_date.year.toString().padLeft(4, '0')}-${_date.month.toString().padLeft(2, '0')}-${_date.day.toString().padLeft(2, '0')}';
  @override
  void dispose() {
    _merchant.dispose();
    _total.dispose();
    super.dispose();
  }

  Future<void> _pickDate() async {
    final date = await showDatePicker(
      builder: docAgentDatePicker,
      context: context,
      initialDate: _date,
      firstDate: DateTime(1),
      lastDate: DateTime(9999, 12, 31),
    );
    if (mounted && date != null) {
      setState(() {
        _date = date;
      });
    }
  }

  Future<void> _delete() async {
    if (_busy || _unavailable) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final confirmed = await showDialog<bool>(
        context: context,
        builder: (context) => AlertDialog(
          title: const Text('Удалить этот расход?'),
          content: const Text('Это действие нельзя отменить.'),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(context, false),
              child: const Text('Отмена'),
            ),
            TextButton(
              onPressed: () => Navigator.pop(context, true),
              style: TextButton.styleFrom(
                foregroundColor: Theme.of(context).colorScheme.error,
              ),
              child: const Text('Удалить'),
            ),
          ],
        ),
      );
      if (confirmed != true || !mounted) return;
      final result = await widget.client.deleteExpense(
        widget.token,
        widget.expense.id,
      );
      if (mounted) {
        Navigator.pop(
          context,
          result.status == 'partial'
              ? EditExpenseResult.partialCleanup
              : EditExpenseResult.deleted,
        );
      }
    } on AuthException {
      if (mounted) Navigator.pop(context, EditExpenseResult.unauthorized);
    } on ExpenseNotFoundException {
      if (mounted) Navigator.pop(context, EditExpenseResult.notFound);
    } on ApiException catch (e) {
      if (mounted) {
        setState(() {
          _error = '${e.message} Вернитесь к списку и обновите данные.';
        });
      }
    } on ApiConfigurationException catch (e) {
      if (mounted) {
        setState(() {
          _error = e.message;
        });
      }
    } finally {
      if (mounted) {
        setState(() {
          _busy = false;
        });
      }
    }
  }

  Future<void> _submit() async {
    if (_busy || _unavailable) return;
    final merchant = _merchant.text.trim();
    final total = double.tryParse(_total.text.trim().replaceAll(',', '.'));
    final category = _category;
    final date = _dateText;
    if (merchant.isEmpty ||
        total == null ||
        !total.isFinite ||
        total == 0 ||
        category == null ||
        !_categories.any((c) => c.id == category)) {
      setState(() {
        _error = 'Укажите магазин, категорию и конечную ненулевую сумму.';
      });
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await widget.client.updateExpense(
        widget.token,
        widget.expense.id,
        merchant: merchant,
        category: category,
        total: total,
        date: date,
      );
      if (mounted) Navigator.pop(context, EditExpenseResult.saved);
    } on AuthException {
      if (mounted) Navigator.pop(context, EditExpenseResult.unauthorized);
    } on ExpenseNotFoundException catch (e) {
      if (mounted) {
        setState(() {
          _unavailable = true;
          _error = e.message;
        });
      }
    } on ExpenseConflictException catch (e) {
      if (mounted) {
        setState(() {
          _unavailable = true;
          _error = e.message;
        });
      }
    } on ApiException catch (e) {
      if (mounted) {
        setState(() {
          _error = e.message;
        });
      }
    } on ApiConfigurationException catch (e) {
      if (mounted) {
        setState(() {
          _error = e.message;
        });
      }
    } finally {
      if (mounted) {
        setState(() {
          _busy = false;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) => PopScope(
    canPop: !_busy,
    child: Scaffold(
      appBar: AppBar(
        backgroundColor: formBackground,
        surfaceTintColor: Colors.transparent,
        title: const Text('Изменить расход'),
      ),
      backgroundColor: formBackground,
      body: SoftPageBody(
        icon: Icons.edit_note_outlined,
        description: 'Данные расхода',
        spaceFields: true,
        child: Column(
          children: [
            TextField(
              key: const ValueKey('merchant'),
              controller: _merchant,
              enabled: !_busy,
              decoration: const InputDecoration(labelText: 'Магазин / место'),
            ),
            DropdownButtonFormField<String>(
              isExpanded: true,
              initialValue: _category,
              decoration: const InputDecoration(labelText: 'Категория'),
              items: _categories
                  .map(
                    (c) => DropdownMenuItem(
                      value: c.id,
                      child: CategoryOption(
                        c.id,
                        (c.labels['ru'] ?? '').isEmpty ? c.id : c.labels['ru']!,
                      ),
                    ),
                  )
                  .toList(),
              onChanged: _busy
                  ? null
                  : (value) => setState(() {
                      _category = value;
                    }),
            ),
            TextField(
              key: const ValueKey('total'),
              controller: _total,
              enabled: !_busy,
              keyboardType: const TextInputType.numberWithOptions(
                decimal: true,
                signed: true,
              ),
              decoration: const InputDecoration(labelText: 'Сумма'),
            ),
            OutlinedButton(
              style: OutlinedButton.styleFrom(
                backgroundColor: formBackground,
                padding: const EdgeInsets.symmetric(
                  horizontal: 14,
                  vertical: 16,
                ),
                side: const BorderSide(color: Color(0xFFE2EEE4)),
                shape: RoundedRectangleBorder(
                  borderRadius: BorderRadius.circular(14),
                ),
              ),
              onPressed: _busy ? null : _pickDate,
              child: Row(
                mainAxisAlignment: MainAxisAlignment.center,
                children: [
                  const Icon(Icons.calendar_month_outlined),
                  const SizedBox(width: 8),
                  Flexible(child: Text('Дата: $_dateText')),
                ],
              ),
            ),
            ElevatedButton(
              onPressed: _busy || _unavailable ? null : _submit,
              child: const Text('Сохранить'),
            ),
            TextButton(
              onPressed: _busy || _unavailable ? null : _delete,
              style: TextButton.styleFrom(
                foregroundColor: Theme.of(context).colorScheme.error,
              ),
              child: const Text('Удалить расход'),
            ),
            const Divider(color: Color(0xFFE2EEE4)),
            const Text(
              'Чек',
              style: TextStyle(fontSize: 18, fontWeight: FontWeight.w600),
            ),
            if (_imageVisible && _receiptImage != null) ...[
              Image.memory(
                _receiptImage!.bytes,
                fit: BoxFit.contain,
                width: double.infinity,
                errorBuilder: (_, error, stackTrace) =>
                    const Text('Не удалось загрузить изображение чека.'),
              ),
              TextButton(
                onPressed: _busy
                    ? null
                    : () => setState(() {
                        _imageVisible = false;
                      }),
                child: const Text('Скрыть чек'),
              ),
            ] else if (!_imageMissing)
              TextButton(
                onPressed: _busy || _imageLoading ? null : _showReceipt,
                child: Text(_imageError == null ? 'Показать чек' : 'Повторить'),
              ),
            if (_imageLoading) const Text('Загружаем изображение чека...'),
            if (_imageMissing) const Text('Изображение чека недоступно.'),
            if (_imageError != null) Text(_imageError!),
            if (_busy) const Text('Выполняем запрос...'),
            if (_error != null) Text(_error!),
            if (_unavailable || (_error != null && !_busy))
              TextButton(
                onPressed: () => Navigator.pop(context),
                child: const Text('К списку'),
              ),
          ],
        ),
      ),
    ),
  );
}
