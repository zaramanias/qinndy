import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:docagent_mobile/account/currencies.dart';
import 'package:docagent_mobile/api/api_client.dart';
import 'package:docagent_mobile/screens/currency_selection_screen.dart';
import 'package:docagent_mobile/screens/expenses_screen.dart';
import 'package:docagent_mobile/screens/login_screen.dart';
import 'package:docagent_mobile/widgets/home_dashboard.dart';

import 'auth_test.dart' show MemoryStore, api;

Map<String, dynamic> account({
  String? currency,
  bool allowed = false,
  bool? required,
}) => {
  'id': 1,
  'email': 'synthetic@example.test',
  'name': 'Synthetic',
  'primary_currency': currency,
  'currency_selection_required': required ?? (currency == null),
  'currency_change_allowed': allowed,
};
http.Response response(Map<String, dynamic> data) =>
    http.Response(jsonEncode(data), 200);

Future<void> choose(WidgetTester t, String code) async {
  await t.ensureVisible(find.byType(DropdownButtonFormField<String>));
  await t.tap(find.byType(DropdownButtonFormField<String>));
  await t.pumpAndSettle();
  final option = find.text(currencyLabel(code)).last;
  await t.ensureVisible(option);
  await t.tap(option);
  await t.pumpAndSettle();
}

Future<void> confirm(WidgetTester t) async {
  await t.ensureVisible(find.text('Подтвердить валюту'));
  await t.tap(find.text('Подтвердить валюту'));
  await t.pumpAndSettle();
}

