import 'dart:convert';

import 'package:flutter/material.dart';

import '../assistant/assistant_reply.dart';
import '../assistant/conversation_history.dart';
import '../api/api_client.dart';
import '../design/app_tokens.dart';

enum MessageRole { user, assistant, state }

class AssistantMessage {
  final MessageRole role;
  final String text;
  final AssistantReply? response;
  const AssistantMessage(this.role, this.text, [this.response]);
}

/// Current screen session only. No token, persistence, financial calculations or logging.
class AssistantScreen extends StatefulWidget {
  final Future<AssistantReply> Function(String)? send;
  final Future<AssistantReply> Function(String, List<ConversationTurn>)?
  sendWithHistory;
  final Future<void> Function() onUnauthorized;
  final Future<String> Function()? onCurrencyRequired;
  const AssistantScreen({
    super.key,
    this.onCurrencyRequired,
    this.sendWithHistory,
    required this.send,
    required this.onUnauthorized,
  });
  @override
  State<AssistantScreen> createState() => _AssistantScreenState();
}

class _AssistantScreenState extends State<AssistantScreen> {
  final _input = TextEditingController();
  final _scroll = ScrollController();
  final _messages = <AssistantMessage>[];
  final _dialogue = <ConversationTurn>[];
  bool _busy = false;
  String? _inputError;
  @override
  void dispose() {
    _input.dispose();
    _scroll.dispose();
    super.dispose();
  }

  void _bottom() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted && _scroll.hasClients) {
        _scroll.animateTo(
          _scroll.position.maxScrollExtent,
          duration: const Duration(milliseconds: 200),
          curve: Curves.easeOut,
        );
      }
    });
  }

  Future<void> _send() async {
    if (_busy || (widget.send == null && widget.sendWithHistory == null)) {
      return;
    }
    final text = _input.text.trim();
    if (text.isEmpty) return;
    if (utf8.encode(text).length > 4096) {
      setState(() => _inputError = 'Вопрос слишком длинный. Сократите его.');
      return;
    }
    setState(() {
      _busy = true;
      _inputError = null;
      _messages.add(AssistantMessage(MessageRole.user, text));
      _input.clear();
    });
    _bottom();
    try {
      final result = widget.sendWithHistory != null
          ? await widget.sendWithHistory!(text, boundedHistory(_dialogue))
          : await widget.send!(text);
      if (!mounted) return;
      if (result.ok &&
          result.answer != null &&
          result.answer!.trim().isNotEmpty) {
        _dialogue.addAll([
          ConversationTurn('user', text),
          ConversationTurn('assistant', result.answer!),
        ]);
      }
      final displayText =
          result.answer != null && result.answer!.trim().isNotEmpty
          ? result.answer!
          : result.answered
          ? 'Ассистент не вернул текст ответа. Попробуйте уточнить вопрос.'
          : result.ok
          ? 'Пока не могу надёжно ответить на этот вопрос. Попробуйте уточнить период или фильтры.'
          : 'Ассистент временно недоступен. Попробуйте позже.';
      setState(
        () => _messages.add(
          AssistantMessage(
            result.answered ? MessageRole.assistant : MessageRole.state,
            displayText,
            result,
          ),
        ),
      );
    } on CurrencySelectionRequiredException catch (error) {
      if (!mounted) return;
      setState(() {
        if (_messages.isNotEmpty &&
            _messages.last.role == MessageRole.user &&
            _messages.last.text == text) {
          _messages.removeLast();
        }
        _input.text = text;
      });
      try {
        final notice = await widget.onCurrencyRequired?.call() ?? error.message;
        if (mounted) setState(() => _inputError = notice);
      } on AuthException {
        await widget.onUnauthorized();
      }
    } on AuthException {
      await widget.onUnauthorized();
    } on ApiException catch (error) {
      if (mounted) {
        setState(
          () =>
              _messages.add(AssistantMessage(MessageRole.state, error.message)),
        );
      }
    } catch (_) {
      if (mounted) {
        setState(
          () => _messages.add(
            const AssistantMessage(
              MessageRole.state,
              'Не удалось отправить вопрос. Попробуйте позже.',
            ),
          ),
        );
      }
    } finally {
      if (mounted) {
        setState(() => _busy = false);
        _bottom();
      }
    }
  }

  @override
  Widget build(BuildContext context) => Column(
    children: [
      const Padding(
        padding: EdgeInsets.all(12),
        child: Text(
          'Ассистент qinndy',
          style: TextStyle(fontSize: 22, fontWeight: FontWeight.w700),
        ),
      ),
      Expanded(
        child: _messages.isEmpty
            ? const Center(
                child: Padding(
                  padding: EdgeInsets.all(24),
                  child: Text(
                    'Задайте вопрос о расходах.\nНапример: «Сколько я потратил за прошлый месяц?»',
                    textAlign: TextAlign.center,
                    style: TextStyle(color: AppTokens.secondaryText),
                  ),
                ),
              )
            : ListView.builder(
                controller: _scroll,
                padding: const EdgeInsets.all(16),
                itemCount: _messages.length + (_busy ? 1 : 0),
                itemBuilder: (context, index) {
                  if (index == _messages.length) {
                    return const Padding(
                      padding: EdgeInsets.all(16),
                      child: Row(
                        children: [
                          SizedBox(
                            width: 18,
                            height: 18,
                            child: CircularProgressIndicator(strokeWidth: 2),
                          ),
                          SizedBox(width: 12),
                          Text('Ищу ответ…'),
                        ],
                      ),
                    );
                  }
                  final message = _messages[index];
                  return Align(
                    alignment: message.role == MessageRole.user
                        ? Alignment.centerRight
                        : Alignment.centerLeft,
                    child: Container(
                      constraints: const BoxConstraints(maxWidth: 600),
                      margin: const EdgeInsets.only(bottom: 12),
                      padding: const EdgeInsets.all(16),
                      decoration: BoxDecoration(
                        color: message.role == MessageRole.user
                            ? const Color(0xFFD4F0DF)
                            : Colors.white,
                        borderRadius: BorderRadius.circular(
                          AppTokens.fieldRadius,
                        ),
                      ),
                      child: SelectableText(message.text),
                    ),
                  );
                },
              ),
      ),
      Padding(
        padding: const EdgeInsets.fromLTRB(16, 8, 16, 12),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.end,
          children: [
            Expanded(
              child: TextField(
                controller: _input,
                enabled:
                    !_busy &&
                    (widget.send != null || widget.sendWithHistory != null),
                minLines: 1,
                maxLines: 4,
                decoration: InputDecoration(
                  hintText: 'Ваш вопрос',
                  errorText: _inputError,
                  filled: true,
                  fillColor: Colors.white,
                  border: OutlineInputBorder(
                    borderRadius: BorderRadius.circular(14),
                  ),
                ),
                textInputAction: TextInputAction.send,
                onSubmitted: (_) => _send(),
              ),
            ),
            const SizedBox(width: 8),
            IconButton.filled(
              onPressed:
                  _busy ||
                      (widget.send == null && widget.sendWithHistory == null)
                  ? null
                  : _send,
              tooltip: 'Отправить',
              icon: const Icon(Icons.send_rounded),
            ),
          ],
        ),
      ),
    ],
  );
}
