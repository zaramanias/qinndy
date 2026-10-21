import '../category_style.dart';

import 'package:flutter/material.dart';

import '../widgets/form_style.dart';

import '../widgets/soft_page.dart';

import '../api/api_client.dart';
import '../config/api_config.dart';

enum AddExpenseResult { created, unauthorized }

class AddExpenseScreen extends StatefulWidget {
  final ApiClient client;
  final String token;
  final List<CategoryInfo> categories;
  final Future<String> Function()? onCurrencyRequired;
  const AddExpenseScreen({
    super.key,
    this.onCurrencyRequired,
    required this.client,
    required this.token,
    required this.categories,
  });
  @override
  State<AddExpenseScreen> createState() => _AddExpenseScreenState();
}

class _AddExpenseScreenState extends State<AddExpenseScreen> {
  final _merchant = TextEditingController();
  final _total = TextEditingController();
  DateTime _date = DateUtils.dateOnly(DateTime.now());
  String? _category;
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

  Future<void> _submit() async {
    if (_busy) return;
    final merchant = _merchant.text.trim();
    final total = double.tryParse(_total.text.trim().replaceAll(',', '.'));
    final category = _category;
    final date = _dateText;
    if (merchant.isEmpty ||
        total == null ||
        !total.isFinite ||
        total < 0.01 ||
        category == null ||
        !widget.categories.any((c) => c.id == category)) {
      setState(() {
        _error = 'Укажите магазин, категорию и сумму не меньше 0.01.';
      });
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      try {
        await widget.client.createExpense(
          widget.token,
          merchant,
          category,
          total,
          date,
        );
      } on DuplicateExpenseException {
        if (!mounted) return;
        final confirmed = await showDialog<bool>(
          context: context,
          builder: (context) => AlertDialog(
            content: const Text(
              'Похожий расход уже существует. Всё равно добавить?',
            ),
            actions: [
              TextButton(
                onPressed: () => Navigator.pop(context, false),
                child: const Text('Отмена'),
              ),
              TextButton(
                onPressed: () => Navigator.pop(context, true),
                child: const Text('Добавить'),
              ),
            ],
          ),
        );
        if (confirmed != true || !mounted) return;
        await widget.client.createExpense(
          widget.token,
          merchant,
          category,
          total,
          date,
          confirmDuplicate: true,
        );
      }
      if (mounted) Navigator.pop(context, AddExpenseResult.created);
    } on CurrencySelectionRequiredException catch (error) {
      if (!mounted) return;
      try {
        final notice = await widget.onCurrencyRequired?.call() ?? error.message;
        if (mounted) setState(() => _error = notice);
      } on AuthException {
        if (mounted) Navigator.pop(context, AddExpenseResult.unauthorized);
      }
    } on AuthException {
      if (mounted) Navigator.pop(context, AddExpenseResult.unauthorized);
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
        backgroundColor: const Color(0xFFF7FAF7),
        surfaceTintColor: Colors.transparent,
        title: const Text('Добавить расход'),
      ),
      backgroundColor: const Color(0xFFF7FAF7),
      body: SoftPageBody(
        icon: Icons.edit_note_outlined,
        description: 'Запишите расход — магазин, сумму и дату',
        child: Column(
          children: [
            TextField(
              key: const ValueKey('merchant'),
              controller: _merchant,
              enabled: !_busy,
              decoration: const InputDecoration(labelText: 'Магазин / место'),
            ),
            const SizedBox(height: 16),
            DropdownButtonFormField<String>(
              isExpanded: true,
              initialValue: _category,
              decoration: const InputDecoration(labelText: 'Категория'),
              items: widget.categories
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
            const SizedBox(height: 16),
            TextField(
              key: const ValueKey('total'),
              controller: _total,
              enabled: !_busy,
              keyboardType: const TextInputType.numberWithOptions(
                decimal: true,
              ),
              decoration: const InputDecoration(labelText: 'Сумма'),
            ),
            const SizedBox(height: 16),
            FormDateControl(
              text: 'Дата: $_dateText',
              onPressed: _busy ? null : _pickDate,
            ),
            const SizedBox(height: 16),
            ElevatedButton(
              onPressed: _busy ? null : _submit,
              child: const Text('Добавить'),
            ),
            if (_busy) const Text('Сохраняем...'),
            if (_error != null) Text(_error!),
          ],
        ),
      ),
    ),
  );
}
