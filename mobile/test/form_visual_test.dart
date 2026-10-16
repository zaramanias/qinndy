import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:docagent_mobile/screens/login_screen.dart';
import 'package:docagent_mobile/screens/registration_screen.dart';
import 'package:docagent_mobile/screens/password_reset_screen.dart';
import 'package:docagent_mobile/screens/receipt_review_screen.dart';
import 'package:docagent_mobile/receipts/receipt_image_service.dart';
import 'package:docagent_mobile/widgets/form_style.dart';
import 'package:docagent_mobile/widgets/home_dashboard.dart';

import 'add_expense_test.dart' show api, Store;
import 'ui_helpers.dart';

void main() {
  for (final width in [320.0, 393.0, 430.0]) {
    testWidgets('auth and receipt layout $width', (t) async {
      t.view.physicalSize = Size(width, 852);
      t.view.devicePixelRatio = 1;
      addTearDown(t.view.reset);
      final client = api((_) async => http.Response('{}', 200));
      addTearDown(client.close);
      final store = Store()..token = null;
      for (final screen in <Widget>[
        LoginScreen(client: client, tokenStore: store),
        RegistrationScreen(client: client),
        PasswordResetScreen(client: client),
        ReceiptReviewScreen(
          client: client,
          token: 't',
          categories: const [],
          imageService: ReceiptImageService(),
        ),
      ]) {
        await t.pumpWidget(MaterialApp(home: screen));
        await t.pumpAndSettle();
        expect(find.text('Проверить сервер'), findsNothing);
        expect(t.takeException(), isNull);
        final field = find.byType(TextField);
        if (field.evaluate().isNotEmpty) {
          final theme = Theme.of(t.element(field.first));
          expect(theme.colorScheme.primary, homeGreen);
          expect(theme.inputDecorationTheme.enabledBorder, formBorder());
        } else {
          final image = t.widget<Image>(find.byType(Image));
          expect((image.image as AssetImage).assetName, 'receipt.png');
          await reveal(t, find.text('Камера'));
          expect(
            t.getRect(find.widgetWithText(ElevatedButton, 'Галерея')).top -
                t.getRect(find.widgetWithText(ElevatedButton, 'Камера')).bottom,
            12,
          );
        }
      }
    });
  }
}
