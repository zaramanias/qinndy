import 'dart:io';
import 'dart:typed_data';

import 'package:flutter/foundation.dart'
    show kIsWeb, defaultTargetPlatform, TargetPlatform;
import 'package:flutter_image_compress/flutter_image_compress.dart';
import 'package:image_picker/image_picker.dart';

class ReceiptImageException implements Exception {
  final String message;
  const ReceiptImageException([
    this.message =
        'Не удалось преобразовать изображение в JPEG. Выберите другое фото.',
  ]);
}

class JpegReceiptImage {
  final Uint8List bytes;
  final String filename;
  const JpegReceiptImage(this.bytes, this.filename);
}

class ReceiptImageService {
  final Future<XFile?> Function(ImageSource) _pick;
  final Future<Uint8List?> Function(XFile) _compress;
  final Future<XFile?> Function() _recover;
  ReceiptImageService({
    Future<XFile?> Function(ImageSource)? pick,
    Future<Uint8List?> Function(XFile)? compress,
    Future<XFile?> Function()? recover,
  }) : _pick = pick ?? _nativePick,
       _compress = compress ?? _nativeCompress,
       _recover = recover ?? _nativeRecover;

  static Future<XFile?> _nativeRecover() async {
    if (kIsWeb || defaultTargetPlatform != TargetPlatform.android) return null;
    final data = await ImagePicker().retrieveLostData();
    if (data.exception != null) {
      throw const ReceiptImageException(
        'Не удалось восстановить фото. Выберите его ещё раз.',
      );
    }
    return data.files?.isNotEmpty == true ? data.files!.first : null;
  }

  Future<JpegReceiptImage?> recoverLostImage() async {
    try {
      final image = await _recover();
      return image == null ? null : await normalize(image);
    } catch (_) {
      throw const ReceiptImageException(
        'Не удалось восстановить фото. Выберите его ещё раз.',
      );
    }
  }

  static Future<XFile?> _nativePick(ImageSource source) =>
      ImagePicker().pickImage(source: source, requestFullMetadata: false);

  static Future<Uint8List?> _nativeCompress(XFile image) async {
    if (kIsWeb) {
      // Browser picks are blobs, not native filesystem paths.
      return FlutterImageCompress.compressWithList(
        await image.readAsBytes(),
        format: CompressFormat.jpeg,
        quality: 90,
        minWidth: 100000,
        minHeight: 100000,
        keepExif: false,
      );
    }
    return FlutterImageCompress.compressWithFile(
      image.path,
      format: CompressFormat.jpeg,
      quality: 90,
      // Preserve receipt resolution; the native scaler never upscales.
      minWidth: 100000,
      minHeight: 100000,
      keepExif: false,
    );
  }

  Future<JpegReceiptImage> normalize(XFile image) async {
    try {
      final bytes = await _compress(image);
      if (bytes == null ||
          bytes.length < 4 ||
          bytes[0] != 0xff ||
          bytes[1] != 0xd8 ||
          bytes[2] != 0xff) {
        throw const ReceiptImageException();
      }
      return JpegReceiptImage(
        bytes,
        'receipt_${DateTime.now().microsecondsSinceEpoch}.jpg',
      );
    } catch (_) {
      throw const ReceiptImageException();
    }
  }

  Future<JpegReceiptImage?> select(ImageSource source) async {
    XFile? image;
    try {
      image = await _pick(source);
      if (image == null) return null;
      return await normalize(image);
    } on ReceiptImageException {
      rethrow;
    } catch (_) {
      throw const ReceiptImageException(
        'Не удалось открыть камеру или галерею. Проверьте разрешения.',
      );
    } finally {
      // Mobile image_picker returns app-owned cache copies, not gallery originals.
      // Only remove those temporary copies; never remove arbitrary desktop files.
      if (!kIsWeb && image != null && (Platform.isIOS || Platform.isAndroid)) {
        final path = image.path;
        if (path.contains('/cache/') || path.contains('/tmp/')) {
          try {
            await File(path).delete();
          } on FileSystemException {
            /* Best effort cache cleanup. */
          }
        }
      }
    }
  }
}
