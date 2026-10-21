import 'package:flutter/foundation.dart';

import 'receipt_training_export_screen.dart';
import '../account/currencies.dart';
import '../assistant/assistant_reply.dart';
import '../assistant/conversation_history.dart';
import 'assistant_screen.dart';
import '../widgets/qinndy_header.dart';

import 'package:flutter/material.dart';

import '../api/api_client.dart';
import '../config/api_config.dart';
import 'add_expense_screen.dart';
import 'analytics_screen.dart';
import '../widgets/home_dashboard.dart';

import 'edit_expense_screen.dart';
import 'receipt_review_screen.dart';
import '../receipts/receipt_image_service.dart';
import '../receipts/receipt_models.dart';

class ExpensesScreen extends StatefulWidget {
  final Future<AssistantReply> Function(String)? askAssistant;
  final Future<AssistantReply> Function(String, List<ConversationTurn>)?
  askAssistantWithHistory;
  final CurrentUser? user;
  final VoidCallback? onLogout;
  final Future<void> Function()? onDeleteAccount;
  final Future<void> Function()? onChangeCurrency;
  final bool authBusy;
  final String? authError;
  final ReceiptImageService? imageService;
  final ApiClient client;
  final String token;
  final Future<void> Function() onUnauthorized;
  final Future<String> Function()? onCurrencyRequired;
  const ExpensesScreen({
    super.key,
    this.onCurrencyRequired,
    this.user,
    this.askAssistant,
    this.askAssistantWithHistory,
    this.onLogout,
    this.onDeleteAccount,
    this.onChangeCurrency,
    this.authBusy = false,
    this.authError,
    this.imageService,
    required this.client,
    required this.token,
    required this.onUnauthorized,
  });
  @override
  State<ExpensesScreen> createState() => _ExpensesScreenState();
}

class _ExpensesScreenState extends State<ExpensesScreen> {
  List<PreparedReceipt> _pending = [];
  bool _pendingLoading = false;
  String? _pendingError;
  bool _authInvalid = false;

  Future<void> _unauthorized() async {
    if (!mounted || _authInvalid) return;
    _authInvalid = true;
    await widget.onUnauthorized();
  }

  Future<void> _loadPending() async {
    if (_pendingLoading || _authInvalid) return;
    setState(() {
      _pendingLoading = true;
      _pendingError = null;
    });
    try {
      final pending = await widget.client.getPendingReceipts(widget.token);
      if (mounted) {
        setState(() {
          _pending = pending;
        });
      }
    } on AuthException {
      await _unauthorized();
    } on ApiException {
      if (mounted) {
        setState(() {
          _pendingError = 'Не удалось загрузить незавершённые чеки';
        });
      }
    } on ApiConfigurationException {
      if (mounted) {
        setState(() {
          _pendingError = 'Не удалось загрузить незавершённые чеки';
        });
      }
    } finally {
      if (mounted) {
        setState(() {
          _pendingLoading = false;
        });
      }
    }
  }

  List<Expense> _expenses = [];
  List<CategoryInfo> _canonicalCategories = [];
  Map<String, String> _labels = {};
  bool _loading = true;
  String? _error;

  @override
  void initState() {
    super.initState();
    _load();
    WidgetsBinding.instance.addPostFrameCallback((_) => _recoverReceipt());
  }

  Future<void> _recoverReceipt() async {
    final service = widget.imageService ?? ReceiptImageService();
    JpegReceiptImage? image;
    String? error;
    try {
      image = await service.recoverLostImage();
    } on ReceiptImageException catch (e) {
      error = e.message;
    }
    if (!mounted || _authInvalid || (image == null && error == null)) return;
    await _receipt(null, image, error);
  }

