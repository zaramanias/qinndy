import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:docagent_mobile/api/api_client.dart';
import 'package:docagent_mobile/config/api_config.dart';
import 'package:docagent_mobile/screens/health_screen.dart';

void main() {
  testWidgets('success and retry', (tester) async {
    var calls = 0;
    final client = ApiClient(
      config: const ApiConfig(baseUrl: 'https://example.test'),
      client: MockClient((_) async {
        calls++;
        return http.Response('{"status":"ok"}', 200);
      }),
    );
    addTearDown(client.close);
    await tester.pumpWidget(MaterialApp(home: HealthScreen(client: client)));
    expect(find.text('Проверяем сервер...'), findsOneWidget);
    await tester.pumpAndSettle();
    expect(find.text('Сервер доступен'), findsOneWidget);
    expect(calls, 1);
    await tester.tap(find.text('Проверить снова'));
    await tester.pumpAndSettle();
    expect(calls, 2);
  });
  testWidgets('missing configuration', (tester) async {
    final client = ApiClient(
      config: const ApiConfig(baseUrl: ''),
      client: MockClient((_) async => throw StateError('Must not request')),
    );
    addTearDown(client.close);
    await tester.pumpWidget(MaterialApp(home: HealthScreen(client: client)));
    await tester.pumpAndSettle();
    expect(find.textContaining('Ошибка конфигурации:'), findsOneWidget);
    expect(find.textContaining('API_BASE_URL'), findsOneWidget);
  });
}
