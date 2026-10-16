import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:docagent_mobile/api/api_client.dart';
import 'package:docagent_mobile/config/api_config.dart';
import 'package:docagent_mobile/assistant/assistant_response.dart';
import 'package:docagent_mobile/screens/assistant_screen.dart';
import 'package:docagent_mobile/screens/login_screen.dart';

import 'auth_test.dart' show MemoryStore;

Map<String, dynamic> fixture([String name = 'answered']) =>
    jsonDecode(File('test/fixtures/assistant/$name.json').readAsStringSync());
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
  test('existing HTTP client sends only trimmed message + Bearer', () async {
    final c = client((r) async {
      expect(r.url.path, '/assistant/product');
      expect(r.method, 'POST');
      expect(r.headers['authorization'], 'Bearer test-token');
      expect(jsonDecode(r.body), {'message': 'Сколько огурцов я купила?'});
      return response();
    });
    addTearDown(c.close);
    final r = await c.askProduct('test-token', ' Сколько огурцов я купила? ');
    expect(r.answered, true);
    expect(r.data!['physical_items']['known_value'], isNull);
    expect(r.data!['coverage']['identity_coverage_status'], 'PARTIAL');
    expect(r.answer, contains('Полнота истории покупок не подтверждена'));
    expect(r.claims!['quantity_lifetime_total_allowed'], false);
    expect(
      () => r.data!['physical_items']['known_value'] = '2',
      throwsUnsupportedError,
    );
  });
  for (final name in ['unknown', 'unsupported', 'zero', 'history']) {
    test('published $name response remains distinct', () async {
      final r = AssistantResponse.fromJson(fixture(name));
      if (name == 'unknown') expect(r.resolutionStatus, 'UNKNOWN');
      if (name == 'unsupported') expect(r.status, 'UNSUPPORTED_INTENT');
      if (name == 'zero') {
        expect(r.data!['occurrence_count'], 0);
        expect(r.answer, fixture(name)['answer']);
      }
      if (name == 'history') expect(r.intent, 'PRODUCT_HISTORY');
    });
  }
  for (final fault in [
    'version',
    'extra',
    'missing',
    'quantity_type',
    'claim',
    'answer',
    'status',
  ]) {
    test('malformed $fault rejected', () {
      final f = fixture();
      switch (fault) {
        case 'version':
          f['schema_version'] = 'v999';
        case 'extra':
          f['user_id'] = 3;
        case 'missing':
          f.remove('status');
        case 'quantity_type':
          f['data']['physical_items']['known_value'] = 1;
        case 'claim':
          f['claims']['quantity_lifetime_total_allowed'] = true;
        case 'answer':
          f['answer'] = null;
        case 'status':
          f['status'] = 'invented';
      }
      expect(() => AssistantResponse.fromJson(f), throwsFormatException);
    });
  }
  for (final text in ['', ' \n ', 'я' * 2049, 'a' * 4097]) {
    test('input rejected locally: ${text.length}', () async {
      var calls = 0;
      final c = client((_) async {
        calls++;
        return response();
      });
      addTearDown(c.close);
      await expectLater(
        c.askProduct('token', text),
        throwsA(isA<ValidationException>()),
      );
      expect(calls, 0);
    });
  }
  for (final status in [401, 413, 422, 500, 502, 503]) {
    test('safe HTTP error $status', () async {
      final c = client((_) async => http.Response('upstream-secret', status));
      addTearDown(c.close);
      await expectLater(
        c.askProduct('token', 'x'),
        throwsA(
          status == 401
              ? isA<AuthException>()
              : status < 500
              ? isA<ValidationException>()
              : isA<ServerException>(),
        ),
      );
    });
  }
  test('network separate from timeout', () async {
    final c = client((_) async => throw http.ClientException('private'));
    addTearDown(c.close);
    await expectLater(
      c.askProduct('token', 'x'),
      throwsA(isA<NetworkException>()),
    );
    final slow = client(
      (_) => Completer<http.Response>().future,
      timeout: const Duration(milliseconds: 1),
    );
    addTearDown(slow.close);
    await expectLater(
      slow.askProduct('token', 'x'),
      throwsA(isA<AssistantTimeoutException>()),
    );
  });
  test('malformed JSON/oversized response', () async {
    for (final body in ['not-json', 'x' * 73729]) {
      final c = client((_) async => http.Response(body, 200));
      await expectLater(
        c.askProduct('token', 'x'),
        throwsA(isA<ResponseException>()),
      );
      c.close();
    }
  });
  testWidgets('empty/UTF8/duplicate protection and exact answer', (t) async {
    var calls = 0;
    final complete = Completer<AssistantResponse>();
    await t.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: AssistantScreen(
            send: (_) {
              calls++;
              return complete.future;
            },
            onUnauthorized: () async {},
          ),
        ),
      ),
    );
    await t.tap(find.byTooltip('Отправить'));
    expect(calls, 0);
    await t.enterText(find.byType(TextField), 'я' * 2049);
    await t.tap(find.byTooltip('Отправить'));
    await t.pump();
    expect(calls, 0);
    expect(find.text('Вопрос слишком длинный. Сократите его.'), findsOneWidget);
    await t.enterText(find.byType(TextField), 'Сколько огурцов я купила?');
    await t.tap(find.byTooltip('Отправить'));
    await t.tap(find.byTooltip('Отправить'));
    await t.pump();
    expect(calls, 1);
    expect(find.text('Ищу ответ…'), findsOneWidget);
    complete.complete(AssistantResponse.fromJson(fixture()));
    await t.pumpAndSettle();
    expect(find.text(fixture()['answer']), findsOneWidget);
    expect(find.text('Ищу ответ…'), findsNothing);
    expect(t.widget<TextField>(find.byType(TextField)).enabled, true);
  });
  for (final name in ['unknown', 'unsupported', 'zero']) {
    testWidgets('$name displays safe backend wording or clarification', (
      t,
    ) async {
      await t.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: AssistantScreen(
              send: (_) async => AssistantResponse.fromJson(fixture(name)),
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
          fixture(name)['answer'] ?? 'Пока не могу надёжно ответить на этот вопрос. Попробуйте уточнить период или фильтры.',
        ),
        findsOneWidget,
      );
      expect(t.takeException(), isNull);
    });
  }
  testWidgets(
    'auth store and existing clear policy via full login navigation',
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
          expect(r.headers['authorization'], 'Bearer existing-session');
          return http.Response('{}', 401);
        }
        return http.Response('[]', 200);
      });
      addTearDown(c.close);
      await t.pumpWidget(
        MaterialApp(
          home: LoginScreen(client: c, tokenStore: store),
        ),
      );
      await t.pumpAndSettle();
      await t.tap(find.text('Ассистент'));
      await t.pumpAndSettle();
      await t.enterText(find.byType(TextField), 'question');
      await t.tap(find.byTooltip('Отправить'));
      await t.pumpAndSettle();
      expect(calls, 1);
      expect(store.token, isNull);
      expect(find.byType(AssistantScreen), findsNothing);
    },
  );
  for (final error in [
    const NetworkException(),
    const AssistantTimeoutException(),
    const ServerException(),
    const ResponseException(),
  ]) {
    testWidgets('error bubble recovers: ${error.runtimeType}', (t) async {
      var calls = 0;
      await t.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: AssistantScreen(
              send: (_) async {
                if (calls++ == 0) throw error;
                return AssistantResponse.fromJson(fixture());
              },
              onUnauthorized: () async {},
            ),
          ),
        ),
      );
      await t.enterText(find.byType(TextField), 'question');
      await t.tap(find.byTooltip('Отправить'));
      await t.pumpAndSettle();
      expect(find.text(error.message), findsOneWidget);
      expect(t.widget<TextField>(find.byType(TextField)).enabled, true);
      await t.enterText(find.byType(TextField), 'another question');
      await t.tap(find.byTooltip('Отправить'));
      await t.pumpAndSettle();
      expect(find.text(fixture()['answer']), findsOneWidget);
      expect(calls, 2);
    });
  }
  testWidgets('leaving while pending does not update disposed state', (
    t,
  ) async {
    final pending = Completer<AssistantResponse>();
    await t.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: AssistantScreen(
            send: (_) => pending.future,
            onUnauthorized: () async {},
          ),
        ),
      ),
    );
    await t.enterText(find.byType(TextField), 'question');
    await t.tap(find.byTooltip('Отправить'));
    await t.pump();
    await t.pumpWidget(const MaterialApp(home: SizedBox()));
    pending.complete(AssistantResponse.fromJson(fixture()));
    await t.pumpAndSettle();
    expect(t.takeException(), isNull);
  });
}
