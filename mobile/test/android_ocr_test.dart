import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:image_picker/image_picker.dart';
import 'package:docagent_mobile/receipts/mobile_ocr.dart';
import 'package:docagent_mobile/receipts/receipt_image_service.dart';
import 'package:docagent_mobile/screens/receipt_review_screen.dart';

import 'add_expense_test.dart' show api, Store;
import 'package:docagent_mobile/screens/login_screen.dart';
import 'mobile_ocr_test.dart' show payload;
import 'receipt_flow_test.dart' show jpeg, snapshot;

void main() {
  const channel = MethodChannel('qinndy/receipt_ocr');
  tearDown(() {
    debugDefaultTargetPlatformOverride = null;
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(channel, null);
  });
  test('Android and iOS local path availability', () {
    expect(MobileReceiptOcr.available, true);
    debugDefaultTargetPlatformOverride = TargetPlatform.iOS;
    expect(MobileReceiptOcr.available, true);
  });
  for (final source in [ImageSource.camera, ImageSource.gallery]) {
    testWidgets('$source local OCR sends neutral DTO to prepare-ocr', (
      t,
    ) async {
      var calls = 0;
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(channel, (call) async {
            expect(call.method, 'recognize');
            expect(call.arguments, jpeg);
            return payload()
              ..['engine'] = 'ml-kit'
              ..['platform'] = 'android';
          });
      final client = api((request) async {
        calls++;
        expect(request.url.path, '/receipts/prepare-ocr');
        expect(request.headers['authorization'], 'Bearer token');
        expect(latin1.decode(request.bodyBytes), contains('ml-kit'));
        return http.Response(jsonEncode(snapshot(date: '2026-10-01')), 201);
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
                return XFile('photo.jpg');
              },
              compress: (_) async => jpeg,
              recover: () async => null,
            ),
          ),
        ),
      );
      await t.tap(
        find.text(source == ImageSource.camera ? 'Камера' : 'Галерея'),
      );
      await t.pumpAndSettle();
      expect(calls, 1);
      expect(find.text('Проверьте чек'), findsOneWidget);
    });
  }
  testWidgets('OCR failure stays on receipt chooser and retry succeeds', (
    t,
  ) async {
    var attempts = 0, uploads = 0;
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(channel, (_) async {
          if (++attempts == 1) {
            throw PlatformException(
              code: 'OCR_FAILED',
              message: 'private details',
            );
          }
          return payload()
            ..['engine'] = 'ml-kit'
            ..['platform'] = 'android';
        });
    final client = api((_) async {
      uploads++;
      return http.Response(jsonEncode(snapshot()), 201);
    });
    addTearDown(client.close);
    await t.pumpWidget(
      MaterialApp(
        home: ReceiptReviewScreen(
          client: client,
          token: 'token',
          categories: const [],
          imageService: ReceiptImageService(
            pick: (_) async => XFile('photo.jpg'),
            compress: (_) async => jpeg,
            recover: () async => null,
          ),
        ),
      ),
    );
    await t.tap(find.text('Камера'));
    await t.pumpAndSettle();
    expect(uploads, 0);
    expect(find.byType(ReceiptReviewScreen), findsOneWidget);
    expect(find.textContaining('Не удалось распознать чек'), findsOneWidget);
    expect(find.textContaining('private details'), findsNothing);
    await t.tap(find.text('Галерея'));
    await t.pumpAndSettle();
    expect(uploads, 1);
    expect(find.text('Проверьте чек'), findsOneWidget);
  });
  test('lost picker result is normalized for same local OCR path', () async {
    final service = ReceiptImageService(
      recover: () async => XFile('recovered.jpg'),
      compress: (_) async => jpeg,
    );
    expect((await service.recoverLostImage())!.bytes, jpeg);
  });
  testWidgets('recovered camera image resumes preview without picking again', (
    t,
  ) async {
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(
          channel,
          (_) async => payload()
            ..['engine'] = 'ml-kit'
            ..['platform'] = 'android',
        );
    final client = api((r) async {
      expect(r.url.path, '/receipts/prepare-ocr');
      return http.Response(jsonEncode(snapshot()), 201);
    });
    addTearDown(client.close);
    await t.pumpWidget(
      MaterialApp(
        home: ReceiptReviewScreen(
          client: client,
          token: 'token',
          categories: const [],
          recoveredImage: JpegReceiptImage(jpeg, 'recovered.jpg'),
          imageService: ReceiptImageService(
            pick: (_) async => throw StateError('must not pick'),
          ),
        ),
      ),
    );
    await t.pumpAndSettle();
    expect(find.text('Проверьте чек'), findsOneWidget);
  });
  testWidgets('empty OCR leaves chooser and never uploads', (t) async {
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger.setMockMethodCallHandler(channel, (_) async => {
      'engine':'ml-kit','platform':'android','raw_text':'','lines':[]
    });
    var uploads=0;
    final client=api((_) async {uploads++;throw StateError('must not upload');});addTearDown(client.close);
    await t.pumpWidget(MaterialApp(home:ReceiptReviewScreen(client:client,token:'token',categories:const [],
      imageService:ReceiptImageService(pick:(_) async=>XFile('photo.jpg'),compress:(_) async=>jpeg,recover:() async=>null))));
    await t.tap(find.text('Галерея'));await t.pumpAndSettle();
    expect(uploads,0);expect(find.byType(ReceiptReviewScreen),findsOneWidget);
    expect(find.textContaining('Не удалось распознать чек'),findsOneWidget);
  });
  testWidgets('cold start recovers lost camera result into receipt flow', (t) async {
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger.setMockMethodCallHandler(channel, (_) async=>payload()..['engine']='ml-kit'..['platform']='android');
    var uploads=0;
    final client=api((r) async {
      if(r.url.path=='/auth/me')return http.Response('{"id":1,"email":"test@example.test","name":"Test","primary_currency":"EUR","currency_selection_required":false,"currency_change_allowed":false}',200);
      if(r.url.path=='/categories')return http.Response('[]',200);
      if(r.url.path=='/expenses'||r.url.path=='/receipts/pending')return http.Response('[]',200);
      expect(r.url.path,'/receipts/prepare-ocr');uploads++;
      return http.Response(jsonEncode(snapshot(date:'2026-10-01')),201);
    });addTearDown(client.close);
    final service=ReceiptImageService(recover:() async=>XFile('recovered.jpg'),compress:(_) async=>jpeg);
    await t.pumpWidget(MaterialApp(home:LoginScreen(client:client,tokenStore:Store(),imageService:service)));
    await t.pumpAndSettle();
    expect(uploads,1);expect(find.byType(ReceiptReviewScreen),findsOneWidget);
    expect(find.text('Проверьте чек'),findsOneWidget);
  });

}
