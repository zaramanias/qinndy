import 'dart:io';

import 'package:flutter/material.dart';
import 'package:image_picker/image_picker.dart';
import 'package:path_provider/path_provider.dart';
import 'package:share_plus/share_plus.dart';

import '../receipt_training/export_service.dart';

class ReceiptTrainingExportScreen extends StatefulWidget {
  const ReceiptTrainingExportScreen({super.key});
  @override
  State<ReceiptTrainingExportScreen> createState() => _ExportState();
}

class _ExportState extends State<ReceiptTrainingExportScreen> {
  List<XFile> _photos = [];
  ReceiptTrainingExport? _batch;
  Directory? _workspace;
  bool _busy = false;
  String? _error;

  Future<void> _select() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      ReceiptTrainingExport.requireIosDebug();
      final photos = await ImagePicker().pickMultiImage(
        limit: 1000,
        requestFullMetadata: false,
      );
      if (!mounted) return;
      if (photos.isNotEmpty) {
        await _cleanup();
        setState(() {
          _photos = photos;
          _batch = null;
        });
      }
    } catch (e) {
      if (mounted) setState(() => _error = 'Selection error: ${e.runtimeType}');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _start() async {
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      ReceiptTrainingExport.requireIosDebug();
      _workspace = await Directory((await getTemporaryDirectory()).path)
          .createTemp('qinndy-training-');
      final directory = await Directory('${_workspace!.path}/bundle').create();
      _batch = ReceiptTrainingExport(directory);
      await _batch!.run(
        _photos,
        onProgress: () {
          if (mounted) setState(() {});
        },
      );
    } catch (e) {
      if (mounted) setState(() => _error = 'Batch error: ${e.runtimeType}');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _export(BuildContext buttonContext) async {
    final box = buttonContext.findRenderObject() as RenderBox;
    final origin = box.localToGlobal(Offset.zero) & box.size;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final file = await _batch!.zip();
      await SharePlus.instance.share(
        ShareParams(
          files: [XFile(file.path, mimeType: 'application/zip')],
          sharePositionOrigin: origin,
        ),
      );
    } catch (e) {
      if (mounted) setState(() => _error = 'Share error: ${e.runtimeType}');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _cleanup() async {
    final workspace = _workspace;
    _workspace = null;
    if (workspace != null && await workspace.exists()) {
      try {
        await workspace.delete(recursive: true);
      } on FileSystemException {
        /* cache cleanup */
      }
    }
  }

  @override
  void dispose() {
    _batch?.cancelRequested = true;
    _cleanup();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    ReceiptTrainingExport.requireIosDebug();
    final batch = _batch;
    final successful = batch?.items.length ?? 0;
    final failed = (batch?.outcomes.length ?? 0) - successful;
    return PopScope(
      canPop: !_busy,
      child: Scaffold(
        appBar: AppBar(title: const Text('Receipt Training Export')),
        body: ListView(
          padding: const EdgeInsets.all(16),
          children: [
            ElevatedButton(
              onPressed: _busy ? null : _select,
              child: const Text('Select receipt photos'),
            ),
            Text('Selected: ${_photos.length}'),
            ElevatedButton(
              onPressed: _busy || _photos.isEmpty || batch != null
                  ? null
                  : _start,
              child: const Text('Start Apple Vision export'),
            ),
            if (_busy && batch != null)
              Text('${batch.outcomes.length} / ${_photos.length}'),
            if (_busy && batch != null)
              TextButton(
                onPressed: () => setState(() => batch.cancelRequested = true),
                child: Text(
                  batch.cancelRequested
                      ? 'Cancel requested'
                      : 'Cancel after current item',
                ),
              ),
            Text('Successful: $successful\nFailed: $failed'),
            if (batch?.cancelRequested == true && !_busy)
              Text(
                'Cancelled. Not started: ${_photos.length - batch!.outcomes.length}',
              ),
            if (_error != null) Text(_error!),
            Builder(
              builder: (buttonContext) => ElevatedButton(
                onPressed: _busy || successful == 0
                    ? null
                    : () => _export(buttonContext),
                child: const Text('Export bundle'),
              ),
            ),
            for (final result in batch?.outcomes ?? <CaptureOutcome>[])
              Text(
                '${result.filename} ${result.error == null ? "✓" : "ERROR: ${result.error}"}',
              ),
          ],
        ),
      ),
    );
  }
}