void main() {
  test('account DTO parses nullable/missing fields without bypassing gate', () {
    final user = CurrentUser.fromJson(account());
    expect(user.primaryCurrency, isNull);
    expect(user.needsCurrencySelection, isTrue);
    expect(user.currencyChangeAllowed, isFalse);
    final old = CurrentUser.fromJson({'id': 1, 'email': 'a@example.test'});
    expect(old.needsCurrencySelection, isTrue);
    expect(old.currencyChangeAllowed, isFalse);
    expect(
      CurrentUser.fromJson(account(currency: 'EUR')).needsCurrencySelection,
      isFalse,
    );
    expect(
      CurrentUser.fromJson(account(required: false)).needsCurrencySelection,
      isTrue,
    );
    expect(
      CurrentUser.fromJson(account(currency: 'EUR', required: true))
          .needsCurrencySelection,
      isTrue,
    );
    for (final invalid in [
      {'primary_currency': 3},
      {'primary_currency': ''},
      {'primary_currency': 'eur'},
      {'primary_currency': 'ZZZ'},
      {'primary_currency': 'ABC'},
      {'currency_selection_required': 'false'},
      {'currency_selection_required': null},
      {'currency_change_allowed': 1},
      {'currency_change_allowed': null},
    ]) {
      expect(
        () => CurrentUser.fromJson({...account(), ...invalid}),
        throwsA(isA<ResponseException>()),
      );
    }
  });

  test('display options match exact beta whitelist', () {
    expect(
      currencyNames.keys.toSet(),
      'EUR USD GBP CHF PLN SEK NOK DKK ISK CZK HUF RON ALL BAM MKD RSD MDL UAH BYN RUB TRY GEL AMD AZN'
          .split(' ')
          .toSet(),
    );
    for (final entry in currencyNames.entries) {
      expect(
        CurrentUser.fromJson(account(currency: entry.key)).primaryCurrency,
        entry.key,
      );
      expect(entry.value, isNotEmpty);
      expect(currencyLabel(entry.key), contains(entry.key));
    }
  });

  test(
    'currency PUT uses auth and only currency; account DTO from response',
    () async {
      final client = api((r) async {
        expect(r.method, 'PUT');
        expect(r.url.path, '/account/currency');
        expect(r.headers['authorization'], 'Bearer synthetic-token');
        expect(r.headers['content-type'], contains('application/json'));
        expect(jsonDecode(r.body), {'currency': 'GBP'});
        return response(account(currency: 'GBP', allowed: true));
      });
      addTearDown(client.close);
      final user = await client.setAccountCurrency('synthetic-token', 'GBP');
      expect(user.primaryCurrency, 'GBP');
      expect(user.currencyChangeAllowed, isTrue);
    },
  );

  for (final restore in [false, true]) {
    testWidgets(
      '${restore ? 'restored session' : 'login'} without currency must onboard, including legacy user',
      (t) async {
        var expenseCalls = 0;
        final client = api((r) async {
          if (r.url.path == '/auth/login') {
            return http.Response(
              '{"access_token":"token","token_type":"bearer","expires_in":86400}',
              200,
            );
          }
          if (r.url.path == '/auth/me') {
            return response(account(allowed: false));
          }
          expenseCalls++;
          return http.Response('[]', 200);
        });
        addTearDown(client.close);
        await t.pumpWidget(
          MaterialApp(
            onGenerateRoute: (_) => MaterialPageRoute<void>(
              builder: (_) => const Scaffold(body: Text('Outside auth')),
            ),
            onGenerateInitialRoutes: (_) => [
              MaterialPageRoute<void>(
                builder: (_) => const Scaffold(body: Text('Outside auth')),
              ),
              MaterialPageRoute<void>(
                builder: (_) => LoginScreen(
                  client: client,
                  tokenStore: MemoryStore(restore ? 'token' : null),
                ),
              ),
            ],
          ),
        );
        await t.pumpAndSettle();
        if (!restore) {
          await t.enterText(
            find.byType(TextField).at(0),
            'synthetic@example.test',
          );
          await t.enterText(find.byType(TextField).at(1), 'synthetic-password');
          await t.tap(find.text('Войти'));
          await t.pumpAndSettle();
        }
        expect(find.byType(CurrencySelectionScreen), findsOneWidget);
        expect(find.byType(ExpensesScreen), findsNothing);
        expect(expenseCalls, 0);
        final button = t.widget<ElevatedButton>(find.byType(ElevatedButton));
        expect(button.onPressed, isNull);
        await t.binding.handlePopRoute();
        await t.pumpAndSettle();
        expect(find.byType(CurrencySelectionScreen), findsOneWidget);
        await choose(t, 'EUR');
        expect(
          t.widget<ElevatedButton>(find.byType(ElevatedButton)).onPressed,
          isNotNull,
        );
      },
    );
  }

  testWidgets(
    'server failure stays on picker; retry success updates account and opens main',
    (t) async {
      var puts = 0;
      final client = api((r) async {
        if (r.url.path == '/auth/me') return response(account());
        if (r.method == 'PUT') {
          puts++;
          return puts == 1
              ? http.Response('{"detail":"not shown"}', 503)
              : response(account(currency: 'EUR'));
        }
        return http.Response('[]', 200);
      });
      addTearDown(client.close);
      await t.pumpWidget(
        MaterialApp(
          home: LoginScreen(client: client, tokenStore: MemoryStore('token')),
        ),
      );
      await t.pumpAndSettle();
      await choose(t, 'EUR');
      await confirm(t);
      expect(find.byType(CurrencySelectionScreen), findsOneWidget);
      expect(find.text('Ошибка сервера. Попробуйте снова.'), findsOneWidget);
      await confirm(t);
      expect(puts, 2);
      expect(find.byType(CurrencySelectionScreen), findsNothing);
      expect(find.byType(ExpensesScreen), findsOneWidget);
      await t.tap(find.byType(CircleAvatar));
      await t.pumpAndSettle();
      expect(find.text('Основная валюта'), findsOneWidget);
      expect(find.text(currencyLabel('EUR')), findsOneWidget);
      expect(find.text('Изменить валюту'), findsNothing);
    },
  );

  for (final failure in [
    'network',
    'null response',
    'required response',
    'foreign account',
    'conflict',
  ]) {
    testWidgets('$failure cannot bypass gate', (t) async {
      var calls = 0;
      final client = api((r) async {
        if (r.url.path == '/auth/me') return response(account());
        calls++;
        if (failure == 'network') throw http.ClientException('offline');
        if (failure == 'conflict') return http.Response('{}', 409);
        return response(
          failure == 'null response'
              ? account()
              : {
                  ...account(
                    currency: 'EUR',
                    required: failure == 'required response',
                  ),
                  if (failure == 'foreign account') 'id': 2,
                },
        );
      });
      addTearDown(client.close);
      await t.pumpWidget(
        MaterialApp(
          home: LoginScreen(client: client, tokenStore: MemoryStore('token')),
        ),
      );
      await t.pumpAndSettle();
      await choose(t, 'EUR');
      await confirm(t);
      expect(calls, 1);
      expect(find.byType(CurrencySelectionScreen), findsOneWidget);
      expect(find.byType(ExpensesScreen), findsNothing);
    });
  }

  testWidgets('double submit creates one request and shows progress', (
    t,
  ) async {
    var calls = 0;
    final result = Completer<http.Response>();
    final client = api((r) async {
      if (r.url.path == '/auth/me') return response(account());
      if (r.method == 'PUT') {
        calls++;
        return result.future;
      }
      return http.Response('[]', 200);
    });
    addTearDown(client.close);
    await t.pumpWidget(
      MaterialApp(
        home: LoginScreen(client: client, tokenStore: MemoryStore('token')),
      ),
    );
    await t.pumpAndSettle();
    await choose(t, 'EUR');
    await t.ensureVisible(find.text('Подтвердить валюту'));
    final submit = t
        .widget<ElevatedButton>(find.byType(ElevatedButton))
        .onPressed!;
    submit();
    submit();
    await t.pump();
    expect(calls, 1);
    expect(find.byType(LinearProgressIndicator), findsOneWidget);
    expect(
      t.widget<ElevatedButton>(find.byType(ElevatedButton)).onPressed,
      isNull,
    );
    result.complete(response(account(currency: 'EUR')));
    await t.pumpAndSettle();
    expect(find.byType(ExpensesScreen), findsOneWidget);
  });

  for (final allowed in [false, true]) {
    testWidgets(
      'saved account on second device bypasses picker; profile editable=$allowed',
      (t) async {
        final client = api((r) async {
          if (r.url.path == '/auth/me') {
            return response(account(currency: 'EUR', allowed: allowed));
          }
          if (r.method == 'PUT') {
            return response(account(currency: 'GBP', allowed: false));
          }
          return http.Response('[]', 200);
        });
        addTearDown(client.close);
        await t.pumpWidget(
          MaterialApp(
            home: LoginScreen(
              client: client,
              tokenStore: MemoryStore('other-device-token'),
            ),
          ),
        );
        await t.pumpAndSettle();
        expect(find.byType(ExpensesScreen), findsOneWidget);
        expect(find.byType(CurrencySelectionScreen), findsNothing);
        await t.tap(find.byType(CircleAvatar));
        await t.pumpAndSettle();
        expect(find.text(currencyLabel('EUR')), findsOneWidget);
        expect(
          find.text('Изменить валюту'),
          allowed ? findsOneWidget : findsNothing,
        );
        if (allowed) {
          await t.tap(find.text('Изменить валюту'));
          await t.pumpAndSettle();
          expect(find.byType(CurrencySelectionScreen), findsOneWidget);
          await choose(t, 'GBP');
          await confirm(t);
          expect(find.byType(CurrencySelectionScreen), findsNothing);
          await t.tap(find.byType(CircleAvatar));
          await t.pumpAndSettle();
          expect(find.text(currencyLabel('GBP')), findsOneWidget);
          expect(find.text('Изменить валюту'), findsNothing);
        }
      },
    );
  }

  testWidgets('mandatory picker fits narrow screen with enlarged text', (
    t,
  ) async {
    t.view.physicalSize = const Size(320, 568);
    t.view.devicePixelRatio = 1;
    addTearDown(t.view.resetPhysicalSize);
    addTearDown(t.view.resetDevicePixelRatio);
    final client = api((_) async => response(account()));
    addTearDown(client.close);
    await t.pumpWidget(
      MaterialApp(
        builder: (context, child) => MediaQuery(
          data: MediaQuery.of(context)
              .copyWith(textScaler: const TextScaler.linear(1.3)),
          child: child!,
        ),
        home: LoginScreen(client: client, tokenStore: MemoryStore('token')),
      ),
    );
    await t.pumpAndSettle();
    await choose(t, 'EUR');
    await t.ensureVisible(find.text('Подтвердить валюту'));
    expect(
      t.widget<ElevatedButton>(find.byType(ElevatedButton)).onPressed,
      isNotNull,
    );
    expect(t.takeException(), isNull);
  });

  testWidgets('individual legacy expense never borrows account currency', (
    t,
  ) async {
    final legacy = Expense.fromJson({
      'id': 1,
      'date': '2030-01-01',
      'merchant': 'Synthetic',
      'category': 'other',
      'total': 3,
      'filename': '',
      'currency': null,
    });
    await t.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: HomeExpenseRow(expense: legacy, label: 'Other', onTap: () {}),
        ),
      ),
    );
    expect(find.text('3,00 —'), findsOneWidget);
    expect(find.textContaining('EUR'), findsNothing);
    expect(find.textContaining('€'), findsNothing);
    await t.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: HomeExpenseRow(
            expense: const Expense(
              2,
              '2030-01-01',
              'Synthetic',
              'other',
              3,
              '',
              currency: 'GBP',
            ),
            label: 'Other',
            onTap: () {},
          ),
        ),
      ),
    );
    expect(find.text('3,00 GBP'), findsOneWidget);
  });
}
