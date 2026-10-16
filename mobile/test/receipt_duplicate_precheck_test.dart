import 'dart:async';
import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:image_picker/image_picker.dart';
import 'package:docagent_mobile/receipts/receipt_image_service.dart';
import 'package:docagent_mobile/receipts/receipt_models.dart';
import 'package:docagent_mobile/screens/receipt_review_screen.dart';

import 'add_expense_test.dart' show api;
import 'mobile_ocr_test.dart' show payload;
import 'receipt_flow_test.dart' show jpeg, snapshot;

void main() {
  const channel = MethodChannel('qinndy/receipt_ocr');
  tearDown(() {
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(channel, null);
  });
  for (final source in [ImageSource.camera, ImageSource.gallery]) {
    for (final dismissWithBack in [false, true]) {
      testWidgets(
        '$source exact no review frame cleanup ${dismissWithBack ? 'back' : 'OK'}',
        (t) async {
          TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
              .setMockMethodCallHandler(
                channel,
                (_) async => payload()
                  ..['engine'] = 'ml-kit'
                  ..['platform'] = 'android',
              );
          final gate = Completer<http.Response>();
          var deletes = 0, prepares = 0;
          final client = api((request) async {
            expect(request.headers['authorization'], 'Bearer token');
            if (request.method == 'DELETE') {
              deletes++;
              expect(request.url.path, '/receipts/pending/opaque');
              return http.Response('{"status":"ok"}', 200);
            }
            expect(request.url.path, '/receipts/prepare-ocr');
            prepares++;
            return gate.future;
          });
          addTearDown(client.close);
          await t.pumpWidget(
            MaterialApp(
              home: ReceiptReviewScreen(
                client: client,
                token: 'token',
                categories: const [],
                imageService: ReceiptImageService(
                  pick: (s) async {
                    expect(s, source);
                    return XFile('receipt.jpg');
                  },
                  compress: (_) async => jpeg,
                  recover: () async => null,
                ),
              ),
            ),
          );
          var observing = true;
          final reviewFrames = <bool>[];
          void record(Duration _) {
            if (!observing) return;
            reviewFrames.add(find.text('Проверьте чек').evaluate().isNotEmpty);
            t.binding.addPostFrameCallback(record);
          }

          t.binding.addPostFrameCallback(record);
          addTearDown(() {
            observing = false;
          });
          await t.tap(
            find.text(source == ImageSource.camera ? 'Камера' : 'Галерея'),
          );
          await t.pump();
          await t.pump();
          expect(find.text('Распознаём чек на устройстве...'), findsOneWidget);
          final result = snapshot(date: '2026-10-01')
            ..['duplicate_status'] = 'exact_duplicate'
            ..['duplicate_reason'] = 'corroborated_same_transaction_time';
          gate.complete(http.Response(jsonEncode(result), 201));
          await t.pumpAndSettle();
          expect(find.text('Проверьте чек'), findsNothing);
          expect(find.text('Этот чек уже добавлен'), findsOneWidget);
          expect(find.text('Всё равно добавить'), findsNothing);
          expect(find.widgetWithText(ElevatedButton, 'ОК'), findsOneWidget);
          expect(deletes, 0);
          await t.pump();
          await t.pump();
          expect(find.byType(Dialog), findsOneWidget);
          if (dismissWithBack) {
            await t.binding.handlePopRoute();
          } else {
            await t.tap(find.text('ОК'));
          }
          await t.pumpAndSettle();
          expect(deletes, 1);
          expect(prepares, 1);
          expect(find.byType(Dialog), findsNothing);
          expect(find.text('Добавить чек'), findsOneWidget);
          expect(find.text('Подтвердить'), findsNothing);
          expect(
            t
                .widget<ElevatedButton>(
                  find.widgetWithText(ElevatedButton, 'Камера'),
                )
                .onPressed,
            isNotNull,
          );
          expect(reviewFrames, isNotEmpty);
          expect(reviewFrames.any((frame) => frame), isFalse);
          observing = false;
        },
      );
    }
  }
  for (final failCleanup in [false, true]) {
    testWidgets('restored exact pending once, cleanup retry=$failCleanup', (
      t,
    ) async {
      var deletes = 0;
      final client = api((r) async {
        expect(r.method, 'DELETE');
        deletes++;
        return http.Response(
          failCleanup && deletes == 1 ? '{}' : '{"status":"ok"}',
          failCleanup && deletes == 1 ? 500 : 200,
        );
      });
      addTearDown(client.close);
      final data = snapshot(date: '2026-10-01')
        ..['duplicate_status'] = 'exact_duplicate';
      await t.pumpWidget(
        MaterialApp(
          home: ReceiptReviewScreen(
            initialPending: PreparedReceipt.fromJson(data),
            client: client,
            token: 'token',
            categories: const [],
            imageService: ReceiptImageService(recover: () async => null),
          ),
        ),
      );
      expect(find.text('Проверьте чек'), findsNothing);
      await t.pumpAndSettle();
      expect(find.byType(Dialog), findsOneWidget);
      await t.pump();
      expect(find.byType(Dialog), findsOneWidget);
      await t.tap(find.text('ОК'));
      await t.pumpAndSettle();
      if (failCleanup) {
        expect(find.text('Повторить очистку'), findsOneWidget);
        expect(
          t
              .widget<ElevatedButton>(
                find.widgetWithText(ElevatedButton, 'Камера'),
              )
              .onPressed,
          isNull,
        );
        await t.tap(find.text('Повторить очистку'));
        await t.pumpAndSettle();
      }
      expect(deletes, failCleanup ? 2 : 1);
      expect(find.text('Добавить чек'), findsOneWidget);
      expect(find.text('Проверьте чек'), findsNothing);
      expect(
        t
            .widget<ElevatedButton>(
              find.widgetWithText(ElevatedButton, 'Камера'),
            )
            .onPressed,
        isNotNull,
      );
      await t.pump();
      expect(find.byType(Dialog), findsNothing);
    });
  }
}
