import 'package:flutter/foundation.dart';

import 'ui_helpers.dart';

import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:image_picker/image_picker.dart';
import 'package:docagent_mobile/api/api_client.dart';
import 'package:docagent_mobile/receipts/receipt_image_service.dart';
import 'package:docagent_mobile/screens/login_screen.dart';
import 'package:docagent_mobile/screens/receipt_review_screen.dart';

import 'add_expense_test.dart' show api, Store;

final jpeg = Uint8List.fromList([255, 216, 255, 224, 0, 2, 255, 217]);
Map<String, dynamic> snapshot({String? date}) => {
  'pending_receipt_id': 'opaque',
  'analysis': {
    'receipt': {
      'merchant': 'Shop',
      'category': 'clothing',
      'total': 12.5,
      'date': date,
    },
    'context': {'language': 'es', 'country': 'ES'},
    'merchant_lookup_status': null,
    'merchant_sources': ['https://source.test'],
  },
};

void _legacyWidgets(String name, Future<void> Function(WidgetTester) body) {
  testWidgets(
    name,
    body,
    variant: TargetPlatformVariant({TargetPlatform.linux}),
  );
}

void main() {
  test(
    'HEIC conversion boundary produces JPEG and generated filename',
    () async {
      final service = ReceiptImageService(
        compress: (file) async {
          expect(file.path, 'picked.HEIC');
          return jpeg;
        },
      );
      final image = await service.normalize(XFile('picked.HEIC'));
      expect(image.filename, matches(r'^receipt_[0-9]+\.jpg$'));
      expect(image.bytes, jpeg);
      expect(image.bytes.take(3), [255, 216, 255]);
    },
  );
  for (final mode in ['throws', 'null', 'not-jpeg']) {
    test('conversion $mode is safe', () async {
      final service = ReceiptImageService(
        compress: (_) async {
          if (mode == 'throws') throw Exception('private path');
          return mode == 'null' ? null : Uint8List.fromList([1, 2, 3, 4]);
        },
      );
      await expectLater(
        service.normalize(XFile('picked.heif')),
        throwsA(isA<ReceiptImageException>()),
      );
    });
  }
  test('prepare multipart and snapshot including null date', () async {
    final client = api((r) async {
      expect(r.method, 'POST');
      expect(r.url.path, '/receipts/prepare');
      expect(r.headers['authorization'], 'Bearer token');
      final body = latin1.decode(r.bodyBytes);
      expect(body, contains('name="file"; filename="receipt_1.jpg"'));
      expect(body, contains('content-type: image/jpeg'));
      expect(body, contains(latin1.decode(jpeg)));
      return http.Response(jsonEncode(snapshot()), 201);
    });
    addTearDown(client.close);
    final result = await client.prepareReceipt('token', jpeg, 'receipt_1.jpg');
    expect(result.pendingReceiptId, 'opaque');
    expect(result.analysis.receipt.date, isNull);
    expect(result.analysis.context.country, 'ES');
    expect(result.analysis.merchantSources, ['https://source.test']);
  });
  for (final code in [400, 401, 409, 413, 415, 422, 500, 201]) {
    test('prepare status $code', () async {
      final client = api((_) async => http.Response('{}', code));
      addTearDown(client.close);
      await expectLater(
        client.prepareReceipt('token', jpeg, 'receipt.jpg'),
        throwsA(
          code == 401
              ? isA<AuthException>()
              : code == 500
              ? isA<ServerException>()
              : code == 201
              ? isA<ResponseException>()
              : isA<ReceiptUploadException>().having(
                  (e) => e.statusCode,
                  'status',
                  code,
                ),
        ),
      );
    });
  }
  for (final code in [200, 404, 401]) {
    test('cancel status $code', () async {
      final client = api((r) async {
        expect(r.method, 'DELETE');
        expect(r.url.path, '/receipts/pending/opaque');
        expect(r.headers['authorization'], 'Bearer token');
        return http.Response('{"status":"ok"}', code);
      });
      addTearDown(client.close);
      if (code == 401) {
        await expectLater(
          client.cancelPendingReceipt('token', 'opaque'),
          throwsA(isA<AuthException>()),
        );
      } else {
        await client.cancelPendingReceipt('token', 'opaque');
      }
    });
  }
  for (final mode in [
    'cancel',
    'back',
    '404',
    'cancel-network',
    'cancel-500',
    'cancel-401',
    'prepare-401',
    'prepare-network',
    'camera',
    'picker-cancel',
    'conversion-error',
  ]) {
    _legacyWidgets('receipt UI $mode', (t) async {
      final store = Store();
      var converted = false, uploads = 0, deletes = 0;
      final conversion = Completer<Uint8List?>();
      final service = ReceiptImageService(
        pick: (source) async {
          expect(
            source,
            mode == 'camera' ? ImageSource.camera : ImageSource.gallery,
          );
          return mode == 'picker-cancel' ? null : XFile('picked.heic');
        },
        compress: (_) async {
          final bytes = await conversion.future;
          converted = true;
          return bytes;
        },
      );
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
            '[{"id":"clothing","labels":{"ru":"Одежда"}}]',
            200,
            headers: {'content-type': 'application/json; charset=utf-8'},
          );
        }
        if (r.url.path == '/expenses') return http.Response('[]', 200);
        if (r.method == 'POST') {
          uploads++;
          expect(converted, true);
          if (mode == 'prepare-network') throw http.ClientException('offline');
          return http.Response(
            jsonEncode(snapshot(date: mode == 'camera' ? '2026-09-23' : null)),
            mode == 'prepare-401' ? 401 : 201,
          );
        }
        deletes++;
        if (mode == 'cancel-network') throw http.ClientException('offline');
        return http.Response(
          '{"status":"ok"}',
          mode == '404'
              ? 404
              : mode == 'cancel-401'
              ? 401
              : mode == 'cancel-500'
              ? 500
              : 200,
        );
      });
      addTearDown(client.close);
      await t.pumpWidget(
        MaterialApp(
          home: LoginScreen(
            client: client,
            tokenStore: store,
            imageService: service,
          ),
        ),
      );
      await t.pumpAndSettle();
      await reveal(t, find.text('Добавить чек'));
      await t.tap(find.text('Добавить чек'));
      await t.pumpAndSettle();
      expect(find.text('Камера'), findsOneWidget);
      expect(find.text('Галерея'), findsOneWidget);
      await t.tap(find.text(mode == 'camera' ? 'Камера' : 'Галерея'));
      await t.pumpAndSettle();
      if (mode == 'picker-cancel') {
        expect(uploads, 0);
        expect(find.text('Проверьте чек'), findsNothing);
        return;
      }
      expect(find.text('Подготавливаем JPEG...'), findsOneWidget);
      expect(
        t
            .widget<ElevatedButton>(
              find.widgetWithText(ElevatedButton, 'Галерея'),
            )
            .onPressed,
        isNull,
      );
      if (mode == 'conversion-error') {
        conversion.completeError(Exception('private'));
      } else {
        conversion.complete(jpeg);
      }
      await t.pumpAndSettle();
      if (mode == 'prepare-401') {
        expect(store.token, isNull);
        expect(find.text('Войти'), findsOneWidget);
        return;
      }
      if (mode == 'prepare-network' || mode == 'conversion-error') {
        expect(store.token, 'token');
        expect(find.byType(ReceiptReviewScreen), findsOneWidget);
        expect(find.text('Проверьте чек'), findsNothing);
        expect(uploads, mode == 'conversion-error' ? 0 : 1);
        return;
      }
      expect(uploads, 1);
      expect(find.text('Проверьте чек'), findsOneWidget);
      expect(find.text('Shop'), findsOneWidget);
      expect(find.text('Одежда'), findsOneWidget);
      expect(find.text('12.50'), findsOneWidget);
      expect(
        find.text(
          mode == 'camera' ? 'Дата: 2026-09-23' : 'Дата: Не определена',
        ),
        findsOneWidget,
      );
      expect(find.text('https://source.test'), findsNothing);
      if (mode == 'back') {
        await t.binding.handlePopRoute();
      } else {
        await reveal(t, find.text('Отменить'));
        await t.tap(find.text('Отменить'));
      }
      await t.pumpAndSettle();
      expect(deletes, 1);
      if (mode == 'cancel-network' || mode == 'cancel-500') {
        expect(find.byType(ReceiptReviewScreen), findsOneWidget);
        expect(store.token, 'token');
      } else if (mode == 'cancel-401') {
        expect(store.token, isNull);
        expect(find.text('Войти'), findsOneWidget);
      } else {
        expect(find.byType(ReceiptReviewScreen), findsNothing);
        expect(find.text('Расходы'), findsWidgets);
      }
    });
  }
}
