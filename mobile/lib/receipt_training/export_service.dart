import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:archive/archive_io.dart';
import 'package:crypto/crypto.dart';
import 'package:flutter/foundation.dart';
import 'package:image_picker/image_picker.dart';

import '../receipts/mobile_ocr.dart';
import '../receipts/receipt_image_service.dart';

String _id() => List.generate(
  16,
  (_) => Random.secure().nextInt(256),
).map((v) => v.toRadixString(16).padLeft(2, '0')).join();
String bytesSha256(List<int> bytes) => sha256.convert(bytes).toString();

class CaptureOutcome {
  final String filename;
  final String? error;
  const CaptureOutcome(this.filename, this.error);
}

/// Development orchestration only: preparation and recognition remain production APIs.
class ReceiptTrainingExport {
  final ReceiptImageService imageService;
  final Future<MobileOcrResult> Function(Uint8List) recognize;
  final String bundleId = _id();
  final String createdAt = DateTime.now().toUtc().toIso8601String();
  final Directory directory;
  final List<Map<String, dynamic>> items = [];
  final List<CaptureOutcome> outcomes = [];
  bool cancelRequested = false;
  bool _running = false;
  bool _started = false;

  ReceiptTrainingExport(
    this.directory, {
    ReceiptImageService? imageService,
    Future<MobileOcrResult> Function(Uint8List)? recognize,
  }) : imageService = imageService ?? ReceiptImageService(),
       recognize = recognize ?? MobileReceiptOcr().recognize;

  static void requireIosDebug() {
    if (!kDebugMode || kIsWeb || defaultTargetPlatform != TargetPlatform.iOS) {
      throw StateError('Receipt Training Export requires iOS debug build');
    }
  }

  Map<String, dynamic> get manifest => {
    'schema_version': 1,
    'bundle_type': 'qinndy_receipt_ocr_export',
    'bundle_id': bundleId,
    'created_at': createdAt,
    'engine': 'apple-vision',
    'platform': 'ios',
    'items': items,
  };

  Future<void> run(List<XFile> photos, {void Function()? onProgress}) async {
    requireIosDebug();
    if (_started) throw StateError('Batch already started');
    _started = true;
    _running = true;
    try {
      for (final photo in photos) {
        if (cancelRequested) break;
        final captureId = _id();
        final prefix = 'items/$captureId';
        final entry = Directory('${directory.path}/$prefix');
        try {
          final name = photo.name;
          if (name.isEmpty ||
              name.contains('/') ||
              name.contains('\\') ||
              name.contains('\u0000')) {
            throw const FormatException('Unsafe selected filename');
          }
          final dot = name.lastIndexOf('.');
          final extension = dot < 0 ? '' : name.substring(dot).toLowerCase();
          if (!{
            '.jpg',
            '.jpeg',
            '.png',
            '.heic',
            '.heif',
            '.webp',
          }.contains(extension)) {
            throw const FormatException('Unsupported selected image extension');
          }
          await entry.create(recursive: true);
          // Source is the picker export, not a claim about original camera bytes.
          final source = await photo.readAsBytes();
          final sourceHash = bytesSha256(source);
          await File('${entry.path}/source$extension')
              .writeAsBytes(source, flush: true);
          final prepared = await imageService.normalize(photo);
          final processedBytes = prepared.bytes;
          final processedHash = bytesSha256(processedBytes);
          await File('${entry.path}/processed.bin')
              .writeAsBytes(processedBytes, flush: true);
          final capturedAt = DateTime.now().toUtc().toIso8601String();
          // The same buffer is hashed, written, and handed to the production bridge.
          final ocr = await recognize(processedBytes);
          final payload = ocr.toJson();
          if (payload['engine'] != 'apple-vision' ||
              payload['platform'] != 'ios') {
            throw const FormatException('Expected apple-vision / ios result');
          }
          final ocrBytes = utf8.encode(ocr.encode());
          await File('${entry.path}/ocr.json')
              .writeAsBytes(ocrBytes, flush: true);
          items.add({
            'capture_id': captureId,
            'captured_at': capturedAt,
            'original_filename': name,
            'source_file': '$prefix/source$extension',
            'source_sha256': sourceHash,
            'processed_file': '$prefix/processed.bin',
            'processed_sha256': processedHash,
            'ocr_file': '$prefix/ocr.json',
            'ocr_payload_sha256': bytesSha256(ocrBytes),
          });
          // Publish each completed entry immediately; retain only small manifest rows.
          await File('${directory.path}/manifest.json')
              .writeAsString(jsonEncode(manifest), flush: true);
          outcomes.add(CaptureOutcome(name, null));
        } catch (error) {
          if (items.isNotEmpty && items.last['capture_id'] == captureId) {
            items.removeLast();
          }
          try {
            if (await entry.exists()) await entry.delete(recursive: true);
          } on FileSystemException { /* Failed item never enters the ZIP. */ }
          outcomes.add(
            CaptureOutcome(
              photo.name,
              error is ReceiptImageException
                  ? error.message
                  : 'Export error: ${error.runtimeType}',
            ),
          );
        }
        onProgress?.call();
      }
    } finally {
      _running = false;
    }
  }

  Future<File> zip() async {
    requireIosDebug();
    if (_running || items.isEmpty) {
      throw StateError('No completed batch to export');
    }
    await File('${directory.path}/manifest.json').writeAsString(jsonEncode(manifest), flush: true);
    final file = File(
      '${directory.parent.path}/qinndy_receipt_export_$bundleId.zip',
    );
    final encoder = ZipFileEncoder();
    encoder.create(file.path);
    try {
      await encoder.addFile(
        File('${directory.path}/manifest.json'),
        'manifest.json',
      );
      for (final item in items) {
        for (final key in ['source_file', 'processed_file', 'ocr_file']) {
          final path = item[key] as String;
          await encoder.addFile(File('${directory.path}/$path'), path);
        }
      }
    } finally {
      await encoder.close();
    }
    return file;
  }
}
