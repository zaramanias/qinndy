import 'dart:convert';
import 'dart:io';

import 'package:archive/archive.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:image_picker/image_picker.dart';
import 'package:docagent_mobile/receipt_training/export_service.dart';
import 'package:docagent_mobile/receipts/receipt_image_service.dart';
import 'package:docagent_mobile/receipts/mobile_ocr.dart';

class UnsafeNamedFile extends XFile {
  UnsafeNamedFile(super.path);
  @override
  String get name => '../bad.jpg';
}

Map<String, dynamic> dto() => {
  'engine': 'apple-vision',
  'platform': 'ios',
  'raw_text': 'TOTAL 2,00',
  'lines': [
    {
      'order': 0,
      'text': 'TOTAL 2,00',
      'confidence': .8,
      'bounding_box': {'x': .1, 'y': .1, 'width': .8, 'height': .1},
      'tokens': [
        {
          'text': 'TOTAL',
          'span': [0, 5],
          'bounding_box': {'x': .1, 'y': .1, 'width': .3, 'height': .1},
        },
      ],
    },
  ],
  'warnings': [
    {'order': 0, 'reason': 'native_range_box_unavailable'},
  ],
};
void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late Directory root;
  late Directory bundle;
  final processed = Uint8List.fromList([255, 216, 255, 0, 1]);
  setUp(() async {
    debugDefaultTargetPlatformOverride = TargetPlatform.iOS;
    root = await Directory.systemTemp.createTemp('rh5a-test-');
    bundle = await Directory('${root.path}/bundle').create();
  });
  tearDown(() async {
    debugDefaultTargetPlatformOverride = null;
    await root.delete(recursive: true);
  });
  Future<XFile> photo(
    String name, [
    String bytes = 'selected HEIC bytes',
  ]) async {
    final file = await File('${root.path}/$name').writeAsString(bytes);
    return XFile(file.path);
  }

  ReceiptImageService preparation() =>
      ReceiptImageService(compress: (_) async => processed);

  test(
    'exact buffers, DTO, hashes, timestamp and portable ZIP manifest',
    () async {
      const channel = MethodChannel('qinndy/receipt_ocr');
      var calls = 0;
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(channel, (call) async {
            expect(call.method, 'recognize');
            expect(call.arguments, processed);
            calls++;
            return dto();
          });
      addTearDown(
        () => TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
            .setMockMethodCallHandler(channel, null),
      );
      final batch = ReceiptTrainingExport(bundle, imageService: preparation());
      final source = await photo('IMG_1.HEIC');
      await batch.run([source]);
      expect(calls, 1);
      final item = batch.items.single;
      final original = await File('${bundle.path}/${item['source_file']}')
          .readAsBytes();
      final actual = await File('${bundle.path}/${item['processed_file']}')
          .readAsBytes();
      expect(original, await source.readAsBytes());
      expect(actual, processed);
      expect(item['source_sha256'], bytesSha256(original));
      expect(item['processed_sha256'], bytesSha256(actual));
      expect(item['source_sha256'], isNot(item['processed_sha256']));
      final ocrBytes = await File('${bundle.path}/${item['ocr_file']}')
          .readAsBytes();
      expect(item['ocr_payload_sha256'], bytesSha256(ocrBytes));
      expect(jsonDecode(utf8.decode(ocrBytes)), dto());
      expect(DateTime.parse(item['captured_at'] as String).isUtc, true);
      final stable = jsonEncode(batch.manifest);
      final archive = ZipDecoder().decodeBytes(
        await (await batch.zip()).readAsBytes(),
      );
      expect(archive.map((f) => f.name).toSet(), {
        'manifest.json',
        item['source_file'],
        item['processed_file'],
        item['ocr_file'],
      });
      expect(utf8.decode(archive.findFile('manifest.json')!.content), stable);
      await batch.zip();
      expect(jsonEncode(batch.manifest), stable);
      expect(item['capture_id'], isNot(startsWith('r_')));
    },
  );

  test(
    'sequential multi-item errors excluded while later OCR continues',
    () async {
      var calls = 0;
      var active = false;
      final batch = ReceiptTrainingExport(
        bundle,
        imageService: preparation(),
        recognize: (_) async {
          expect(active, false);
          active = true;
          await Future<void>.delayed(Duration.zero);
          calls++;
          active = false;
          if (calls == 2) throw const ReceiptImageException();
          return MobileOcrResult.fromJson(dto());
        },
      );
      await batch.run([
        await photo('one.jpg'),
        await photo('two.jpg'),
        await photo('three.jpg'),
      ]);
      expect(calls, 3);
      expect(batch.items.length, 2);
      expect(batch.outcomes[1].error, isNotNull);
      expect(batch.items.map((i) => i['original_filename']), [
        'one.jpg',
        'three.jpg',
      ]);
      expect(
        jsonDecode(
          await File('${bundle.path}/manifest.json').readAsString(),
        )['items'].length,
        2,
      );
    },
  );

  test('cancel finishes current item and skips next', () async {
    late ReceiptTrainingExport batch;
    batch = ReceiptTrainingExport(
      bundle,
      imageService: preparation(),
      recognize: (_) async {
        batch.cancelRequested = true;
        return MobileOcrResult.fromJson(dto());
      },
    );
    await batch.run([await photo('one.jpg'), await photo('two.jpg')]);
    expect(batch.items.length, 1);
    expect(batch.outcomes.length, 1);
    expect(await batch.zip(), isA<File>());
  });

  test('wrong engine cannot become success', () async {
    final batch = ReceiptTrainingExport(
      bundle,
      imageService: preparation(),
      recognize: (_) async => MobileOcrResult.fromJson({
        ...dto(),
        'engine': 'ml-kit',
        'platform': 'android',
      }),
    );
    await batch.run([await photo('one.jpg')]);
    expect(batch.items, isEmpty);
    expect(batch.outcomes.single.error, isNotNull);
    expect(batch.zip(), throwsStateError);
    expect(await Directory('${bundle.path}/items').list().length, 0);
  });

  test(
    'unsafe filename is rejected before preparation or recognition',
    () async {
      final file = await photo('safe.jpg');
      final batch = ReceiptTrainingExport(
        bundle,
        imageService: ReceiptImageService(
          compress: (_) async => throw StateError('must not prepare'),
        ),
        recognize: (_) async => throw StateError('must not recognize'),
      );
      await batch.run([UnsafeNamedFile(file.path)]);
      expect(batch.items, isEmpty);
      expect(batch.outcomes.single.error, contains('FormatException'));
    },
  );

  test('Android refuses capture before preparation', () async {
    debugDefaultTargetPlatformOverride = TargetPlatform.android;
    final batch = ReceiptTrainingExport(bundle, imageService: preparation());
    expect(batch.run([await photo('one.jpg')]), throwsStateError);
  });

  test('source hash known SHA-256 vector', () {
    expect(
      bytesSha256(utf8.encode('abc')),
      'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad',
    );
  });
}
