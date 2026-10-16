import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

Future<void> reveal(WidgetTester t, Finder target) async {
  if (target.evaluate().isEmpty) {
    await t.scrollUntilVisible(
      target,
      250,
      scrollable: find.byType(Scrollable).last,
      maxScrolls: 25,
    );
  }
  await t.ensureVisible(target);
  await t.pumpAndSettle();
}
