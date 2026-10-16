import '../api/api_client.dart';

Map<String, dynamic> _object(dynamic value) {
  if (value is! Map<String, dynamic>) throw const ResponseException();
  return value;
}

String _string(dynamic value) {
  if (value is! String) throw const ResponseException();
  return value;
}

String? _optionalString(dynamic value) => value == null ? null : _string(value);

class ReceiptData {
  final String merchant, category;
  final double total;
  final String? date;
  const ReceiptData(this.merchant, this.category, this.total, this.date);
  factory ReceiptData.fromJson(dynamic value) {
    final data = _object(value);
    final total = data['total'];
    if (total is! num || !total.isFinite) throw const ResponseException();
    return ReceiptData(
      _string(data['merchant']),
      _string(data['category']),
      total.toDouble(),
      _optionalString(data['date']),
    );
  }
}

class ReceiptContext {
  final String? language, country;
  const ReceiptContext(this.language, this.country);
  factory ReceiptContext.fromJson(dynamic value) {
    final data = _object(value);
    return ReceiptContext(
      _optionalString(data['language']),
      _optionalString(data['country']),
    );
  }
}

class ReceiptAnalysis {
  final ReceiptData receipt;
  final ReceiptContext context;
  final String? merchantLookupStatus;
  final List<String> merchantSources;
  const ReceiptAnalysis(
    this.receipt,
    this.context,
    this.merchantLookupStatus,
    this.merchantSources,
  );
  factory ReceiptAnalysis.fromJson(dynamic value) {
    final data = _object(value);
    final sources = data['merchant_sources'];
    if (sources is! List) throw const ResponseException();
    return ReceiptAnalysis(
      ReceiptData.fromJson(data['receipt']),
      ReceiptContext.fromJson(data['context']),
      _optionalString(data['merchant_lookup_status']),
      sources.map(_string).toList(),
    );
  }
}

class PreparedReceipt {
  final String pendingReceiptId;
  final ReceiptAnalysis analysis;
  final String? duplicateStatus, duplicateReason;
  const PreparedReceipt(
    this.pendingReceiptId,
    this.analysis, {
    this.duplicateStatus,
    this.duplicateReason,
  });
  factory PreparedReceipt.fromJson(dynamic value) {
    final data = _object(value);
    final id = _string(data['pending_receipt_id']);
    if (id.isEmpty) throw const ResponseException();
    final duplicate = _optionalString(data['duplicate_status']);
    if (duplicate != null && duplicate != 'exact_duplicate') {
      throw const ResponseException();
    }
    return PreparedReceipt(
      id,
      ReceiptAnalysis.fromJson(data['analysis']),
      duplicateStatus: duplicate,
      duplicateReason: _optionalString(data['duplicate_reason']),
    );
  }
}

class ConfirmedReceiptResult {
  final String status;
  final bool duplicatePurchase;
  final String? duplicateReason;
  final ReceiptData receipt;
  const ConfirmedReceiptResult(
    this.status,
    this.duplicatePurchase,
    this.receipt, {
    this.duplicateReason,
  });
  factory ConfirmedReceiptResult.fromJson(dynamic value) {
    final data = _object(value);
    if (![
          'ok',
          'duplicate_candidate',
          'exact_duplicate',
        ].contains(data['status']) ||
        data['duplicate_purchase'] is! bool ||
        (data['status'] != 'ok' && data['duplicate_purchase'] != true)) {
      throw const ResponseException();
    }
    return ConfirmedReceiptResult(
      data['status'],
      data['duplicate_purchase'],
      ReceiptData.fromJson(data['receipt']),
      duplicateReason: data['duplicate_reason'] is String
          ? data['duplicate_reason']
          : null,
    );
  }
}
