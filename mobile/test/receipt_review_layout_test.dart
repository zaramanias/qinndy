import 'package:flutter/foundation.dart';

import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:docagent_mobile/receipts/receipt_models.dart';
import 'package:docagent_mobile/receipts/receipt_image_service.dart';
import 'package:docagent_mobile/screens/receipt_review_screen.dart';
import 'package:docagent_mobile/widgets/form_style.dart';

import 'add_expense_test.dart' show api;
import 'receipt_flow_test.dart' show snapshot;
import 'ui_helpers.dart';

void _legacyWidgets(String name, Future<void> Function(WidgetTester) body) {
  testWidgets(
    name,
    body,
    variant: TargetPlatformVariant({TargetPlatform.linux}),
  );
}

void main() {
  for (final platform in [TargetPlatform.iOS, TargetPlatform.android]) {
    for (final width in [320.0, 393.0, 430.0]) {
      _legacyWidgets('review date and spacing $platform $width', (t) async {
        await t.binding.setSurfaceSize(Size(width, 900));
        addTearDown(() => t.binding.setSurfaceSize(null));
        Map<String, dynamic>? payload;
        final client = api((r) async {
          payload = jsonDecode(r.body) as Map<String, dynamic>;
          return http.Response(
            jsonEncode({
              'status': 'ok',
              'duplicate_purchase': false,
              'receipt': payload,
            }),
            200,
          );
        });
        addTearDown(client.close);
        await t.pumpWidget(
          MaterialApp(
            theme: ThemeData(platform: platform),
            home: ReceiptReviewScreen(
              client: client,
              token: 'token',
              categories: const [],
              imageService: ReceiptImageService(),
              initialPending: PreparedReceipt.fromJson(
                snapshot(date: '2026-09-23'),
              ),
            ),
          ),
        );
        await t.pumpAndSettle();
        final merchant = find.byKey(const ValueKey('receipt-merchant'));
        final category = find.byType(DropdownButtonFormField<String>);
        final total = find.byKey(const ValueKey('receipt-total'));
        final date = find.byType(FormDateControl);
        expect(
          t.getTopLeft(category).dy - t.getBottomLeft(merchant).dy,
          closeTo(12, 0.1),
        );
        expect(
          t.getTopLeft(total).dy - t.getBottomLeft(category).dy,
          closeTo(12, 0.1),
        );
        expect(
          t.getTopLeft(date).dy - t.getBottomLeft(total).dy,
          closeTo(12, 0.1),
        );
        final calendar = find.descendant(
          of: date,
          matching: find.byIcon(Icons.calendar_month_outlined),
        );
        expect(
          t.getTopLeft(calendar).dx - t.getTopLeft(date).dx,
          closeTo(14, 0.1),
        );
        expect(
          t.getTopLeft(find.text('Дата: 2026-09-23')).dx -
              t.getTopRight(calendar).dx,
          closeTo(8, 0.1),
        );
        await reveal(t, date);
        await t.tap(date);
        await t.pumpAndSettle();
        expect(find.byType(DatePickerDialog), findsOneWidget);
        await t.tap(find.text('24').last);
        await t.tap(find.text('OK'));
        await t.pumpAndSettle();
        expect(find.text('Дата: 2026-09-24'), findsOneWidget);
        await reveal(t, find.text('Подтвердить'));
        await t.tap(find.text('Подтвердить'));
        await t.pumpAndSettle();
        expect(payload?['date'], '2026-09-24');
        expect(t.takeException(), isNull);
      });
    }
  }
}
