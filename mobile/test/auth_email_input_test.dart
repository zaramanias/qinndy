import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:docagent_mobile/screens/login_screen.dart';
import 'package:docagent_mobile/screens/registration_screen.dart';
import 'package:docagent_mobile/screens/password_reset_screen.dart';

import 'auth_test.dart' show api, MemoryStore;

void main() {
  for (final screen in ['login', 'registration', 'reset']) {
    testWidgets('$screen email connects keyboard and accepts input', (t) async {
      final client = api((_) async => throw StateError('No API call expected'));
      addTearDown(client.close);
      final Widget page = switch (screen) {
        'login' => LoginScreen(client: client, tokenStore: MemoryStore()),
        'registration' => RegistrationScreen(client: client),
        _ => PasswordResetScreen(client: client),
      };
      await t.pumpWidget(
        MaterialApp(
          theme: ThemeData(platform: TargetPlatform.android),
          home: page,
        ),
      );
      await t.pumpAndSettle();
      final email = find.byType(TextField).first;
      final config = t.widget<TextField>(email);
      expect(config.enabled, isTrue);
      expect(config.readOnly, isFalse);
      expect(config.canRequestFocus, isTrue);
      expect(config.keyboardType, TextInputType.emailAddress);
      expect(config.textInputAction, TextInputAction.next);
      // Test tap itself, before enterText (which can open input on its own).
      await t.tap(email);
      await t.pump();
      final editable = t.widget<EditableText>(
        find.descendant(of: email, matching: find.byType(EditableText)),
      );
      expect(editable.focusNode.hasFocus, isTrue);
      expect(t.testTextInput.hasAnyClients, isTrue);
      expect(t.testTextInput.isVisible, isTrue);
      await t.enterText(email, 'user@example.com');
      expect(config.controller!.text, 'user@example.com');
      if (screen == 'login') {
        await t.testTextInput.receiveAction(TextInputAction.next);
        await t.pump();
        final password = find.byType(TextField).at(1);
        final passwordEditable = t.widget<EditableText>(
          find.descendant(of: password, matching: find.byType(EditableText)),
        );
        expect(passwordEditable.focusNode.hasFocus, isTrue);
        await t.enterText(password, 'secret');
        expect(t.widget<TextField>(password).controller!.text, 'secret');
      }
    });
  }
}
