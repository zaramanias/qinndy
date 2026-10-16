import 'package:flutter/material.dart';

import '../api/api_client.dart';
import '../config/api_config.dart';

class HealthScreen extends StatefulWidget {
  final ApiClient client;
  const HealthScreen({super.key, required this.client});

  @override
  State<HealthScreen> createState() => _HealthScreenState();
}

class _HealthScreenState extends State<HealthScreen> {
  String _message = 'Проверяем сервер...';
  bool _loading = true;

  @override
  void initState() {
    super.initState();
    _check();
  }

  Future<void> _check() async {
    setState(() {
      _loading = true;
      _message = 'Проверяем сервер...';
    });
    String message;
    try {
      await widget.client.health();
      message = 'Сервер доступен';
    } on ApiConfigurationException catch (error) {
      message = 'Ошибка конфигурации: ${error.message}';
    } on ApiException catch (error) {
      message = error.message;
    }
    if (!mounted) return;
    setState(() {
      _loading = false;
      _message = message;
    });
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(title: const Text('DocAgent')),
    body: Center(
      child: Padding(
        padding: const EdgeInsets.all(24),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(_message),
            const SizedBox(height: 16),
            ElevatedButton(
              onPressed: _loading ? null : _check,
              child: const Text('Проверить снова'),
            ),
          ],
        ),
      ),
    ),
  );
}
