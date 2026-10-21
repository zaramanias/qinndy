import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:docagent_mobile/api/api_client.dart';
import 'package:docagent_mobile/assistant/expense_assistant_response.dart';
import 'package:docagent_mobile/screens/add_expense_screen.dart';
import 'package:docagent_mobile/screens/assistant_screen.dart';
import 'package:docagent_mobile/screens/currency_selection_screen.dart';
import 'package:docagent_mobile/screens/expenses_screen.dart';
import 'package:docagent_mobile/screens/login_screen.dart';
import 'package:docagent_mobile/screens/receipt_review_screen.dart';

import 'auth_test.dart' show MemoryStore, api;
import 'currency_onboarding_test.dart' show account, choose, confirm;
import 'expense_assistant_test.dart' show fixture;
import 'receipt_flow_test.dart' show snapshot;
import 'ui_helpers.dart';

http.Response jsonResponse(Object? body, [int status = 200]) => http.Response(
  jsonEncode(body),
  status,
  headers: {'content-type': 'application/json; charset=utf-8'},
);
const gateBody = {
  'detail': {
    'code': 'CURRENCY_SELECTION_REQUIRED',
    'message': 'Select a primary currency to continue.',
  },
};

const codeOnlyGate = {
  'detail': {'code': 'CURRENCY_SELECTION_REQUIRED'},
};
const differentMessageGate = {
  'detail': {
    'code': 'CURRENCY_SELECTION_REQUIRED',
    'message': 'Unrelated wording',
  },
};

