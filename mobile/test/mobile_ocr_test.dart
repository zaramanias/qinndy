import 'dart:convert';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:docagent_mobile/receipts/mobile_ocr.dart';
import 'package:docagent_mobile/api/api_client.dart';
import 'package:docagent_mobile/config/api_config.dart';

Map<String, dynamic> payload() => {
  'engine': 'apple-vision',
  'platform': 'ios',
  'raw_text': 'TOTAL 21,98',
  'lines': [
    {
      'order': 0,
      'text': 'TOTAL 21,98',
      'confidence': 0.9,
      'tokens': [],
      'bounding_box': {'x': 0.1, 'y': 0.5, 'width': 0.8, 'height': 0.03},
    },
  ],
};
void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  test('DTO preserves raw text order geometry and snapshot', () {
    final p = payload();
    final d = MobileOcrResult.fromJson(p);
    p['raw_text'] = 'changed';
    expect(d.toJson()['raw_text'], 'TOTAL 21,98');
    expect(d.toJson()['lines'][0]['order'], 0);
    expect(d.toJson()['lines'][0]['bounding_box']['y'], 0.5);
    expect(jsonDecode(d.encode()), d.toJson());
  });
  test('DTO bounds and order', () {
    final p = payload();
    p['lines'][0]['order'] = 4;
    expect(() => MobileOcrResult.fromJson(p), throwsException);
    p['lines'][0]['order'] = 0;
    p['raw_text'] = 'x' * 600000;
    expect(() => MobileOcrResult.fromJson(p), throwsException);
  });
  test('native channel bytes and result', () async {
    const ch = MethodChannel('qinndy/receipt_ocr');
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(ch, (c) async {
          expect(c.method, 'recognize');
          expect(c.arguments, isA<Uint8List>());
          return payload();
        });
    addTearDown(
      () => TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(ch, null),
    );
    expect(
      (await MobileReceiptOcr().recognize(Uint8List.fromList([255, 216, 255])))
          .toJson(),
      payload(),
    );
  });
  test('OCR multipart Bearer and preview mapping', () async {
    final c = ApiClient(
      config: const ApiConfig(baseUrl: 'https://example.test'),
      client: MockClient((r) async {
        expect(r.url.path, '/receipts/prepare-ocr');
        expect(r.headers['Authorization'], 'Bearer test-token');
        expect(latin1.decode(r.bodyBytes), contains('name="ocr"'));
        expect(latin1.decode(r.bodyBytes), contains('apple-vision'));
        return http.Response(
          jsonEncode({
            'pending_receipt_id': 'opaque',
            'analysis': {
              'receipt': {
                'merchant': 'El Corte Inglés',
                'category': 'home',
                'total': 21.98,
                'date': '2026-10-01',
              },
              'context': {'language': 'es', 'country': 'ES'},
              'merchant_lookup_status': null,
              'merchant_sources': [],
            },
          }),
          201,
        );
      }),
    );
    addTearDown(c.close);
    final r = await c.prepareReceipt(
      'test-token',
      Uint8List.fromList([255, 216, 255, 1]),
      'receipt.jpg',
      ocr: MobileOcrResult.fromJson(payload()),
    );
    expect(r.analysis.receipt.category, 'home');
    expect(r.analysis.receipt.total, 21.98);
  });
}
