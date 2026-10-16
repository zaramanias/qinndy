import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:docagent_mobile/api/api_client.dart';
import 'package:docagent_mobile/assistant/expense_assistant_response.dart';
import 'package:docagent_mobile/config/api_config.dart';
import 'package:docagent_mobile/screens/assistant_screen.dart';
import 'package:docagent_mobile/screens/login_screen.dart';

import 'auth_test.dart' show MemoryStore;

Map<String, dynamic> fixture([String name = 'answered']) => jsonDecode(
  File('test/fixtures/expense_assistant/$name.json').readAsStringSync(),
);

http.Response response([String name = 'answered']) => http.Response(
  jsonEncode(fixture(name)),
  200,
  headers: {'content-type': 'application/json; charset=utf-8'},
);

ApiClient client(
  Future<http.Response> Function(http.Request) fn, {
  Duration timeout = const Duration(seconds: 55),
}) => ApiClient(
  config: const ApiConfig(baseUrl: 'https://example.test'),
  client: MockClient(fn),
  assistantTimeout: timeout,
);

void main() {
  test('item tool envelope uses backend answer without arithmetic', () {
    final json = fixture();
    json['tool'] = 'receipt_items';
    json['answer'] = 'По сохранённым позициям чеков куплено: 5 ед.';
    json['data'] = {'quantities': [{'value': '5', 'unit': 'pcs'}]};
    final result = ExpenseAssistantResponse.fromJson(json);
    expect(result.answer, json['answer']);
    expect(result.data!['quantities'][0]['value'], '5');
  });

  test(
    'actual application/json UTF8 response preserves Russian caveat',
    () async {
      final c = client(
        (_) async => http.Response.bytes(
          utf8.encode(jsonEncode(fixture())),
          200,
          headers: {'content-type': 'application/json'},
        ),
      );
      addTearDown(c.close);
      final result = await c.askExpenses('token', 'Сколько потратил?');
      expect(result.answer, fixture()['answer']);
      expect(result.answer, contains('Валюта не подтверждена'));
    },
  );

  test('expense endpoint, existing Bearer, only trimmed message', () async {
    final c = client((r) async {
      expect(r.method, 'POST');
      expect(r.url.path, '/assistant/expenses');
      expect(r.headers['authorization'], 'Bearer test-session');
      expect(jsonDecode(r.body), {
        'message': 'Сколько потратил за сентябрь 2026?',
      });
      return response();
    });
    addTearDown(c.close);
    final result = await c.askExpenses(
      'test-session',
      ' Сколько потратил за сентябрь 2026? ',
    );
    expect(result.answered, true);
    expect(result.data!['totals'][0]['value'], '6.25');
    expect(result.data!['totals'][0]['currency_state'], 'UNKNOWN');
    expect(result.answer, fixture()['answer']);
    expect(
      result.warnings,
      contains('UNKNOWN_CURRENCY_NOMINAL_ONLY; NOT_VERIFIED_MONETARY_TOTAL'),
    );
    expect(
      () => result.data!['totals'][0]['value'] = '99',
      throwsUnsupportedError,
    );
    expect(() => result.warnings.add('changed'), throwsUnsupportedError);
  });

  for (final name in [
    'answered',
    'mixed',
    'unsupported',
    'clarification',
    'zero',
    'top',
    'groups',
    'comparison',
    'list',
  ]) {
    test(
      'actual backend $name envelope parses without financial conversion',
      () {
        final result = ExpenseAssistantResponse.fromJson(fixture(name));
        expect(result.answer, fixture(name)['answer']);
        expect(result.data, fixture(name)['data']);
        if (name == 'mixed') {
          expect(result.data!['totals'].length, 3);
          expect(result.answer, contains('без общего денежного итога'));
        }
      },
    );
  }

  for (final fault in [
    'version',
    'extra',
    'missing',
    'status',
    'tool',
    'calls',
    'warnings',
    'ok',
    'data',
  ]) {
    test('malformed expense $fault rejected', () {
      final f = fixture();
      switch (fault) {
        case 'version':
          f['schema_version'] = 'assistant-api-v1';
        case 'extra':
          f['user_id'] = 1;
        case 'missing':
          f.remove('answer');
        case 'status':
          f['status'] = 'INVENTED';
        case 'tool':
          f['tool'] = 'SQL';
        case 'calls':
          f['tool_calls'] = 2;
        case 'warnings':
          f['warnings'] = [1];
        case 'ok':
          f['ok'] = false;
        case 'data':
          f['data'] = null;
      }
      expect(() => ExpenseAssistantResponse.fromJson(f), throwsFormatException);
    });
  }

  for (final text in ['', ' \n ', 'я' * 2049, 'x' * 4097]) {
    test('expense input local bound ${text.length}', () async {
      var calls = 0;
      final c = client((_) async {
        calls++;
        return response();
      });
      addTearDown(c.close);
      await expectLater(
        c.askExpenses('token', text),
        throwsA(isA<ValidationException>()),
      );
      expect(calls, 0);
    });
  }

  for (final status in [401, 413, 422, 429, 500, 502, 503]) {
    test('expense HTTP $status has safe existing error', () async {
      final c = client((_) async => http.Response('private-upstream', status));
      addTearDown(c.close);
      await expectLater(
        c.askExpenses('token', 'question'),
        throwsA(
          status == 401
              ? isA<AuthException>()
              : status == 429
              ? isA<RateLimitException>()
              : status < 500
              ? isA<ValidationException>()
              : isA<ServerException>(),
        ),
      );
    });
  }

  test('expense timeout/network/malformed/oversized responses', () async {
    final slow = client(
      (_) => Completer<http.Response>().future,
      timeout: const Duration(milliseconds: 1),
    );
    addTearDown(slow.close);
    await expectLater(
      slow.askExpenses('token', 'x'),
      throwsA(isA<AssistantTimeoutException>()),
    );
    final network = client((_) async => throw http.ClientException('private'));
    addTearDown(network.close);
    await expectLater(
      network.askExpenses('token', 'x'),
      throwsA(isA<NetworkException>()),
    );
    for (final body in [
      'not-json',
      'x' * 98305,
      jsonEncode({'schema_version': 'v999'}),
    ]) {
      final c = client((_) async => http.Response(body, 200));
      await expectLater(
        c.askExpenses('token', 'x'),
        throwsA(isA<ResponseException>()),
      );
      c.close();
    }
  });

  testWidgets('loading, duplicate guard and exact mixed-currency answer', (
    t,
  ) async {
    final pending = Completer<ExpenseAssistantResponse>();
    var calls = 0;
    await t.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: AssistantScreen(
            send: (_) {
              calls++;
              return pending.future;
            },
            onUnauthorized: () async {},
          ),
        ),
      ),
    );
    await t.enterText(
      find.byType(TextField),
      'Сколько потратил за прошлый месяц?',
    );
    await t.tap(find.byTooltip('Отправить'));
    await t.pump();
    expect(find.text('Ищу ответ…'), findsOneWidget);
    expect(t.widget<TextField>(find.byType(TextField)).enabled, false);
    await t.tap(find.byTooltip('Отправить'));
    expect(calls, 1);
    pending.complete(ExpenseAssistantResponse.fromJson(fixture('mixed')));
    await t.pumpAndSettle();
    expect(find.text(fixture('mixed')['answer']), findsOneWidget);
    expect(find.text('Ищу ответ…'), findsNothing);
    expect(t.widget<TextField>(find.byType(TextField)).enabled, true);
    expect(find.textContaining('€'), findsNothing);
  });

  for (final name in ['unsupported', 'clarification', 'zero']) {
    testWidgets('$name backend message displayed unchanged', (t) async {
      await t.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: AssistantScreen(
              send: (_) async =>
                  ExpenseAssistantResponse.fromJson(fixture(name)),
              onUnauthorized: () async {},
            ),
          ),
        ),
      );
      await t.enterText(find.byType(TextField), 'question');
      await t.tap(find.byTooltip('Отправить'));
      await t.pumpAndSettle();
      expect(find.text(fixture(name)['answer']), findsOneWidget);
    });
  }

  for (final empty in [null, '', ' \n ']) {
    testWidgets('empty expense answer has a friendly fallback: $empty', (
      t,
    ) async {
      final body = fixture()..['answer'] = empty;
      await t.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: AssistantScreen(
              send: (_) async => ExpenseAssistantResponse.fromJson(body),
              onUnauthorized: () async {},
            ),
          ),
        ),
      );
      await t.enterText(find.byType(TextField), 'question');
      await t.tap(find.byTooltip('Отправить'));
      await t.pumpAndSettle();
      expect(
        find.text(
          'Ассистент не вернул текст ответа. Попробуйте уточнить вопрос.',
        ),
        findsOneWidget,
      );
      expect(find.textContaining('€'), findsNothing);
    });
  }

  testWidgets('error message recovers for next expense request', (t) async {
    var calls = 0;
    await t.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: AssistantScreen(
            send: (_) async {
              if (calls++ == 0) throw const ServerException();
              return ExpenseAssistantResponse.fromJson(fixture());
            },
            onUnauthorized: () async {},
          ),
        ),
      ),
    );
    await t.enterText(find.byType(TextField), 'question');
    await t.tap(find.byTooltip('Отправить'));
    await t.pumpAndSettle();
    expect(find.text(const ServerException().message), findsOneWidget);
    expect(t.widget<TextField>(find.byType(TextField)).enabled, true);
    await t.enterText(find.byType(TextField), 'question again');
    await t.tap(find.byTooltip('Отправить'));
    await t.pumpAndSettle();
    expect(find.text(fixture()['answer']), findsOneWidget);
  });

  testWidgets(
    'authenticated navigation -> token store -> expense request -> answer',
    (t) async {
      final store = MemoryStore('existing-session');
      var calls = 0;
      final c = client((r) async {
        if (r.url.path == '/auth/me') {
          return http.Response(
            '{"id":1,"email":"test@example.com","name":"Test","primary_currency":"EUR","currency_selection_required":false,"currency_change_allowed":false}',
            200,
          );
        }
        if (r.url.path == '/assistant/expenses') {
          calls++;
          expect(r.method, 'POST');
          expect(r.headers['authorization'], 'Bearer refreshed-session');
          expect(jsonDecode(r.body), {
            'message': 'Сколько потратил за сентябрь 2026?',
          });
          return response();
        }
        expect(r.url.path, isNot('/assistant/product'));
        return http.Response('[]', 200);
      });
      addTearDown(c.close);
      await t.pumpWidget(
        MaterialApp(
          home: LoginScreen(client: c, tokenStore: store),
        ),
      );
      await t.pumpAndSettle();
      store.token = 'refreshed-session'; // prove token is read at send time
      await t.tap(find.text('Ассистент'));
      await t.pumpAndSettle();
      await t.enterText(
        find.byType(TextField),
        'Сколько потратил за сентябрь 2026?',
      );
      await t.tap(find.byTooltip('Отправить'));
      await t.pumpAndSettle();
      expect(calls, 1);
      expect(find.text(fixture()['answer']), findsOneWidget);
      expect(find.textContaining('€'), findsNothing);
      expect(store.token, 'refreshed-session');
    },
  );
}