void main() {
  for (final flow in ['add', 'receipt', 'assistant']) {
    for (final body in [
      gateBody,
      codeOnlyGate,
      differentMessageGate,
      {
        'detail': {'code': 'OTHER', 'message': 'CURRENCY_SELECTION_REQUIRED'},
      },
      {
        'detail': {'code': 'currency_selection_required'},
      },
      {'detail': 'CURRENCY_SELECTION_REQUIRED'},
      {'detail': null},
      [],
      null,
      'not-json',
    ]) {
      test('$flow recognizes only exact structured 403: $body', () async {
        final client = api(
          (_) async => body == 'not-json'
              ? http.Response('not-json', 403)
              : jsonResponse(body, 403),
        );
        addTearDown(client.close);
        Future<Object?> request() => flow == 'add'
            ? client.createExpense(
                'token',
                'Synthetic',
                'clothing',
                12.5,
                '2026-10-01',
              )
            : flow == 'receipt'
            ? client.confirmPendingReceipt(
                'token',
                'opaque',
                'Synthetic',
                'clothing',
                12.5,
                '2026-10-01',
              )
            : client.askExpenses('token', 'Synthetic question');
        await expectLater(
          request(),
          throwsA(
            body == gateBody ||
                    body == codeOnlyGate ||
                    body == differentMessageGate
                ? isA<CurrencySelectionRequiredException>()
                : isA<ApiException>().having(
                    (e) => e is CurrencySelectionRequiredException,
                    'not a currency gate',
                    false,
                  ),
          ),
        );
      });
    }
    test('$flow 401 remains AuthException even with currency body', () async {
      final client = api((_) async => jsonResponse(gateBody, 401));
      addTearDown(client.close);
      await expectLater(
        flow == 'add'
            ? client.createExpense(
                'token',
                'Synthetic',
                'clothing',
                12.5,
                '2026-10-01',
              )
            : flow == 'receipt'
            ? client.confirmPendingReceipt(
                'token',
                'opaque',
                'Synthetic',
                'clothing',
                12.5,
                '2026-10-01',
              )
            : client.askExpenses('token', 'Synthetic question'),
        throwsA(isA<AuthException>()),
      );
    });

    for (final mode in [
      'save',
      'put-failure',
      'put-401',
      'refresh-401',
      'refresh-network',
      'refresh-503',
      'already-selected',
      'other-403',
    ]) {
      testWidgets(
        '$flow currency recovery $mode preserves operation and never auto-posts',
        (t) async {
          final store = MemoryStore('token');
          var warmupPosts = 0;
          var meCalls = 0, posts = 0, puts = 0, deletes = 0;
          var selected = false,
              finished = false,
              putFails = mode == 'put-failure';
          final bodies = <Map<String, dynamic>>[];
          final client = api((r) async {
            if (r.url.path == '/categories') {
              return jsonResponse([
                {
                  'id': 'clothing',
                  'labels': {'ru': 'Одежда'},
                },
              ]);
            }
            expect(r.headers['authorization'], 'Bearer token');
            if (r.url.path == '/auth/me') {
              meCalls++;
              if (meCalls > 1 && mode == 'refresh-401') {
                return jsonResponse({}, 401);
              }
              if (meCalls > 1 && mode == 'refresh-network') {
                throw http.ClientException('offline');
              }
              if (meCalls > 1 && mode == 'refresh-503') {
                return jsonResponse({}, 503);
              }
              return jsonResponse(
                account(
                  currency: selected
                      ? 'GBP'
                      : meCalls == 1 || mode == 'already-selected'
                      ? 'EUR'
                      : null,
                ),
              );
            }
            if (r.url.path == '/account/currency') {
              expect(r.method, 'PUT');
              puts++;
              expect(jsonDecode(r.body), {'currency': 'GBP'});
              if (mode == 'put-401') return jsonResponse({}, 401);
              if (putFails) {
                putFails = false;
                return jsonResponse({}, 503);
              }
              selected = true;
              return jsonResponse(account(currency: 'GBP'));
            }
            if (r.method == 'DELETE') {
              deletes++;
              return jsonResponse({'status': 'ok'});
            }
            if (r.method == 'GET' && r.url.path == '/expenses') {
              return jsonResponse([]);
            }
            if (r.url.path == '/receipts/pending') {
              return jsonResponse(
                flow == 'receipt' && !finished
                    ? [snapshot(date: '2026-10-01')]
                    : [],
              );
            }
            if (flow == 'assistant' &&
                jsonDecode(r.body)['message'] == 'Earlier question') {
              warmupPosts++;
              return jsonResponse({...fixture(), 'answer': 'Earlier answer'});
            }
            expect(r.method, 'POST');
            posts++;
            expect(
              r.url.path,
              flow == 'add'
                  ? '/expenses'
                  : flow == 'receipt'
                  ? '/receipts/pending/opaque/confirm'
                  : '/assistant/expenses',
            );
            bodies.add(jsonDecode(r.body) as Map<String, dynamic>);
            if (posts == 1 || !selected) {
              return jsonResponse(
                mode == 'other-403'
                    ? {
                        'detail': {'code': 'OTHER'},
                      }
                    : gateBody,
                403,
              );
            }
            finished = true;
            return flow == 'add'
                ? jsonResponse({
                    'id': 1,
                    ...bodies.last,
                    'filename': 'manual',
                    'currency': 'GBP',
                  }, 201)
                : flow == 'receipt'
                ? jsonResponse({
                    'status': 'ok',
                    'duplicate_purchase': false,
                    'receipt': bodies.last,
                  })
                : jsonResponse(fixture());
          });
          addTearDown(client.close);
          await t.pumpWidget(
            MaterialApp(
              home: LoginScreen(client: client, tokenStore: store),
            ),
          );
          await t.pumpAndSettle();
          final inputKey = ValueKey(
            flow == 'receipt' ? 'receipt-merchant' : 'merchant',
          );
          Finder submit;
          if (flow == 'add') {
            await reveal(t, find.text('Добавить расход'));
            await t.tap(find.text('Добавить расход'));
            await t.pumpAndSettle();
            await t.enterText(find.byKey(inputKey), 'Synthetic shop');
            await t.tap(find.byType(DropdownButtonFormField<String>));
            await t.pumpAndSettle();
            await t.tap(find.text('Одежда').last);
            await t.pumpAndSettle();
            await t.enterText(find.byKey(const ValueKey('total')), '12,50');
            submit = find.widgetWithText(ElevatedButton, 'Добавить');
          } else if (flow == 'receipt') {
            await t.tap(find.text('Расходы').last);
            await t.pumpAndSettle();
            await reveal(t, find.text('Продолжить'));
            await t.tap(find.text('Продолжить'));
            await t.pumpAndSettle();
            await t.enterText(find.byKey(inputKey), 'Synthetic shop');
            submit = find.widgetWithText(ElevatedButton, 'Подтвердить');
          } else {
            await t.tap(find.text('Ассистент').last);
            await t.pumpAndSettle();
            await t.enterText(find.byType(TextField), 'Earlier question');
            await t.tap(find.byTooltip('Отправить'));
            await t.pumpAndSettle();
            expect(warmupPosts, 1);
            expect(find.text('Earlier answer'), findsOneWidget);
            await t.enterText(find.byType(TextField), 'Synthetic question');
            submit = find.byTooltip('Отправить');
          }
          final original = t.state(
            find.byType(
              flow == 'add'
                  ? AddExpenseScreen
                  : flow == 'receipt'
                  ? ReceiptReviewScreen
                  : AssistantScreen,
            ),
          );
          await reveal(t, submit);
          await t.tap(submit);
          await t.pumpAndSettle();
          expect(posts, 1);
          expect(deletes, 0);
          expect(finished, false);
          if (mode == 'refresh-401') {
            expect(store.token, isNull);
            expect(find.byType(ExpensesScreen), findsNothing);
            return;
          }
          expect(store.token, 'token');
          if ([
            'other-403',
            'refresh-network',
            'refresh-503',
            'already-selected',
          ].contains(mode)) {
            expect(find.byType(CurrencySelectionScreen), findsNothing);
            expect(puts, 0);
            if (mode == 'other-403') {
              expect(meCalls, 1);
              expect(find.text('Сервер вернул HTTP 403.'), findsOneWidget);
            }
            if (mode == 'already-selected') {
              expect(
                find.text('Основная валюта уже выбрана. Повторите действие.'),
                findsOneWidget,
              );
            }
          } else {
            expect(find.byType(CurrencySelectionScreen), findsOneWidget);
            expect(
              t
                  .widget<CurrencySelectionScreen>(
                    find.byType(CurrencySelectionScreen),
                  )
                  .mandatory,
              true,
            );
            // System back cannot dismiss the mandatory picker or the underlying form.
            await t.binding.handlePopRoute();
            await t.pumpAndSettle();
            expect(find.byType(CurrencySelectionScreen), findsOneWidget);
            expect(posts, 1);
            await choose(t, 'GBP');
            await confirm(t);
            if (mode == 'put-401') {
              expect(store.token, isNull);
              expect(find.byType(ExpensesScreen), findsNothing);
              expect(posts, 1);
              return;
            }
            if (mode == 'put-failure') {
              expect(find.byType(CurrencySelectionScreen), findsOneWidget);
              expect(posts, 1);
              expect(deletes, 0);
              expect(store.token, 'token');
              await confirm(t);
            }
            expect(find.byType(CurrencySelectionScreen), findsNothing);
            expect(
              t
                  .widget<ExpensesScreen>(
                    find.byType(ExpensesScreen, skipOffstage: false),
                  )
                  .user!
                  .primaryCurrency,
              'GBP',
            );
          }
          expect(posts, 1);
          expect(deletes, 0);
          expect(store.token, 'token');
          expect(
            t.state(
              find.byType(
                flow == 'add'
                    ? AddExpenseScreen
                    : flow == 'receipt'
                    ? ReceiptReviewScreen
                    : AssistantScreen,
              ),
            ),
            same(original),
          );
          if (flow == 'assistant') {
            expect(
              t.widget<TextField>(find.byType(TextField)).controller!.text,
              mode == 'other-403' ? '' : 'Synthetic question',
            );
            expect(find.text('Earlier question'), findsOneWidget);
            expect(find.text('Earlier answer'), findsOneWidget);
            expect(warmupPosts, 1);
            expect(
              find.widgetWithText(SelectableText, 'Synthetic question'),
              mode == 'other-403' ? findsOneWidget : findsNothing,
            ); // input and conversation history are checked separately
          } else {
            expect(
              t.widget<TextField>(find.byKey(inputKey)).controller!.text,
              'Synthetic shop',
            );
            expect(
              t
                  .widget<TextField>(
                    find.byKey(
                      ValueKey(flow == 'receipt' ? 'receipt-total' : 'total'),
                    ),
                  )
                  .controller!
                  .text,
              flow == 'receipt' ? '12.50' : '12,50',
            );
            if (flow == 'receipt') {
              expect(
                t
                    .widget<ReceiptReviewScreen>(
                      find.byType(ReceiptReviewScreen),
                    )
                    .initialPending!
                    .pendingReceiptId,
                'opaque',
              );
            }
          }
          if (selected) {
            await reveal(t, submit);
            await t.tap(submit);
            await t.pumpAndSettle();
            expect(posts, 2);
            expect(bodies.last, bodies.first);
            expect(deletes, 0);
            expect(finished, true);
            if (flow == 'assistant') {
              expect(
                find.widgetWithText(SelectableText, 'Synthetic question'),
                findsOneWidget,
              );
              expect(
                find.widgetWithText(
                  SelectableText,
                  fixture()['answer'] as String,
                ),
                findsOneWidget,
              );
              expect(
                t.widget<TextField>(find.byType(TextField)).controller!.text,
                isEmpty,
              );
              expect(
                find.widgetWithText(SelectableText, 'Earlier question'),
                findsOneWidget,
              );
              expect(
                find.widgetWithText(SelectableText, 'Earlier answer'),
                findsOneWidget,
              );
            }
          }
          expect(t.takeException(), isNull);
        },
        variant: TargetPlatformVariant({TargetPlatform.linux}),
      );
    }
  }
  for (final order in ['optional-save', 'recovery-first', 'optional-cancel']) {
    testWidgets('currency navigation serialized: $order', (t) async {
      final store = MemoryStore('token');
      final postGate = Completer<http.Response>();
      final refreshGate = Completer<http.Response>();
      var meCalls = 0, puts = 0, posts = 0, selected = false;
      final client = api((r) async {
        if (r.url.path == '/categories') return jsonResponse([]);
        if (r.url.path == '/auth/me') {
          meCalls++;
          if (meCalls == 1) {
            return jsonResponse(account(currency: 'EUR', allowed: true));
          }
          if (order == 'recovery-first') return refreshGate.future;
          return jsonResponse(account(currency: selected ? 'GBP' : null));
        }
        if (r.url.path == '/account/currency') {
          puts++;
          expect(r.method, 'PUT');
          selected = true;
          return jsonResponse(account(currency: 'GBP'));
        }
        if (r.url.path == '/assistant/expenses') {
          posts++;
          return postGate.future;
        }
        if (r.url.path == '/expenses' || r.url.path == '/receipts/pending') {
          return jsonResponse([]);
        }
        fail('Unexpected request ${r.method} ${r.url.path}');
      });
      addTearDown(client.close);
      await t.pumpWidget(
        MaterialApp(
          home: LoginScreen(client: client, tokenStore: store),
        ),
      );
      await t.pumpAndSettle();
      await t.tap(find.text('Ассистент').last);
      await t.pumpAndSettle();
      final session = t.widget<ExpensesScreen>(find.byType(ExpensesScreen));
      final pickers = find.byType(CurrencySelectionScreen, skipOffstage: false);
      await t.enterText(find.byType(TextField), 'Synthetic question');
      await t.tap(find.byTooltip('Отправить'));
      await t.pump();
      expect(posts, 1);
      Future<void>? optional;
      if (order != 'recovery-first') {
        optional = session.onChangeCurrency!();
        // Double optional action joins the same navigation future.
        final second = session.onChangeCurrency!();
        expect(identical(optional, second), true);
        await t.pumpAndSettle();
        expect(pickers, findsOneWidget);
        expect(t.widget<CurrencySelectionScreen>(pickers).mandatory, false);
      }
      postGate.complete(jsonResponse(gateBody, 403));
      // Do not advance a pending HTTP timeout via an indeterminate spinner.
      await t.pump();
      await t.pump(const Duration(milliseconds: 50));
      if (order == 'recovery-first') {
        expect(meCalls, 2);
        // Optional action during the authoritative refresh is a no-op, not queued.
        await session.onChangeCurrency!();
        await t.pump();
        expect(pickers, findsNothing);
        refreshGate.complete(jsonResponse(account()));
        await t.pumpAndSettle();
        expect(pickers, findsOneWidget);
        expect(t.widget<CurrencySelectionScreen>(pickers).mandatory, true);
        await session.onChangeCurrency!();
        await t.pumpAndSettle();
        expect(pickers, findsOneWidget);
      } else {
        expect(
          meCalls,
          1,
          reason:
              'Recovery must wait for optional navigation before refreshing',
        );
        expect(pickers, findsOneWidget);
        expect(puts, 0);
        if (order == 'optional-save') {
          await choose(t, 'GBP');
          await reveal(t, find.text('Подтвердить валюту'));
          await t.tap(find.text('Подтвердить валюту'));
        } else {
          await t.pageBack();
        }
        // Check each transition frame, including offstage routes, for stacked pickers.
        for (var frame = 0; frame < 12; frame++) {
          await t.pump(const Duration(milliseconds: 50));
          expect(pickers.evaluate().length, lessThanOrEqualTo(1));
        }
        await t.pumpAndSettle();
        await optional;
        expect(
          meCalls,
          2,
          reason: 'Fresh authoritative account after optional completion',
        );
        if (order == 'optional-save') {
          expect(pickers, findsNothing);
          expect(puts, 1);
          expect(
            find.text('Основная валюта уже выбрана. Повторите действие.'),
            findsOneWidget,
          );
        } else {
          expect(pickers, findsOneWidget);
          expect(puts, 0);
          expect(t.widget<CurrencySelectionScreen>(pickers).mandatory, true);
        }
      }
      if (order != 'optional-save') {
        await choose(t, 'GBP');
        await confirm(t);
        expect(puts, 1);
      }
      await t.pumpAndSettle();
      expect(pickers, findsNothing);
      expect(posts, 1);
      expect(meCalls, 2);
      expect(store.token, 'token');
      expect(
        t
            .widget<ExpensesScreen>(find.byType(ExpensesScreen))
            .user!
            .primaryCurrency,
        'GBP',
      );
      expect(
        t.widget<TextField>(find.byType(TextField)).controller!.text,
        'Synthetic question',
      );
      expect(
        find.widgetWithText(SelectableText, 'Synthetic question'),
        findsNothing,
      );
      // Neither active-recovery optional action is replayed after completion.
      await t.pump(const Duration(seconds: 1));
      expect(pickers, findsNothing);
      // Completed guards do not prevent a later explicit optional navigation.
      final later = t
          .widget<ExpensesScreen>(find.byType(ExpensesScreen))
          .onChangeCurrency!();
      await t.pumpAndSettle();
      expect(pickers, findsOneWidget);
      expect(t.widget<CurrencySelectionScreen>(pickers).mandatory, false);
      await t.pageBack();
      await t.pumpAndSettle();
      await later;
      expect(pickers, findsNothing);
      expect(puts, 1);
      expect(posts, 1);
      expect(t.takeException(), isNull);
    }, variant: TargetPlatformVariant({TargetPlatform.linux}));
  }
  testWidgets(
    'currency recovery removes only current provisional identical question',
    (t) async {
      var sends = 0, recoveries = 0;
      await t.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: AssistantScreen(
              send: (_) async {
                sends++;
                if (sends == 2) {
                  throw const CurrencySelectionRequiredException();
                }
                return ExpenseAssistantResponse.fromJson({
                  ...fixture(),
                  'answer': 'Answer $sends',
                });
              },
              onUnauthorized: () async =>
                  fail('Currency gate must not log out'),
              onCurrencyRequired: () async {
                recoveries++;
                return 'Валюта сохранена. Повторите действие.';
              },
            ),
          ),
        ),
      );
      Future<void> sendSameQuestion() async {
        await t.enterText(find.byType(TextField), 'Same question');
        await t.tap(find.byTooltip('Отправить'));
        await t.pumpAndSettle();
      }

      final conversation = find.widgetWithText(SelectableText, 'Same question');
      await sendSameQuestion();
      expect(conversation, findsOneWidget);
      expect(find.widgetWithText(SelectableText, 'Answer 1'), findsOneWidget);
      await sendSameQuestion();
      expect(sends, 2);
      expect(recoveries, 1);
      expect(
        conversation,
        findsOneWidget,
        reason:
            'Earlier identical question survives; only failed tail is removed',
      );
      expect(
        t.widget<TextField>(find.byType(TextField)).controller!.text,
        'Same question',
      );
      expect(find.widgetWithText(SelectableText, 'Answer 1'), findsOneWidget);
      await t.tap(find.byTooltip('Отправить'));
      await t.pumpAndSettle();
      expect(sends, 3);
      expect(recoveries, 1);
      expect(
        conversation,
        findsNWidgets(2),
        reason: 'One earlier question and one explicitly retried question',
      );
      expect(find.widgetWithText(SelectableText, 'Answer 1'), findsOneWidget);
      expect(find.widgetWithText(SelectableText, 'Answer 3'), findsOneWidget);
      expect(
        t.widget<TextField>(find.byType(TextField)).controller!.text,
        isEmpty,
      );
    },
  );
}
