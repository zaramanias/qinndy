import 'ui_helpers.dart';

import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:image_picker/image_picker.dart';
import 'package:docagent_mobile/api/api_client.dart';
import 'package:docagent_mobile/receipts/receipt_image_service.dart';
import 'package:docagent_mobile/screens/login_screen.dart';
import 'package:docagent_mobile/screens/receipt_review_screen.dart';

import 'add_expense_test.dart' show api, Store;
import 'receipt_flow_test.dart' show jpeg, snapshot;

void _legacyWidgets(String name, Future<void> Function(WidgetTester) body) {
  testWidgets(
    name,
    body,
    variant: TargetPlatformVariant({TargetPlatform.linux}),
  );
}

void main() {
  for (final duplicate in [false, true]) {
    test('confirm contract duplicate $duplicate', () async {
      final client = api((r) async {
        expect(r.method, 'POST');
        expect(r.url.path, '/receipts/pending/opaque/confirm');
        expect(r.headers['authorization'], 'Bearer token');
        expect(jsonDecode(r.body), {
          'merchant': 'Shop',
          'category': 'clothing',
          'total': 12.5,
          'date': '2026-09-24',
        });
        return http.Response(
          jsonEncode({
            'status': 'ok',
            'duplicate_purchase': duplicate,
            'receipt': jsonDecode(r.body),
          }),
          200,
        );
      });
      addTearDown(client.close);
      final result = await client.confirmPendingReceipt(
        'token',
        'opaque',
        'Shop',
        'clothing',
        12.5,
        '2026-09-24',
      );
      expect(result.duplicatePurchase, duplicate);
      expect(result.receipt.merchant, 'Shop');
    });
  }
  for (final e in <int, Matcher>{
    401: isA<AuthException>(),
    404: isA<PendingReceiptNotFoundException>(),
    409: isA<ReceiptConfirmationConflictException>(),
    422: isA<ValidationException>(),
    500: isA<ServerException>(),
    200: isA<ResponseException>(),
  }.entries) {
    test('confirm error ${e.key}', () async {
      final client = api((_) async => http.Response('{}', e.key));
      addTearDown(client.close);
      await expectLater(
        client.confirmPendingReceipt(
          't',
          'p',
          'Shop',
          'clothing',
          12.5,
          '2026-09-24',
        ),
        throwsA(e.value),
      );
    });
  }
  for (final mode in [
    'ok',
    'duplicate',
    'duplicate-cancel',
    'duplicate-override',
    'exact-duplicate',
    'unknown',
    'null-date',
    '401',
    '404',
    '409',
    '422',
    'network',
    '500',
  ]) {
    _legacyWidgets('confirm UI $mode', (t) async {
      final store = Store();
      var gets = 0, cancels = 0;
      final bodies = <dynamic>[];
      final gate = Completer<http.Response>();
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
        if (r.url.path == '/categories') {
          return http.Response(
            mode == 'unknown'
                ? '[]'
                : '[{"id":"clothing","labels":{"ru":"Одежда"}}]',
            200,
            headers: {'content-type': 'application/json; charset=utf-8'},
          );
        }
        if (r.url.path == '/expenses') {
          gets++;
          return http.Response(
            jsonEncode(
              gets == 1
                  ? []
                  : [
                      {
                        'id': 1,
                        'merchant': 'Updated',
                        'category': 'clothing',
                        'total': 15.4,
                        'date': '2026-09-24',
                        'filename': 'receipt.jpg',
                      },
                    ],
            ),
            200,
          );
        }
        if (r.url.path == '/receipts/prepare') {
          return http.Response(
            jsonEncode(
              snapshot(date: mode == 'null-date' ? null : '2026-09-24'),
            ),
            201,
          );
        }
        if (r.method == 'DELETE') {
          cancels++;
          return http.Response('{"status":"ok"}', 200);
        }
        bodies.add(jsonDecode(r.body));
        if (bodies.length == 1) return gate.future;
        return http.Response(
          jsonEncode({
            'status': 'ok',
            'duplicate_purchase': false,
            'receipt': bodies.last,
          }),
          200,
        );
      });
      addTearDown(client.close);
      await t.pumpWidget(
        MaterialApp(
          home: LoginScreen(
            client: client,
            tokenStore: store,
            imageService: ReceiptImageService(
              pick: (_) async => XFile('a.heic'),
              compress: (_) async => jpeg,
            ),
          ),
        ),
      );
      await t.pumpAndSettle();
      await reveal(t, find.text('Добавить чек'));
      await t.tap(find.text('Добавить чек'));
      await t.pumpAndSettle();
      await t.tap(find.text('Галерея'));
      await t.pumpAndSettle();
      final merchant = find.byKey(const ValueKey('receipt-merchant'));
      final total = find.byKey(const ValueKey('receipt-total'));
      final confirm = find.widgetWithText(ElevatedButton, 'Подтвердить');
      expect(t.widget<TextField>(merchant).controller!.text, 'Shop');
      expect(t.widget<TextField>(total).controller!.text, '12.50');
      expect(
        find.text(mode == 'unknown' ? 'clothing' : 'Одежда'),
        findsOneWidget,
      );
      if (mode == 'null-date') {
        expect(t.widget<ElevatedButton>(confirm).onPressed, isNull);
        await t.tap(find.text('Дата: Не определена'));
        await t.pumpAndSettle();
        await t.tap(find.text('24').last);
        await t.tap(find.text('OK'));
        await t.pumpAndSettle();
      }
      await t.enterText(merchant, ' ');
      await reveal(t, confirm);
      await t.tap(confirm);
      await t.pumpAndSettle();
      expect(bodies, isEmpty);
      await t.enterText(merchant, ' Updated ');
      for (final value in ['0', '-1', 'NaN', 'Infinity', 'bad']) {
        await t.enterText(total, value);
        await reveal(t, confirm);
        await t.tap(confirm);
        await t.pumpAndSettle();
        expect(bodies, isEmpty);
      }
      await t.enterText(total, '15,40');
      await reveal(t, confirm);
      await t.tap(confirm);
      await t.pump();
      expect(bodies.length, 1);
      expect(t.widget<ElevatedButton>(confirm).onPressed, isNull);
      expect(
        t
            .widget<TextButton>(find.widgetWithText(TextButton, 'Отменить'))
            .onPressed,
        isNull,
      );
      expect(bodies.single['merchant'], 'Updated');
      expect(bodies.single['category'], 'clothing');
      expect(bodies.single['total'], 15.4);
      expect(bodies.single['date'], matches(r'^\d{4}-\d{2}-\d{2}$'));
      if (mode == 'network') {
        gate.completeError(http.ClientException('offline'));
      } else {
        gate.complete(
          http.Response(
            jsonEncode({
              'status': mode == 'exact-duplicate'
                  ? 'exact_duplicate'
                  : mode.startsWith('duplicate-')
                  ? 'duplicate_candidate'
                  : 'ok',
              'duplicate_purchase':
                  mode.startsWith('duplicate') || mode == 'exact-duplicate',
              if (mode == 'exact-duplicate')
                'duplicate_reason': 'same_receipt_number',
              'receipt': bodies.single,
            }),
            int.tryParse(mode) ?? 200,
          ),
        );
      }
      await t.pumpAndSettle();
      expect(cancels, 0);
      if (mode == 'exact-duplicate') {
        expect(find.text('Этот чек уже добавлен'), findsOneWidget);
        expect(find.text('Всё равно добавить'), findsNothing);
        expect(bodies.single.containsKey('confirm_duplicate'), isFalse);
        expect(bodies.length, 1);
        expect(gets, 1);
        await t.tap(find.text('ОК'));
        await t.pumpAndSettle();
        expect(bodies.length, 1);
        expect(find.text('Подтвердить'), findsNothing);
        expect(find.text('Добавить чек'), findsOneWidget);
        expect(cancels, 1);
        await t.tap(find.byType(BackButton));
        await t.pumpAndSettle();
        expect(find.byType(ReceiptReviewScreen), findsNothing);
        expect(bodies.length, 1);
        return;
      }
      if (mode.startsWith('duplicate-')) {
        expect(find.text('Похожий расход уже существует'), findsOneWidget);
        expect(bodies.single.containsKey('confirm_duplicate'), isFalse);
        expect(gets, 1);
        if (mode == 'duplicate-cancel') {
          await t.tap(find.text('Отмена'));
          await t.pumpAndSettle();
          expect(bodies.length, 1);
          expect(find.byType(ReceiptReviewScreen), findsOneWidget);
          expect(cancels, 0);
        } else {
          await t.tap(find.text('Всё равно добавить'));
          await t.pumpAndSettle();
          expect(bodies.length, 2);
          expect(bodies.last['confirm_duplicate'], true);
          expect(find.byType(ReceiptReviewScreen), findsNothing);
          expect(gets, 2);
        }
        return;
      }
      if (mode == '401') {
        expect(store.token, isNull);
        expect(find.text('Войти'), findsOneWidget);
      } else if (['404', '409', '422', 'network', '500'].contains(mode)) {
        expect(store.token, 'token');
        expect(find.byType(ReceiptReviewScreen), findsOneWidget);
        expect(t.widget<TextField>(merchant).controller!.text, ' Updated ');
        expect(bodies.length, 1);
        if (mode == '404') {
          expect(find.text('Этот чек больше недоступен.'), findsOneWidget);
          await t.tap(find.text('К расходам'));
          await t.pumpAndSettle();
          expect(cancels, 0);
        }
        if (mode == 'network') {
          await reveal(t, confirm);
          await t.tap(confirm);
          await t.pumpAndSettle();
          expect(bodies.length, 2);
          expect(bodies.first, bodies.last);
          expect(gets, 2);
          expect(cancels, 0);
        }
      } else {
        expect(find.byType(ReceiptReviewScreen), findsNothing);
        expect(gets, 2);
        expect(find.text('Updated'), findsOneWidget);
        if (mode == 'duplicate') {
          expect(
            find.text('Чек добавлен. Похожий расход уже существовал.'),
            findsOneWidget,
          );
        }
      }
    });
  }
}
