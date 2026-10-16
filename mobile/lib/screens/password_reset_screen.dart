import 'dart:convert';

import 'package:flutter/material.dart';

import '../widgets/soft_page.dart';
import '../widgets/form_style.dart';

import '../api/api_client.dart';
import '../config/api_config.dart';

class PasswordResetScreen extends StatefulWidget {
  final ApiClient client;
  final String? linkToken;
  final Future<void> Function()? onLinkComplete;
  const PasswordResetScreen({
    super.key,
    required this.client,
    this.linkToken,
    this.onLinkComplete,
  });
  @override
  State<PasswordResetScreen> createState() => _PasswordResetScreenState();
}

class _PasswordResetScreenState extends State<PasswordResetScreen> {
  final _email = TextEditingController();
  final _code = TextEditingController();
  final _password = TextEditingController();
  final _confirmation = TextEditingController();
  PasswordResetChallenge? _challenge;
  bool _busy = false;
  bool _success = false;
  String? _error;

  @override
  void dispose() {
    for (final controller in [_email, _code, _password, _confirmation]) {
      controller.dispose();
    }
    super.dispose();
  }

  Future<void> _run(Future<void> Function() action) async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await action();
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

  Future<void> _start() async {
    final email = _email.text.trim().toLowerCase();
    if (!RegExp(r'^[^@\s]+@[^@\s]+\.[^@\s]+$').hasMatch(email)) {
      setState(() {
        _error = 'Введите корректный email.';
      });
      return;
    }
    await _run(() async {
      final challenge = await widget.client.startPasswordReset(email);
      if (!mounted) return;
      setState(() {
        _email.text = email;
        _challenge = challenge;
        _code.clear();
      });
    });
  }

  Future<void> _verify() async {
    String? error;
    if (widget.linkToken == null &&
        !RegExp(r'^[0-9]{6}$').hasMatch(_code.text)) {
      error = 'Введите код из 6 цифр.';
    } else if (_password.text.runes.length < 6 ||
        utf8.encode(_password.text).length > 72) {
      error = 'Пароль: минимум 6 символов, максимум 72 байта UTF-8.';
    } else if (_password.text != _confirmation.text) {
      error = 'Пароли не совпадают.';
    }
    if (error != null) {
      setState(() {
        _error = error;
      });
      return;
    }
    await _run(() async {
      if (widget.linkToken != null) {
        await widget.client.resetPasswordFromLink(
          widget.linkToken!,
          _password.text,
        );
        _password.clear();
        _confirmation.clear();
        if (mounted) setState(() => _success = true);
        return;
      }
      await widget.client.verifyPasswordReset(
        _challenge!.challengeId,
        _code.text,
        _password.text,
      );
      if (mounted) Navigator.of(context).pop(_email.text);
    });
  }

  Widget _field(
    String label,
    TextEditingController controller, {
    bool secret = false,
  }) => TextField(
    key: ValueKey(label),
    controller: controller,
    enabled: !_busy,
    obscureText: secret,
    autocorrect: !secret,
    enableSuggestions: !secret,
    decoration: InputDecoration(labelText: label),
  );

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(
      backgroundColor: formBackground,
      surfaceTintColor: Colors.transparent,
      title: const Text('Восстановление пароля'),
    ),
    backgroundColor: formBackground,
    body: SoftPageBody(
      authBranding: true,
      icon: Icons.lock_reset,
      description: 'Восстановите доступ к Qinndy',
      spaceFields: true,
      child: Column(
        children: [
          if (_success) ...[
            const Text('Пароль изменён. Войдите с новым паролем.'),
            ElevatedButton(
              onPressed: _busy
                  ? null
                  : () => _run(() async {
                      try {
                        await widget.onLinkComplete?.call();
                      } catch (_) {
                        throw const ApiException(
                          'Не удалось очистить старую сессию. Попробуйте снова.',
                        );
                      }
                    }),
              child: const Text('Перейти ко входу'),
            ),
          ] else if (_challenge == null && widget.linkToken == null) ...[
            AuthEmailField(
              key: const ValueKey('Email'),
              controller: _email,
              enabled: !_busy,
            ),
            ElevatedButton(
              onPressed: _busy ? null : _start,
              child: const Text('Получить код'),
            ),
          ] else ...[
            if (widget.linkToken == null) ...[
              const Text(
                'Если аккаунт с таким email существует, код отправлен.',
              ),
              Text(_email.text),
              _field('Код', _code),
            ],
            _field('Новый пароль', _password, secret: true),
            _field('Подтверждение нового пароля', _confirmation, secret: true),
            ElevatedButton(
              onPressed: _busy ? null : _verify,
              child: const Text('Сменить пароль'),
            ),
          ],
          if (_busy) const Text('Подождите...'),
          if (_error != null) Text(_error!),
        ],
      ),
    ),
  );
}
