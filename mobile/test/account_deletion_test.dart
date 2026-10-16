import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:docagent_mobile/api/api_client.dart';
import 'package:docagent_mobile/config/api_config.dart';
import 'package:docagent_mobile/screens/login_screen.dart';

import 'auth_test.dart' show MemoryStore;

void main() {
  test('delete current account uses Bearer DELETE no IDs or body and strict response', () async {
    final client = ApiClient(
      config: const ApiConfig(baseUrl: 'https://example.test'),
      client: MockClient((r) async {
        expect(r.method, 'DELETE');
        expect(r.url.path, '/auth/account');
        expect(r.url.query, '');
        expect(r.headers['authorization'], 'Bearer token');
        expect(r.body, '');
        return http.Response(
          '{"status":"ok","account_deleted":true,"cleanup_pending":false}',
          200,
        );
      }),
    );
    addTearDown(client.close);
    expect(await client.deleteAccount('token'), false);
  });

  test('malformed account-deletion success is not accepted', () async {
    final client = ApiClient(
      config: const ApiConfig(baseUrl: 'https://example.test'),
      client: MockClient((_) async => http.Response('{"status":"ok"}', 200)),
    );
    addTearDown(client.close);
    expect(client.deleteAccount('token'), throwsA(isA<ResponseException>()));
  });

  for (final action in [
    'cancel',
    'success',
    'failure',
    'lost-response',
    'cleanup-pending',
  ]) {
    testWidgets(
      'account deletion $action preserves correct session/navigation',
      (t) async {
        final store = MemoryStore('token');
        var deletes = 0;
        var deleted = false;
        final client = ApiClient(
          config: const ApiConfig(baseUrl: 'https://example.test'),
          client: MockClient((r) async {
            if (r.url.path == '/auth/account') {
              deletes++;
              if (action == 'failure') {
                return http.Response('{"detail":"private /path"}', 503);
              }
              if (action == 'lost-response') {
                return http.Response(
                  '{"detail":"Invalid or expired authentication"}',
                  401,
                );
              }
              deleted = true;
              return http.Response(
                jsonEncode({
                  'status': 'ok',
                  'account_deleted': true,
                  'cleanup_pending': action == 'cleanup-pending',
                }),
                200,
              );
            }
            if (r.url.path == '/auth/me') {
              return http.Response(
                '{"id":1,"email":"a@example.com","name":"Alice","primary_currency":"EUR","currency_selection_required":false,"currency_change_allowed":false}',
                200,
              );
            }
            if (r.url.path == '/expenses') {
              return http.Response(
                '[{"id":12,"merchant":"PrivateStore","category":"home","total":10.0,"date":"2026-10-11"}]',
                200,
              );
            }
            if (r.url.path == '/receipts/pending') {
              return http.Response('[]', 200);
            }
            return http.Response('{}', 200);
          }),
        );
        addTearDown(client.close);
        await t.pumpWidget(
          MaterialApp(
            home: LoginScreen(client: client, tokenStore: store),
          ),
        );
        await t.pumpAndSettle();
        await t.tap(find.byType(CircleAvatar));
        await t.pumpAndSettle();
        await t.tap(find.text('Удалить аккаунт'));
        await t.pumpAndSettle();
        expect(find.text('Удалить аккаунт?'), findsOneWidget);
        expect(find.textContaining('все расходы и чеки'), findsOneWidget);
        if (action == 'cancel') {
          await t.tap(find.text('Отмена'));
          await t.pumpAndSettle();
          expect(deletes, 0);
          expect(store.token, 'token');
          expect(deleted, false);
          return;
        }
        await t.tap(find.text('Удалить навсегда'));
        await t.pumpAndSettle();
        expect(deletes, 1);
        if (action == 'failure') {
          expect(store.token, 'token');
          expect(find.byType(CircleAvatar), findsOneWidget);
          expect(find.textContaining('Ошибка сервера'), findsWidgets);
          expect(find.textContaining('private /path'), findsNothing);
          // Retry action remains reachable.
          await t.tap(find.byType(CircleAvatar));
          await t.pumpAndSettle();
          expect(find.text('Удалить аккаунт'), findsOneWidget);
        } else {
          expect(store.token, isNull);
          expect(find.text('Войти'), findsOneWidget);
          expect(find.byType(CircleAvatar), findsNothing);
          expect(find.text('Alice'), findsNothing);
          expect(find.textContaining('PrivateStore'), findsNothing);
          expect(await t.binding.handlePopRoute(), false);
          await t.pumpAndSettle();
          expect(find.text('Войти'), findsOneWidget);
          if (action == 'cleanup-pending') {
            expect(
              find.textContaining('Удаление файлов завершается'),
              findsOneWidget,
            );
          }
        }
      },
    );
  }
  testWidgets(
    'lost delete response keeps token until next auth/me invalidates session',
    (t) async {
      final store = MemoryStore('token');
      var deleted = false;
      final client = ApiClient(
        config: const ApiConfig(baseUrl: 'https://example.test'),
        client: MockClient((r) async {
          if (r.url.path == '/auth/account') {
            deleted = true;
            throw http.ClientException('lost response');
          }
          if (r.url.path == '/auth/me') {
            return deleted
                ? http.Response('{}', 401)
                : http.Response(
                    '{"id":1,"email":"a@example.com","name":"Alice","primary_currency":"EUR","currency_selection_required":false,"currency_change_allowed":false}',
                    200,
                  );
          }
          return http.Response('[]', 200);
        }),
      );
      addTearDown(client.close);
      await t.pumpWidget(
        MaterialApp(
          home: LoginScreen(client: client, tokenStore: store),
        ),
      );
      await t.pumpAndSettle();
      await t.tap(find.byType(CircleAvatar));
      await t.pumpAndSettle();
      await t.tap(find.text('Удалить аккаунт'));
      await t.pumpAndSettle();
      await t.tap(find.text('Удалить навсегда'));
      await t.pumpAndSettle();
      expect(deleted, true);
      expect(store.token, 'token');
      await t.pumpWidget(
        MaterialApp(
          home: LoginScreen(
            key: const ValueKey('restored'),
            client: client,
            tokenStore: store,
          ),
        ),
      );
      await t.pumpAndSettle();
      expect(store.token, isNull);
      expect(find.text('Войти'), findsOneWidget);
      expect(find.byType(CircleAvatar), findsNothing);
    },
  );
}
