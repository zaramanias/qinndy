import 'ui_helpers.dart';

import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:docagent_mobile/api/api_client.dart';
import 'package:docagent_mobile/screens/login_screen.dart';
import 'package:docagent_mobile/screens/edit_expense_screen.dart';

import 'add_expense_test.dart' show api, Store, expense;

final png = base64Decode(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aZ1cAAAAASUVORK5CYII=',
);
void main() {
  for (final type in ['image/jpeg', 'image/png', 'image/webp']) {
    test('image API $type', () async {
      final client = api((r) async {
        expect(r.url.path, '/expenses/1/receipt');
        expect(r.method, 'GET');
        expect(r.headers['authorization'], 'Bearer token');
        return http.Response.bytes(png, 200, headers: {'content-type': type});
      });
      addTearDown(client.close);
      final result = await client.getExpenseReceipt('token', 1);
      expect(result.bytes, png);
      expect(result.contentType, type);
    });
  }
  for (final mode in ['empty', 'unsupported', '401', '404', '500', 'network']) {
    test('image API error $mode', () async {
      final client = api((_) async {
        if (mode == 'network') throw http.ClientException('offline');
        return http.Response.bytes(
          mode == 'empty' ? [] : png,
          int.tryParse(mode) ?? 200,
          headers: {
            'content-type': mode == 'unsupported' ? 'text/html' : 'image/png',
          },
        );
      });
      addTearDown(client.close);
      await expectLater(
        client.getExpenseReceipt('token', 1),
        throwsA(
          mode == '401'
              ? isA<AuthException>()
              : mode == '404'
              ? isA<ReceiptImageNotFoundException>()
              : mode == '500'
              ? isA<ServerException>()
              : mode == 'network'
              ? isA<NetworkException>()
              : isA<ResponseException>(),
        ),
      );
    });
  }
  for (final mode in ['ok', '404', '401', 'network', '500']) {
    testWidgets('lazy image $mode', (t) async {
      final store = Store();
      var requests = 0;
      final gate = Completer<http.Response>();
      final writes = <http.Request>[];
      final client = api((r) async {
        if (r.url.path == '/receipts/pending') {
          return http.Response('[]', 200);
        }
        if (r.url.path == '/auth/me') {
          return http.Response(
            '{"id":1,"email":"a@example.com","name":"Alice","primary_currency":"EUR","currency_selection_required":false,"currency_change_allowed":false}',
            200,
          );
        }
        if (r.url.path == '/categories') return http.Response('[]', 200);
        if (r.url.path.endsWith('/receipt')) {
          requests++;
          return requests == 1
              ? gate.future
              : http.Response.bytes(
                  png,
                  200,
                  headers: {'content-type': 'image/png'},
                );
        }
        if (r.method == 'PATCH') {
          writes.add(r);
          return http.Response(jsonEncode(expense(jsonDecode(r.body))), 200);
        }
        return http.Response(
          jsonEncode([
            expense({
              'merchant': 'Shop',
              'category': 'clothing',
              'total': 12.5,
              'date': '2026-09-24',
            }),
          ]),
          200,
        );
      });
      addTearDown(client.close);
      await t.pumpWidget(
        MaterialApp(
          home: LoginScreen(client: client, tokenStore: store),
        ),
      );
      await t.pumpAndSettle();
      await t.tap(find.text('Расходы').last);
      await t.pumpAndSettle();
      await reveal(t, find.text('Shop'));
      await t.tap(find.text('Shop'));
      await t.pumpAndSettle();
      expect(requests, 0);
      await t.ensureVisible(find.text('Показать чек'));
      await t.tap(find.text('Показать чек'));
      await t.pump();
      expect(requests, 1);
      expect(find.text('Загружаем изображение чека...'), findsOneWidget);
      expect(
        t
            .widget<TextButton>(find.widgetWithText(TextButton, 'Показать чек'))
            .onPressed,
        isNull,
      );
      expect(
        t
            .widget<ElevatedButton>(
              find.widgetWithText(ElevatedButton, 'Сохранить'),
            )
            .onPressed,
        isNotNull,
      );
      if (mode == 'network') {
        gate.completeError(http.ClientException('offline'));
      } else {
        gate.complete(
          http.Response.bytes(
            png,
            int.tryParse(mode) ?? 200,
            headers: {'content-type': 'image/png'},
          ),
        );
      }
      await t.pumpAndSettle();
      if (mode == '401') {
        expect(store.token, isNull);
        expect(find.text('Войти'), findsOneWidget);
        return;
      }
      expect(store.token, 'token');
      expect(find.byType(EditExpenseScreen), findsOneWidget);
      expect(
        t
            .widget<TextField>(find.byKey(const ValueKey('merchant')))
            .controller!
            .text,
        'Shop',
      );
      if (mode == '404') {
        expect(find.text('Изображение чека недоступно.'), findsOneWidget);
      } else {
        if (mode == 'network' || mode == '500') {
          expect(
            find.text('Не удалось загрузить изображение чека.'),
            findsOneWidget,
          );
          await t.ensureVisible(find.text('Повторить'));
          await reveal(t, find.text('Повторить'));
          await t.tap(find.text('Повторить'));
          await t.pumpAndSettle();
          expect(requests, 2);
        }
        expect(find.byType(Image), findsOneWidget);
        expect(t.widget<Image>(find.byType(Image)).image, isA<MemoryImage>());
        expect(t.widget<Image>(find.byType(Image)).fit, BoxFit.contain);
        expect(find.byType(SingleChildScrollView), findsWidgets);
        final count = requests;
        await t.ensureVisible(find.text('Скрыть чек'));
        await t.tap(find.text('Скрыть чек'));
        await t.pumpAndSettle();
        expect(find.byType(Image), findsNothing);
        await t.tap(find.text('Показать чек'));
        await t.pumpAndSettle();
        expect(requests, count);
      }
      await t.ensureVisible(find.text('Сохранить'));
      await t.tap(find.text('Сохранить'));
      await t.pumpAndSettle();
      expect(writes.length, 1);
      expect(jsonDecode(writes.single.body), {
        'merchant': 'Shop',
        'category': 'clothing',
        'total': 12.5,
        'date': '2026-09-24',
      });
    });
  }
}
