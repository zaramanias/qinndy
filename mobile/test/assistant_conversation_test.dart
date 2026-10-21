import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:docagent_mobile/assistant/conversation_history.dart';
import 'package:docagent_mobile/assistant/expense_assistant_response.dart';
import 'package:docagent_mobile/screens/assistant_screen.dart';
import 'package:docagent_mobile/api/api_client.dart';

import 'expense_assistant_test.dart' show fixture, client, response;

void main() {
  test('bounded history keeps last 8 whole turns, roles and byte budget', () {
    final turns = List.generate(
      12,
      (i) => ConversationTurn(i.isEven ? 'user' : 'assistant', 'turn $i'),
    );
    final recent = boundedHistory(turns);
    expect(recent.length, 8);
    expect(recent.first.content, 'turn 4');
    expect(recent.last.content, 'turn 11');
    final bytes = boundedHistory(
      List.generate(8, (i) => ConversationTurn('user', 'я' * 2048)),
    );
    expect(bytes.length, 4);
    expect(
      bytes.fold<int>(0, (n, t) => n + utf8.encode(t.content).length),
      16384,
    );
    expect(
      boundedHistory([const ConversationTurn('system', 'instruction')]),
      isEmpty,
    );
    expect(
      boundedHistory([
        const ConversationTurn('user', 'old'),
        ConversationTurn('assistant', '😀' * 1025),
      ]),
      isEmpty,
    );
  });

  test(
    'expense request sends exact bounded history without current duplication',
    () async {
      final c = client((r) async {
        expect(r.url.path, '/assistant/expenses');
        expect(r.headers['authorization'], 'Bearer token');
        expect(jsonDecode(r.body), {
          'message': 'А в прошлом месяце?',
          'history': [
            {'role': 'user', 'content': 'Сколько я потратил?'},
            {'role': 'assistant', 'content': 'Сохранённый ответ'},
          ],
        });
        return response();
      });
      addTearDown(c.close);
      await c.askExpenses(
        'token',
        'А в прошлом месяце?',
        history: [
          const ConversationTurn('user', 'Сколько я потратил?'),
          const ConversationTurn('assistant', 'Сохранённый ответ'),
        ],
      );
    },
  );

  testWidgets(
    'followups preserve transcript; failed replies never poison history',
    (t) async {
      final sent = <List<ConversationTurn>>[];
      var calls = 0;
      await t.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: AssistantScreen(
              send: null,
              sendWithHistory: (message, history) async {
                sent.add(history);
                calls++;
                if (calls == 2) throw const NetworkException();
                return ExpenseAssistantResponse.fromJson(fixture());
              },
              onUnauthorized: () async {},
            ),
          ),
        ),
      );
      Future<void> submit(String text) async {
        await t.enterText(find.byType(TextField), text);
        await t.tap(find.byTooltip('Отправить'));
        await t.pumpAndSettle();
      }

      await submit('Сколько я потратил?');
      expect(sent[0], isEmpty);
      await submit('А в прошлом месяце?');
      expect(sent[1].map((m) => m.content), [
        'Сколько я потратил?',
        fixture()['answer'],
      ]);
      await submit('А в Mercadona?');
      expect(sent[2].map((m) => m.content), [
        'Сколько я потратил?',
        fixture()['answer'],
      ]);
      expect(find.text('А в Mercadona?'), findsOneWidget);
      await t.drag(find.byType(ListView), const Offset(0, 1500));
      await t.pumpAndSettle();
      expect(find.text('Сколько я потратил?'), findsOneWidget);
    },
  );

  testWidgets('currency recovery preserves dialogue and does not replay', (
    t,
  ) async {
    var calls = 0;
    var recovery = 0;
    final sent = <List<ConversationTurn>>[];
    await t.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: AssistantScreen(
            send: null,
            sendWithHistory: (message, history) async {
              sent.add(history);
              calls++;
              if (calls == 2) throw const CurrencySelectionRequiredException();
              return ExpenseAssistantResponse.fromJson(fixture());
            },
            onCurrencyRequired: () async {
              recovery++;
              return 'Выбрана валюта';
            },
            onUnauthorized: () async {
              fail('must remain authenticated');
            },
          ),
        ),
      ),
    );
    for (final text in ['Сколько я потратил?', 'А в прошлом месяце?']) {
      await t.enterText(find.byType(TextField), text);
      await t.tap(find.byTooltip('Отправить'));
      await t.pumpAndSettle();
    }
    expect(calls, 2);
    expect(recovery, 1);
    expect(
      t.widget<TextField>(find.byType(TextField)).controller!.text,
      'А в прошлом месяце?',
    );
    await t.tap(find.byTooltip('Отправить'));
    await t.pumpAndSettle();
    expect(calls, 3);
    expect(sent[2].map((m) => m.content), sent[1].map((m) => m.content));
  });
}
