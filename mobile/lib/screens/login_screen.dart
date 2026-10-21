import 'package:flutter/foundation.dart';

import 'receipt_training_export_screen.dart';

import 'package:flutter/material.dart';

import '../widgets/soft_page.dart';
import '../widgets/form_style.dart';

import '../api/api_client.dart';
import '../auth/token_store.dart';
import '../config/api_config.dart';

import '../receipts/receipt_image_service.dart';
import 'expenses_screen.dart';
import 'currency_selection_screen.dart';
import 'registration_screen.dart';
import 'password_reset_screen.dart';

class LoginScreen extends StatefulWidget {
  final ReceiptImageService? imageService;
  final ApiClient client;
  final TokenStore tokenStore;
  const LoginScreen({
    super.key,
    this.imageService,
    required this.client,
    required this.tokenStore,
  });
  @override
  State<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends State<LoginScreen> {
  final _email = TextEditingController();
  final _password = TextEditingController();
  CurrentUser? _user;
  String? _token;
  String? _error;
  bool _busy = true;
  bool _restoreFailed = false;

  @override
  void initState() {
    super.initState();
    _restore();
  }

  @override
  void dispose() {
    _email.dispose();
    _password.dispose();
    super.dispose();
  }

  Future<void> _run(Future<void> Function() action) async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await action();
    } on ApiException catch (error) {
      _error = error.message;
    } on ApiConfigurationException catch (error) {
      _error = error.message;
    } catch (_) {
      _error = 'Не удалось получить доступ к защищённому хранилищу. Попробуйте снова.';
    }
    if (mounted) {
      setState(() {
        _busy = false;
      });
    }
  }

  Future<void> _loadUser() async {
    try {
      _user = await widget.client.getMe(_token!);
      _restoreFailed = false;
    } on AuthException {
      await _clear();
    }
  }

  Future<void> _clear() async {
    await widget.tokenStore.deleteToken();
    _token = null;
    _user = null;
    _restoreFailed = false;
  }

  Future<void> _restore() => _run(() async {
    _restoreFailed = true;
    _token = await widget.tokenStore.readToken();
    if (_token == null) {
      _restoreFailed = false;
      return;
    }
    await _loadUser();
  });

  Future<void> _login() async {
    if (_email.text.trim().isEmpty || _password.text.isEmpty) {
      setState(() {
        _error = 'Введите email и пароль.';
      });
      return;
    }
    await _run(() async {
      final token = await widget.client.login(
        _email.text.trim(),
        _password.text,
      );
      await widget.tokenStore.saveToken(token);
      _token = token;
      _password.clear();
      _restoreFailed = true;
      await _loadUser();
    });
  }

  Future<void> _logout() => _run(() async {
    try {
      await widget.client.logout(_token!);
    } on AuthException {
      /* Already revoked or expired. */
    }
    await _clear();
  });

  Future<void> _deleteAccount() => _run(() async {
    var cleanupPending = false;
    try {
      cleanupPending = await widget.client.deleteAccount(_token!);
    } on AuthException {
      // Deleted account / lost success response / expired session: sign out.
    }
    // Only successful deletion (or definitive 401) reaches local erasure.
    if (mounted) Navigator.of(context).popUntil((route) => route.isFirst);
    try {
      await widget.tokenStore.deleteToken();
    } finally {
      _token = null;
      _user = null;
      _restoreFailed = false;
      _email.clear();
      _password.clear();
      PaintingBinding.instance.imageCache.clear();
      PaintingBinding.instance.imageCache.clearLiveImages();
    }
    if (cleanupPending && mounted) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) {
          ScaffoldMessenger.of(context).showSnackBar(
            const SnackBar(
              content: Text('Аккаунт удалён. Удаление файлов завершается.'),
            ),
          );
        }
      });
    }
  });

  Future<void> _register() async {
    final email = await Navigator.of(context).push<String>(
      MaterialPageRoute(
        builder: (_) => RegistrationScreen(client: widget.client),
      ),
    );
    if (!mounted || email == null) return;
    setState(() {
      _email.text = email;
      _password.clear();
      _error = null;
    });
    ScaffoldMessenger.of(context).showSnackBar(
      const SnackBar(content: Text('Аккаунт создан. Теперь войдите.')),
    );
  }

  Future<void> _resetPassword() async {
    final email = await Navigator.of(context).push<String>(
      MaterialPageRoute(
        builder: (_) => PasswordResetScreen(client: widget.client),
      ),
    );
    if (!mounted || email == null) return;
    setState(() {
      _email.text = email;
      _password.clear();
      _error = null;
    });
    ScaffoldMessenger.of(context).showSnackBar(
      const SnackBar(content: Text('Пароль изменён. Войдите с новым паролем.')),
    );
  }

  Future<String>? _currencyRecovery;
  Future<void>? _optionalCurrencyNavigation;

  Future<String> _recoverCurrency() => _currencyRecovery ??=
      _recoverCurrencyOnce().whenComplete(() => _currencyRecovery = null);

  Future<String> _recoverCurrencyOnce() async {
    try {
      // Wait for the optional route to be removed, then refresh account authority.
      await _optionalCurrencyNavigation;
      final token = _token;
      if (token == null || await widget.tokenStore.readToken() != token) {
        throw const AuthException();
      }
      final current = await widget.client.getMe(token);
      if (!mounted || _token != token || current.id != _user?.id) {
        throw const ResponseException();
      }
      if (!current.needsCurrencySelection) {
        setState(() => _user = current);
        return 'Основная валюта уже выбрана. Повторите действие.';
      }
      // Keep the existing account/underlying route mounted until selection succeeds.
      var unauthorized = false;
      final route = MaterialPageRoute<CurrentUser>(
        builder: (pickerContext) => CurrencySelectionScreen(
          client: widget.client,
          token: token,
          user: current,
          onSaved: (user) => Navigator.of(pickerContext).pop(user),
          onUnauthorized: () async {
            unauthorized = true;
            Navigator.of(pickerContext).pop();
          },
        ),
      );
      final updated = await Navigator.of(context).push(route);
      await route.completed; // Keep the guard through the exit transition.
      if (unauthorized) throw const AuthException();
      if (updated == null) {
        return 'Выбор валюты не завершён. Повторите действие.';
      }
      if (!mounted || _token != token || updated.id != _user?.id) {
        throw const ResponseException();
      }
      setState(() => _user = updated);
      return 'Валюта сохранена. Повторите действие, когда будете готовы.';
    } on AuthException {
      rethrow;
    } on ApiException catch (error) {
      return error.message;
    } on ApiConfigurationException catch (error) {
      return error.message;
    } catch (_) {
      return 'Не удалось проверить основную валюту. Попробуйте снова.';
    }
  }

  Future<void> _changeCurrency() {
    if (_currencyRecovery != null) return Future<void>.value();
    return _optionalCurrencyNavigation ??= _changeCurrencyOnce().whenComplete(
      () => _optionalCurrencyNavigation = null,
    );
  }

  Future<void> _changeCurrencyOnce() async {
    final route = MaterialPageRoute<CurrentUser>(
      builder: (_) => CurrencySelectionScreen(
        client: widget.client,
        token: _token!,
        user: _user!,
        mandatory: false,
        onSaved: (user) => Navigator.of(context).pop(user),
        onUnauthorized: () async {
          Navigator.of(context).pop();
          await _run(_clear);
        },
      ),
    );
    final updated = await Navigator.of(context).push(route);
    await route.completed;
    if (mounted && updated != null) setState(() => _user = updated);
  }

  @override
  Widget build(BuildContext context) =>
      _user != null && _user!.needsCurrencySelection
      ? CurrencySelectionScreen(
          key: ValueKey('currency-${_user!.id}'),
          client: widget.client,
          token: _token!,
          user: _user!,
          onSaved: (user) => setState(() => _user = user),
          onUnauthorized: () => _run(_clear),
        )
      : _user != null
      ? ExpensesScreen(
          key: ValueKey(_user!.id),
          user: _user,
          onLogout: _logout,
          onDeleteAccount: _deleteAccount,
          onChangeCurrency: _changeCurrency,
          onCurrencyRequired: _recoverCurrency,
          authBusy: _busy,
          authError: _error,
          imageService: widget.imageService,
          client: widget.client,
          token: _token!,
          onUnauthorized: () => _run(_clear),
          askAssistantWithHistory: (message, history) async {
            final token = await widget.tokenStore.readToken();
            if (token == null || token.isEmpty) throw const AuthException();
            return widget.client.askExpenses(token, message, history: history);
          },
        )
      : Scaffold(
          appBar: AppBar(
            actions: [
              if (kDebugMode &&
                  !kIsWeb &&
                  defaultTargetPlatform == TargetPlatform.iOS)
                IconButton(
                  tooltip: 'Receipt Training Export',
                  icon: const Icon(Icons.science_outlined),
                  onPressed: () => Navigator.of(context).push(
                    MaterialPageRoute<void>(
                      builder: (_) => const ReceiptTrainingExportScreen(),
                    ),
                  ),
                ),
            ],
            backgroundColor: formBackground,
            surfaceTintColor: Colors.transparent,
          ),
          backgroundColor: formBackground,
          body: SoftPageBody(
            authBranding: true,
            icon: Icons.check_circle_outline,
            description: 'Ваши расходы под контролем',
            spaceFields: true,
            child: Column(
              children: [
                if (_busy) const Text('Подождите...'),
                if (_restoreFailed) ...[
                  ElevatedButton(
                    onPressed: _busy ? null : _restore,
                    child: const Text('Повторить'),
                  ),
                ] else if (!_busy) ...[
                  AuthEmailField(controller: _email),
                  TextField(
                    controller: _password,
                    obscureText: true,
                    autocorrect: false,
                    enableSuggestions: false,
                    decoration: const InputDecoration(labelText: 'Пароль'),
                  ),
                  ElevatedButton(onPressed: _login, child: const Text('Войти')),
                  TextButton(
                    onPressed: _resetPassword,
                    child: const Text('Забыли пароль?'),
                  ),
                  TextButton(
                    onPressed: _register,
                    child: const Text('Создать аккаунт'),
                  ),
                ],
                if (_error != null) Text(_error!),
              ],
            ),
          ),
        );
}