  Future<void> _categories() async {
    try {
      final categories = await widget.client.getCategories();
      if (!mounted) return;
      setState(() {
        _canonicalCategories = categories;
        _labels = {
          for (final c in categories)
            if ((c.labels['ru'] ?? '').isNotEmpty) c.id: c.labels['ru']!,
        };
      });
    } on ApiException {
      /* Optional metadata: IDs remain usable. */
    } on ApiConfigurationException {
      /* Expense request displays configuration errors. */
    }
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    _categories();
    _loadPending();
    try {
      final expenses = await widget.client.getExpenses(widget.token);
      if (mounted) {
        setState(() {
          _expenses = expenses;
        });
      }
    } on AuthException {
      if (mounted) await _unauthorized();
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
          _loading = false;
        });
      }
    }
  }

  Future<void> _receipt([
    PreparedReceipt? pending,
    JpegReceiptImage? recovered,
    String? recoveryError,
  ]) async {
    final result = await Navigator.of(context).push<ReceiptReviewResult>(
      MaterialPageRoute(
        builder: (_) => ReceiptReviewScreen(
          initialPending: pending,
          recoveredImage: recovered,
          recoveryError: recoveryError,
          client: widget.client,
          token: widget.token,
          categories: _canonicalCategories,
          onCurrencyRequired: widget.onCurrencyRequired,
          imageService: widget.imageService ?? ReceiptImageService(),
        ),
      ),
    );
    if (!mounted) return;
    if (result == ReceiptReviewResult.unauthorized) {
      await _unauthorized();
    } else if (result == ReceiptReviewResult.confirmed ||
        result == ReceiptReviewResult.duplicatePurchase) {
      await _load();
      if (mounted && result == ReceiptReviewResult.duplicatePurchase) {
        ScaffoldMessenger.of(context).showSnackBar(
          const SnackBar(
            content: Text('Чек добавлен. Похожий расход уже существовал.'),
          ),
        );
      }
    } else {
      await _loadPending();
    }
  }

  Future<void> _add() async {
    final result = await Navigator.of(context).push<AddExpenseResult>(
      MaterialPageRoute(
        builder: (_) => AddExpenseScreen(
          client: widget.client,
          token: widget.token,
          categories: _canonicalCategories,
          onCurrencyRequired: widget.onCurrencyRequired,
        ),
      ),
    );
    if (!mounted) return;
    if (result == AddExpenseResult.unauthorized) {
      await _unauthorized();
    } else if (result == AddExpenseResult.created) {
      await _load();
    }
  }

  Future<void> _edit(Expense expense) async {
    final result = await Navigator.of(context).push<EditExpenseResult>(
      MaterialPageRoute(
        builder: (_) => EditExpenseScreen(
          client: widget.client,
          token: widget.token,
          categories: _canonicalCategories,
          expense: expense,
        ),
      ),
    );
    if (!mounted) return;
    if (result == EditExpenseResult.unauthorized) {
      await _unauthorized();
    } else {
      await _load();
      if (!mounted) return;
      final message = result == EditExpenseResult.partialCleanup
          ? 'Расход удалён, но файл чека не удалось очистить.'
          : result == EditExpenseResult.notFound
          ? 'Расход уже недоступен.'
          : null;
      if (message != null) {
        ScaffoldMessenger.of(context)
            .showSnackBar(SnackBar(content: Text(message)));
      }
    }
  }

  void _analytics() => setState(() {
    _section = 2;
  });
  int _section = 0;
  bool _allExpenses = false;
  final _scroll = ScrollController();
  @override
  void dispose() {
    _scroll.dispose();
    super.dispose();
  }

  void _showAll(bool all) {
    setState(() {
      _allExpenses = all;
      _section = all ? 1 : 0;
    });
    if (_scroll.hasClients) _scroll.jumpTo(0);
  }

  Future<void> _profile() => showModalBottomSheet<void>(
    context: context,
    isScrollControlled: true,
    useSafeArea: true,
    backgroundColor: const Color(0xFFF7FAF7),
    builder: (context) => SafeArea(
      child: SingleChildScrollView(
        padding: const EdgeInsets.all(24),
        child: HomePanel(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Icon(Icons.person_outline, color: homeGreen, size: 48),
              const SizedBox(height: 16),
              Text(
                widget.user?.name ?? 'Профиль',
                style: const TextStyle(
                  fontSize: 24,
                  fontWeight: FontWeight.w700,
                ),
              ),
              Text(
                widget.user?.email ?? '',
                style: const TextStyle(color: homeMuted),
              ),
              const SizedBox(height: 16),
              const Text('Основная валюта'),
              Text(currencyLabel(widget.user?.primaryCurrency)),
              if (widget.user?.currencyChangeAllowed == true &&
                  widget.onChangeCurrency != null)
                TextButton(
                  onPressed: widget.authBusy
                      ? null
                      : () {
                          Navigator.of(context).pop();
                          widget.onChangeCurrency!();
                        },
                  child: const Text('Изменить валюту'),
                ),
              if (widget.authError != null) Text(widget.authError!),
              if (widget.onDeleteAccount != null)
                TextButton(
                  onPressed: widget.authBusy
                      ? null
                      : () async {
                          Navigator.of(context).pop();
                          final confirmed = await showDialog<bool>(
                            context: this.context,
                            builder: (dialogContext) => AlertDialog(
                              title: const Text('Удалить аккаунт?'),
                              content: const Text(
                                'Аккаунт, все расходы и чеки будут удалены. Это действие нельзя отменить.',
                              ),
                              actions: [
                                TextButton(
                                  onPressed: () =>
                                      Navigator.pop(dialogContext, false),
                                  child: const Text('Отмена'),
                                ),
                                TextButton(
                                  onPressed: () =>
                                      Navigator.pop(dialogContext, true),
                                  style: TextButton.styleFrom(
                                    foregroundColor: Theme.of(dialogContext)
                                        .colorScheme
                                        .error,
                                  ),
                                  child: const Text('Удалить навсегда'),
                                ),
                              ],
                            ),
                          );
                          if (confirmed == true && mounted) {
                            await widget.onDeleteAccount!();
                          }
                        },
                  style: TextButton.styleFrom(
                    foregroundColor: Theme.of(context).colorScheme.error,
                  ),
                  child: const Text('Удалить аккаунт'),
                ),
              TextButton(
                onPressed: widget.authBusy
                    ? null
                    : () {
                        Navigator.of(context).pop();
                        widget.onLogout?.call();
                      },
                child: const Text('Выйти'),
              ),
            ],
          ),
        ),
      ),
    ),
  );

  Widget _nav(
    String title,
    IconData icon,
    VoidCallback action, {
    bool active = false,
  }) => Expanded(
    child: InkWell(
      onTap: action,
      child: Padding(
        padding: const EdgeInsets.symmetric(vertical: 10),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(
              icon,
              color: active ? homeGreen : const Color(0xFFAFBFB3),
              size: 23,
            ),
            const SizedBox(height: 4),
            Text(
              title,
              style: TextStyle(
                fontSize: 10,
                color: active ? homeGreen : homeMuted,
              ),
            ),
          ],
        ),
      ),
    ),
  );
  @override
  Widget build(BuildContext context) {
    final name = widget.user?.name?.trim();
    final greeting = DateTime.now().hour < 12
        ? 'Доброе утро'
        : DateTime.now().hour < 18
        ? 'Добрый день'
        : 'Добрый вечер';
    final visible = _allExpenses ? _expenses : _expenses.take(5).toList();
    return Theme(
      data: Theme.of(context).copyWith(
        scaffoldBackgroundColor: const Color(0xFFF7FAF7),
        colorScheme: Theme.of(context).colorScheme.copyWith(primary: homeGreen),
        textTheme: Theme.of(context).textTheme
            .apply(bodyColor: homeInk, displayColor: homeInk),
      ),
      child: Scaffold(
        backgroundColor: const Color(0xFFF7FAF7),
        bottomNavigationBar: DecoratedBox(
          decoration: const BoxDecoration(
            color: Colors.white,
            border: Border(top: BorderSide(color: Color(0xFFE2EEE4))),
          ),
          child: SafeArea(
            top: false,
            child: Row(
              children: [
                _nav(
                  'Главная',
                  Icons.home_outlined,
                  () => _showAll(false),
                  active: _section == 0,
                ),
                _nav(
                  'Расходы',
                  Icons.account_balance_wallet_outlined,
                  () => _showAll(true),
                  active: _section == 1,
                ),
                _nav(
                  'Статистика',
                  Icons.insert_chart_outlined,
                  _analytics,
                  active: _section == 2,
                ),
                _nav(
                  'Ассистент',
                  Icons.smart_toy_outlined,
                  () => setState(() {
                    _section = 3;
                  }),
                  active: _section == 3,
                ),
              ],
            ),
          ),
        ),
        body: DecoratedBox(
          decoration: const BoxDecoration(gradient: qinndyPageGradient),
          child: SafeArea(
            bottom: false,
            child: Column(
              children: [
                QinndyHeader(
                  name: name,
                  onProfile: _profile,
                  onNotifications: () => ScaffoldMessenger.of(context)
                      .showSnackBar(
                        const SnackBar(
                          content: Text('Уведомления пока недоступны'),
                        ),
                      ),
                ),
                if (kDebugMode &&
                    !kIsWeb &&
                    defaultTargetPlatform == TargetPlatform.iOS)
                  TextButton.icon(
                    icon: const Icon(Icons.science_outlined),
                    label: const Text('Receipt Training Export'),
                    onPressed: () => Navigator.of(context).push(
                      MaterialPageRoute<void>(
                        builder: (_) => const ReceiptTrainingExportScreen(),
                      ),
                    ),
                  ),
                Expanded(
                  child: _section == 2
                      ? AnalyticsScreen(
                          expenses: _expenses,
                          categories: _canonicalCategories,
                          onRefresh: _load,
                        )
                      : _section == 3
                      ? AssistantScreen(
                          send: widget.askAssistant,
                          sendWithHistory: widget.askAssistantWithHistory,
                          onCurrencyRequired: widget.onCurrencyRequired,
                          onUnauthorized: _unauthorized,
                        )
                      : RefreshIndicator(
                          onRefresh: _load,
                          child: ListView(
                            key: const ValueKey('home-scroll'),
                            controller: _scroll,
                            padding: const EdgeInsets.fromLTRB(18, 20, 18, 28),
                            children: [
                              if (widget.authError != null)
                                Text(widget.authError!),
                              if (!_allExpenses) ...[
                                Text(
                                  '$greeting${(name?.isNotEmpty ?? false) ? ', $name' : ''} 👋',
                                  style: const TextStyle(
                                    fontSize: 26,
                                    fontWeight: FontWeight.w700,
                                    letterSpacing: -.6,
                                  ),
                                ),
                                const SizedBox(height: 8),
                                const Text(
                                  'Вот что происходит с расходами в этом месяце',
                                  style: TextStyle(
                                    color: homeMuted,
                                    fontSize: 14,
                                  ),
                                ),
                                const SizedBox(height: 24),
                                if (!_loading && _error == null)
                                  HomeSummary(
                                    expenses: _expenses,
                                    labels: _labels,
                                    onAll: () => _showAll(true),
                                  ),
                                const SizedBox(height: 26),
                                const Text(
                                  'Быстрые действия',
                                  style: TextStyle(
                                    fontSize: 18,
                                    fontWeight: FontWeight.w700,
                                  ),
                                ),
                                const SizedBox(height: 14),
                                Row(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    Expanded(
                                      child: HomeAction(
                                        title: 'Добавить чек',
                                        subtitle: 'Фото или файл',
                                        icon: Icons.receipt_long_outlined,
                                        onTap: _receipt,
                                      ),
                                    ),
                                    const SizedBox(width: 12),
                                    Expanded(
                                      child: HomeAction(
                                        title: 'Добавить расход',
                                        subtitle: 'Вручную',
                                        icon: Icons.add,
                                        onTap: _canonicalCategories.isEmpty
                                            ? null
                                            : _add,
                                      ),
                                    ),
                                  ],
                                ),
                                const SizedBox(height: 12),

                                if (_canonicalCategories.isEmpty && !_loading)
                                  const Text(
                                    'Для добавления расхода загрузите категории кнопкой обновления.',
                                    style: TextStyle(color: homeMuted),
                                  ),
                                const SizedBox(height: 24),
                              ],
                              if (_pending.isNotEmpty) ...[
                                const Text(
                                  'Незавершённые чеки',
                                  style: TextStyle(
                                    fontSize: 18,
                                    fontWeight: FontWeight.w700,
                                  ),
                                ),
                                for (final pending in _pending)
                                  ListTile(
                                    title: Text(
                                      pending.analysis.receipt.merchant,
                                    ),
                                    subtitle: Text(
                                      [
                                        pending.analysis.receipt.total
                                            .toStringAsFixed(2),
                                        ?pending.analysis.receipt.date,
                                      ].join(' · '),
                                    ),
                                    trailing: TextButton(
                                      onPressed: () => _receipt(pending),
                                      child: const Text('Продолжить'),
                                    ),
                                  ),
                              ],
                              if (_pendingError != null) ...[
                                Text(_pendingError!),
                                TextButton(
                                  key: const ValueKey('pending-retry'),
                                  onPressed: _pendingLoading
                                      ? null
                                      : _loadPending,
                                  child: const Text('Повторить'),
                                ),
                              ],
                              Row(
                                children: [
                                  Expanded(
                                    child: Text(
                                      _allExpenses
                                          ? 'Все расходы'
                                          : 'Последние расходы',
                                      style: const TextStyle(
                                        fontSize: 18,
                                        fontWeight: FontWeight.w700,
                                      ),
                                    ),
                                  ),
                                  if (!_allExpenses)
                                    TextButton(
                                      onPressed: () => _showAll(true),
                                      child: const Text('Все расходы →'),
                                    ),
                                ],
                              ),
                              if (_loading)
                                const Padding(
                                  padding: EdgeInsets.all(20),
                                  child: Text('Загружаем расходы...'),
                                )
                              else if (_error != null) ...[
                                Text(_error!),
                                TextButton(
                                  onPressed: _load,
                                  child: const Text('Повторить'),
                                ),
                              ] else
                                HomePanel(
                                  child: Column(
                                    children: [
                                      if (visible.isEmpty)
                                        const Text('Расходов пока нет'),
                                      for (final expense in visible) ...[
                                        HomeExpenseRow(
                                          expense: expense,
                                          label:
                                              _labels[expense.category] ??
                                              expense.category,
                                          onTap: () => _edit(expense),
                                        ),
                                        if (expense != visible.last)
                                          const Divider(
                                            height: 1,
                                            color: Color(0xFFEDF3EE),
                                          ),
                                      ],
                                      if (!_allExpenses && _expenses.length > 5)
                                        TextButton(
                                          onPressed: () => _showAll(true),
                                          child: const Text(
                                            'Показать больше ⌄',
                                          ),
                                        ),
                                    ],
                                  ),
                                ),
                              if (_allExpenses)
                                TextButton(
                                  onPressed: _loading ? null : _load,
                                  child: const Text('Обновить'),
                                ),
                            ],
                          ),
                        ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
