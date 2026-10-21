import '../receipts/mobile_ocr.dart';
import '../design/app_tokens.dart';

import 'package:flutter/material.dart';

import '../widgets/form_style.dart';

import '../widgets/soft_page.dart';

import 'package:image_picker/image_picker.dart';

import '../api/api_client.dart';
import '../config/api_config.dart';
import '../receipts/receipt_models.dart';
import '../receipts/receipt_image_service.dart';

enum ReceiptReviewResult {
  cancelled,
  unauthorized,
  confirmed,
  duplicatePurchase,
}

class ReceiptReviewScreen extends StatefulWidget {
  final PreparedReceipt? initialPending;
  final JpegReceiptImage? recoveredImage;
  final String? recoveryError;
  final ApiClient client;
  final String token;
  final List<CategoryInfo> categories;
  final ReceiptImageService imageService;
  final Future<String> Function()? onCurrencyRequired;
  const ReceiptReviewScreen({
    super.key,
    this.onCurrencyRequired,
    this.initialPending,
    this.recoveredImage,
    this.recoveryError,
    required this.client,
    required this.token,
    required this.categories,
    required this.imageService,
  });
  @override
  State<ReceiptReviewScreen> createState() => _ReceiptReviewScreenState();
}

class _ReceiptReviewScreenState extends State<ReceiptReviewScreen> {
  PreparedReceipt? _prepared;
  PreparedReceipt? _exactPending;
  final _merchant = TextEditingController();
  final _total = TextEditingController();
  String? _category;
  DateTime? _date;
  bool _unavailable = false;
  String? get _dateText => _date == null
      ? null
      : '${_date!.year.toString().padLeft(4, '0')}-${_date!.month.toString().padLeft(2, '0')}-${_date!.day.toString().padLeft(2, '0')}';
  List<CategoryInfo> get _categories => [
    ...widget.categories,
    if (_prepared != null &&
        !widget.categories.any(
          (c) => c.id == _prepared!.analysis.receipt.category,
        ))
      CategoryInfo(_prepared!.analysis.receipt.category, const {}),
  ];
  @override
  void initState() {
    super.initState();
    final pending = widget.initialPending;
    if (pending != null) {
      if (pending.duplicateStatus == 'exact_duplicate') {
        _busy = true;
        WidgetsBinding.instance.addPostFrameCallback((_) {
          if (mounted) _recoverExact(pending);
        });
      } else {
        _restore(pending);
      }
    }
    _error = widget.recoveryError;
    if (widget.recoveredImage != null) {
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted) {
          _select(ImageSource.gallery, recovered: widget.recoveredImage);
        }
      });
    }
  }

  void _restore(PreparedReceipt pending) {
    _prepared = pending;
    _merchant.text = pending.analysis.receipt.merchant;
    _total.text = pending.analysis.receipt.total.toStringAsFixed(2);
    _category = pending.analysis.receipt.category;
    _date = DateTime.tryParse(pending.analysis.receipt.date ?? '');
  }

  @override
  void dispose() {
    _merchant.dispose();
    _total.dispose();
    super.dispose();
  }

  Future<void> _pickDate() async {
    final date = await showDatePicker(
      builder: docAgentDatePicker,
      context: context,
      initialDate: _date ?? DateTime.now(),
      firstDate: DateTime(1),
      lastDate: DateTime(9999, 12, 31),
    );
    if (mounted && date != null) {
      setState(() {
        _date = date;
      });
    }
  }

  Future<void> _confirm({bool confirmDuplicate = false}) async {
    if (_busy || _canLeave || _unavailable || _prepared == null) return;
    final merchant = _merchant.text.trim();
    final total = double.tryParse(_total.text.trim().replaceAll(',', '.'));
    final date = _dateText;
    if (merchant.isEmpty ||
        total == null ||
        !total.isFinite ||
        total < 0.01 ||
        date == null ||
        _category == null ||
        _category!.trim().isEmpty) {
      setState(() {
        _error = 'Укажите магазин, категорию, дату и сумму не меньше 0.01.';
      });
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
      _progress = 'Подтверждаем чек...';
    });
    try {
      final result = await widget.client.confirmPendingReceipt(
        widget.token,
        _prepared!.pendingReceiptId,
        merchant,
        _category!,
        total,
        date,
        confirmDuplicate: confirmDuplicate,
      );
      if (mounted && result.status == 'exact_duplicate') {
        await _showExactAndCleanup(_prepared!);
        return;
      }
      if (mounted && result.status == 'duplicate_candidate') {
        final addAnyway = await showDialog<bool>(
          context: context,
          builder: (context) => AlertDialog(
            title: const Text('Похожий расход уже существует'),
            content: const Text('Добавить этот чек как отдельный расход?'),
            actions: [
              TextButton(
                onPressed: () => Navigator.pop(context, false),
                child: const Text('Отмена'),
              ),
              TextButton(
                onPressed: () => Navigator.pop(context, true),
                child: const Text('Всё равно добавить'),
              ),
            ],
          ),
        );
        if (!mounted) return;
        setState(() {
          _busy = false;
        });
        if (addAnyway == true) await _confirm(confirmDuplicate: true);
        return;
      }
      if (mounted) {
        _close(
          result.duplicatePurchase
              ? ReceiptReviewResult.duplicatePurchase
              : ReceiptReviewResult.confirmed,
        );
      }
    } on CurrencySelectionRequiredException catch (error) {
      if (!mounted) return;
      try {
        final notice = await widget.onCurrencyRequired?.call() ?? error.message;
        if (mounted) setState(() => _error = notice);
      } on AuthException {
        if (mounted) _close(ReceiptReviewResult.unauthorized);
      }
    } on AuthException {
      if (mounted) _close(ReceiptReviewResult.unauthorized);
    } on PendingReceiptNotFoundException catch (e) {
      if (mounted) {
        setState(() {
          _unavailable = true;
          _error = e.message;
        });
      }
    } on ApiException catch (e) {
      if (mounted) {
        setState(() {
          _error = e.message;
        });
      }
    } on ApiConfigurationException catch (e) {
      if (mounted) {
        setState(() {
          _error = e.message;
        });
      }
    } finally {
      if (mounted) {
        setState(() {
          _busy = false;
        });
      }
    }
  }

  bool _busy = false;
  bool _canLeave = false;
  String? _error;
  String _progress = '';

  void _close(ReceiptReviewResult result) {
    setState(() {
      _canLeave = true;
    });
    // PopScope must rebuild before programmatic navigation is permitted.
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) Navigator.pop(context, result);
    });
  }

  Future<void> _cleanupExact() async {
    final pending = _exactPending;
    if (pending == null) return;
    setState(() {
      _progress = 'Очищаем временный чек...';
    });
    try {
      await widget.client.cancelPendingReceipt(
        widget.token,
        pending.pendingReceiptId,
      );
    } on PendingReceiptNotFoundException {
      // Already cancelled/expired: no active handle remains.
    }
    if (mounted) {
      setState(() {
        _exactPending = null;
        _error = null;
      });
    }
  }

  Future<void> _recoverExact(PreparedReceipt pending) async {
    try {
      await _showExactAndCleanup(pending);
    } on AuthException {
      if (mounted) _close(ReceiptReviewResult.unauthorized);
    } catch (_) {
      if (mounted) {
        setState(() {
          _error = 'Не удалось очистить временный чек. Повторите попытку.';
        });
      }
    } finally {
      if (mounted) {
        setState(() {
          _busy = false;
        });
      }
    }
  }

  Future<void> _retryExactCleanup() async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await _cleanupExact();
    } on AuthException {
      if (mounted) _close(ReceiptReviewResult.unauthorized);
    } catch (_) {
      if (mounted) {
        setState(() {
          _error = 'Не удалось очистить временный чек. Повторите попытку.';
        });
      }
    } finally {
      if (mounted) {
        setState(() {
          _busy = false;
        });
      }
    }
  }

  Future<void> _showExactAndCleanup(PreparedReceipt pending) async {
    if (_exactPending != null) return;
    setState(() {
      _exactPending = pending;
      _prepared = null;
      _merchant.clear();
      _total.clear();
      _category = null;
      _date = null;
      _unavailable = false;
      _error = null;
    });
    await showDialog<void>(
      context: context,
      builder: (context) => Theme(
        data: docAgentFormTheme(context),
        child: Dialog(
          backgroundColor: AppTokens.surface,
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(AppTokens.cardRadius),
          ),
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 360),
            child: Padding(
              padding: const EdgeInsets.all(AppTokens.spacing24),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  CircleAvatar(
                    backgroundColor: AppTokens.primaryGreen.withValues(
                      alpha: .12,
                    ),
                    child: const Icon(
                      Icons.receipt_long_outlined,
                      color: AppTokens.primaryGreen,
                    ),
                  ),
                  const SizedBox(height: AppTokens.spacing16),
                  Text(
                    'Этот чек уже добавлен',
                    textAlign: TextAlign.center,
                    style: Theme.of(context).textTheme.titleLarge
                        ?.copyWith(fontWeight: FontWeight.w600),
                  ),
                  const SizedBox(height: AppTokens.spacing8),
                  const Text(
                    'Он уже есть в ваших расходах.',
                    textAlign: TextAlign.center,
                    style: TextStyle(color: AppTokens.secondaryText),
                  ),
                  const SizedBox(height: AppTokens.spacing24),
                  SizedBox(
                    width: 160,
                    child: ElevatedButton(
                      onPressed: () => Navigator.pop(context),
                      child: const Text('ОК'),
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
    if (mounted) await _cleanupExact();
  }

  Future<void> _select(
    ImageSource source, {
    JpegReceiptImage? recovered,
  }) async {
    if (_busy || _prepared != null || _exactPending != null) return;
    setState(() {
      _busy = true;
      _error = null;
      _progress = 'Подготавливаем JPEG...';
    });
    try {
      final image = recovered ?? await widget.imageService.select(source);
      if (image == null || !mounted) return;
      setState(() {
        _progress = MobileReceiptOcr.available
            ? 'Распознаём чек на устройстве...'
            : 'Обрабатываем чек...';
      });
      final ocr = MobileReceiptOcr.available
          ? await MobileReceiptOcr().recognize(image.bytes)
          : null;
      final prepared = await widget.client.prepareReceipt(
        widget.token,
        image.bytes,
        image.filename,
        ocr: ocr,
      );
      if (mounted) {
        if (prepared.duplicateStatus == 'exact_duplicate') {
          await _showExactAndCleanup(prepared);
        } else {
          setState(() {
            _restore(prepared);
          });
        }
      }
    } on AuthException {
      if (mounted) _close(ReceiptReviewResult.unauthorized);
    } on ReceiptImageException catch (e) {
      if (mounted) {
        setState(() {
          _error = e.message;
        });
      }
    } on ApiException catch (e) {
      if (mounted) {
        setState(() {
          _error = e.message;
        });
      }
    } on ApiConfigurationException catch (e) {
      if (mounted) {
        setState(() {
          _error = e.message;
        });
      }
    } catch (_) {
      if (mounted) {
        setState(() {
          _error = "Не удалось обработать чек. Попробуйте ещё раз.";
        });
      }
    } finally {
      if (mounted) {
        setState(() {
          _busy = false;
        });
      }
    }
  }

  Future<void> _cancel() async {
    if (_busy || _canLeave) return;
    final prepared = _exactPending ?? _prepared;
    if (prepared == null || _unavailable) {
      _close(ReceiptReviewResult.cancelled);
      return;
    }
    setState(() {
      _busy = true;
      _error = null;
      _progress = 'Отменяем чек...';
    });
    try {
      await widget.client.cancelPendingReceipt(
        widget.token,
        prepared.pendingReceiptId,
      );
      if (mounted) _close(ReceiptReviewResult.cancelled);
    } on AuthException {
      if (mounted) _close(ReceiptReviewResult.unauthorized);
    } on ApiException catch (e) {
      if (mounted) {
        setState(() {
          _error = e.message;
        });
      }
    } on ApiConfigurationException catch (e) {
      if (mounted) {
        setState(() {
          _error = e.message;
        });
      }
    } finally {
      if (mounted) {
        setState(() {
          _busy = false;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final receipt = _prepared?.analysis.receipt;
    return PopScope(
      canPop: _canLeave,
      onPopInvokedWithResult: (didPop, result) {
        if (!didPop) _cancel();
      },
      child: Scaffold(
        appBar: AppBar(
          backgroundColor: const Color(0xFFF7FAF7),
          surfaceTintColor: Colors.transparent,
          title: Text(receipt == null ? 'Добавить чек' : 'Проверьте чек'),
          leading: BackButton(onPressed: _busy ? null : _cancel),
        ),
        backgroundColor: const Color(0xFFF7FAF7),
        body: SoftPageBody(
          asset: 'receipt.png',
          contentGap: 40,
          showPanel: receipt != null,
          icon: Icons.receipt_long_outlined,
          description: 'Сфотографируйте чек или выберите фото из галереи',
          child: Column(
            children: [
              if (_exactPending != null && !_busy)
                TextButton(
                  onPressed: _retryExactCleanup,
                  child: const Text('Повторить очистку'),
                ),
              if (receipt == null) ...[
                ElevatedButton(
                  onPressed: _busy || _exactPending != null
                      ? null
                      : () => _select(ImageSource.camera),
                  child: const Text('Камера'),
                ),
                const SizedBox(height: 12),
                ElevatedButton(
                  onPressed: _busy || _exactPending != null
                      ? null
                      : () => _select(ImageSource.gallery),
                  child: const Text('Галерея'),
                ),
              ] else ...[
                TextField(
                  key: const ValueKey('receipt-merchant'),
                  controller: _merchant,
                  enabled: !_busy && !_unavailable,
                  decoration: const InputDecoration(labelText: 'Магазин'),
                ),
                const SizedBox(height: 12),
                DropdownButtonFormField<String>(
                  initialValue: _category,
                  decoration: const InputDecoration(labelText: 'Категория'),
                  items: _categories
                      .map(
                        (c) => DropdownMenuItem(
                          value: c.id,
                          child: Text(
                            (c.labels['ru'] ?? '').isEmpty
                                ? c.id
                                : c.labels['ru']!,
                          ),
                        ),
                      )
                      .toList(),
                  onChanged: _busy || _unavailable
                      ? null
                      : (v) => setState(() {
                          _category = v;
                        }),
                ),
                const SizedBox(height: 12),
                TextField(
                  key: const ValueKey('receipt-total'),
                  controller: _total,
                  enabled: !_busy && !_unavailable,
                  keyboardType: const TextInputType.numberWithOptions(
                    decimal: true,
                  ),
                  decoration: const InputDecoration(labelText: 'Сумма'),
                ),
                const SizedBox(height: 12),
                FormDateControl(
                  text: 'Дата: ${_dateText ?? 'Не определена'}',
                  onPressed: _busy || _unavailable ? null : _pickDate,
                ),
                const SizedBox(height: 16),
                ElevatedButton(
                  onPressed: _busy || _canLeave || _unavailable || _date == null
                      ? null
                      : _confirm,
                  child: const Text('Подтвердить'),
                ),
                const SizedBox(height: 8),
                TextButton(
                  onPressed: _busy ? null : _cancel,
                  child: Text(_unavailable ? 'К расходам' : 'Отменить'),
                ),
              ],
              if (_busy) Text(_progress),
              if (_error != null) Text(_error!),
            ],
          ),
        ),
      ),
    );
  }
}
