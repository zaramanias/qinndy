import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';

import 'receipt_image_service.dart';

/// Neutral JSON contract; source order, text and normalized rectangles preserved.
class MobileOcrResult {
  final String _json;
  MobileOcrResult.fromJson(Map<String, dynamic> value)
    : _json = jsonEncode(value) {
    final lines = value['lines'];
    if (value['raw_text'] is! String ||
        lines is! List ||
        lines.isEmpty ||
        lines.length > 1000 ||
        utf8.encode(_json).length > 512 * 1024) {
      throw const ReceiptImageException(
        'Некорректный результат распознавания.',
      );
    }
    for (var i = 0; i < lines.length; i++) {
      if (lines[i] is! Map ||
          lines[i]['order'] != i ||
          lines[i]['text'] is! String ||
          lines[i]['bounding_box'] is! Map) {
        throw const ReceiptImageException('Некорректный порядок строк OCR.');
      }
    }
  }
  Map<String, dynamic> toJson() => jsonDecode(_json) as Map<String, dynamic>;
  String encode() => _json;
}

class MobileReceiptOcr {
  static const _channel = MethodChannel('qinndy/receipt_ocr');
  static bool get available =>
      !kIsWeb &&
      (defaultTargetPlatform == TargetPlatform.iOS ||
          defaultTargetPlatform == TargetPlatform.android);
  Future<MobileOcrResult> recognize(Uint8List bytes) async {
    try {
      final result = await _channel
          .invokeMapMethod<String, dynamic>('recognize', bytes)
          .timeout(const Duration(seconds: 45));
      if (result == null) throw const ReceiptImageException();
      return MobileOcrResult.fromJson(result);
    } catch (error) {
      if (kDebugMode) {
        debugPrint(
          'receipt_ocr_failure type=${error.runtimeType}'
          '${error is PlatformException ? " code=${error.code}" : ""}',
        );
      }
      throw const ReceiptImageException(
        'Не удалось распознать чек на устройстве. Выберите другое фото.',
      );
    }
  }
}
