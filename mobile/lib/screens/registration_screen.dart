import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';

import '../widgets/soft_page.dart';
import '../widgets/form_style.dart';

import '../api/api_client.dart';
import '../config/api_config.dart';

class RegistrationScreen extends StatefulWidget {
  final ApiClient client;
  const RegistrationScreen({super.key, required this.client});
  @override
  State<RegistrationScreen> createState() => _RegistrationScreenState();
}

class _RegistrationScreenState extends State<RegistrationScreen> {
  final _email = TextEditingController();
  final _code = TextEditingController();
  final _name = TextEditingController();
  final _password = TextEditingController();
  final _confirmation = TextEditingController();
  RegistrationChallenge? _challenge;
  Timer? _timer;
  int _seconds = 0;
  bool _busy = false;
  String? _error;

  @override
  void dispose() {
    _timer?.cancel();
    for (final controller in [_email, _code, _name, _password, _confirmation]) {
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
      final challenge = await widget.client.startRegistration(email);
      if (!mounted) return;
      _timer?.cancel();
      setState(() {
        _email.text = email;
        _challenge = challenge;
        _code.clear();
        _seconds = challenge.resendAfter;
      });
      _timer = Timer.periodic(const Duration(seconds: 1), (timer) {
        final remaining = challenge.resendAfter - timer.tick;
        setState(() {
          _seconds = remaining > 0 ? remaining : 0;
        });
        if (_seconds == 0) timer.cancel();
      });
    });
  }

  Future<void> _verify() async {
    String? error;
    if (!RegExp(r'^[0-9]{6}$').hasMatch(_code.text)) {
      error = 'Введите код из 6 цифр.';
    } else if (_name.text.trim().isEmpty) {
      error = 'Введите имя.';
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
      await widget.client.verifyRegistration(
        _challenge!.challengeId,
        _code.text,
        _name.text.trim(),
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
      title: const Text('Создать аккаунт'),
    ),
    backgroundColor: formBackground,
    body: SoftPageBody(
      authBranding: true,
      icon: Icons.person_add_alt_1,
      description: 'Создайте аккаунт Qinndy',
      spaceFields: true,
      child: Column(
        children: [
          if (_challenge == null) ...[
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
            Text(_email.text),
            _field('Код', _code),
            _field('Имя', _name),
            _field('Пароль', _password, secret: true),
            _field('Подтверждение пароля', _confirmation, secret: true),
            ElevatedButton(
              onPressed: _busy ? null : _verify,
              child: const Text('Создать аккаунт'),
            ),
            TextButton(
              onPressed: _busy || _seconds > 0 ? null : _start,
              child: const Text('Отправить код ещё раз'),
            ),
            if (_seconds > 0) Text('Повторная отправка через $_seconds сек.'),
          ],
          if (_busy) const Text('Подождите...'),
          if (_error != null) Text(_error!),
        ],
      ),
    ),
  );
}
