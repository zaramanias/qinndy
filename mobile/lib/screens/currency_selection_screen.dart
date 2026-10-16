import 'package:flutter/material.dart';

import '../account/currencies.dart';
import '../api/api_client.dart';
import '../config/api_config.dart';
import '../widgets/form_style.dart';
import '../widgets/soft_page.dart';

class CurrencySelectionScreen extends StatefulWidget {
  final ApiClient client;
  final String token;
  final CurrentUser user;
  final bool mandatory;
  final ValueChanged<CurrentUser> onSaved;
  final Future<void> Function() onUnauthorized;
  const CurrencySelectionScreen({
    super.key,
    required this.client,
    required this.token,
    required this.user,
    required this.onSaved,
    required this.onUnauthorized,
    this.mandatory = true,
  });

  @override
  State<CurrencySelectionScreen> createState() =>
      _CurrencySelectionScreenState();
}

class _CurrencySelectionScreenState extends State<CurrencySelectionScreen> {
  String? _selected;
  String? _error;
  bool _saving = false;
  @override
  void initState() {
    super.initState();
    if (currencyNames.containsKey(widget.user.primaryCurrency)) {
      _selected = widget.user.primaryCurrency;
    }
  }

  Future<void> _save() async {
    if (_saving || _selected == null) return;
    setState(() {
      _saving = true;
      _error = null;
    });
    try {
      final user = await widget.client.setAccountCurrency(
        widget.token,
        _selected!,
      );
      if (user.id != widget.user.id || user.needsCurrencySelection) {
        throw const ResponseException();
      }
      if (mounted) widget.onSaved(user);
    } on AuthException {
      if (mounted) await widget.onUnauthorized();
    } on ApiException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } on ApiConfigurationException catch (e) {
      if (mounted) setState(() => _error = e.message);
    } catch (_) {
      if (mounted) {
        setState(
          () => _error = 'Не удалось сохранить валюту. Попробуйте снова.',
        );
      }
    } finally {
      if (mounted) setState(() => _saving = false);
    }
  }

  @override
  Widget build(BuildContext context) => PopScope(
    canPop: !widget.mandatory && !_saving,
    child: Scaffold(
      backgroundColor: formBackground,
      appBar: AppBar(
        automaticallyImplyLeading: !widget.mandatory,
        title: const Text('Основная валюта'),
        backgroundColor: formBackground,
      ),
      body: SoftPageBody(
        icon: Icons.currency_exchange,
        description: 'Выберите основную валюту',
        spaceFields: true,
        child: Column(
          children: [
            const Text(
              'В ней qinndy будет сохранять и показывать ваши новые расходы. '
              'Старые расходы без указанной валюты не будут автоматически изменены.',
            ),
            DropdownButtonFormField<String>(
              initialValue: _selected,
              isExpanded: true,
              decoration: const InputDecoration(labelText: 'Валюта'),
              items: currencyNames.keys
                  .map(
                    (code) => DropdownMenuItem(
                      value: code,
                      child: Text(currencyLabel(code)),
                    ),
                  )
                  .toList(),
              onChanged: _saving
                  ? null
                  : (value) => setState(() => _selected = value),
            ),
            if (_error != null) Text(_error!),
            if (_saving) const LinearProgressIndicator(),
            ElevatedButton(
              onPressed: _saving || _selected == null ? null : _save,
              child: const Text('Подтвердить валюту'),
            ),
          ],
        ),
      ),
    ),
  );
}
