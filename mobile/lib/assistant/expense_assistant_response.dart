import 'assistant_reply.dart';

/// expense-assistant-v1 envelope. Money/currency in data remain backend values;
/// this DTO performs no financial calculations or interpretation.
class ExpenseAssistantResponse implements AssistantReply {
  final String requestId;
  final String status;
  @override
  final bool ok;
  @override
  final String? answer;
  final String? tool;
  final int toolCalls;
  final Map<String, dynamic>? data;
  final List<String> warnings;
  final String referenceDate;

  const ExpenseAssistantResponse._(
    this.requestId,
    this.status,
    this.ok,
    this.answer,
    this.tool,
    this.toolCalls,
    this.data,
    this.warnings,
    this.referenceDate,
  );

  @override
  bool get answered => status == 'ANSWERED';

  factory ExpenseAssistantResponse.fromJson(dynamic json) {
    const keys = {
      'schema_version',
      'request_id',
      'ok',
      'status',
      'answer',
      'tool',
      'tool_calls',
      'data',
      'warnings',
      'reference_date',
    };
    const statuses = {
      'ANSWERED',
      'UNSUPPORTED',
      'CLARIFICATION_REQUIRED',
      'INVALID_INPUT',
      'INVALID_MODEL_OUTPUT',
      'PROVIDER_UNAVAILABLE',
      'TOOL_ERROR',
    };
    const tools = {
      'spend_summary',
      'top_expenses',
      'spend_by_group',
      'compare_periods',
      'list_expenses',
      'receipt_items',
    };
    if (json is! Map<String, dynamic> ||
        json.length != keys.length ||
        !json.keys.every(keys.contains) ||
        json['schema_version'] != 'expense-assistant-v1' ||
        json['request_id'] is! String ||
        !RegExp(r'^[a-f0-9]{32}$').hasMatch(json['request_id']) ||
        json['ok'] is! bool ||
        !statuses.contains(json['status']) ||
        (json['answer'] != null &&
            (json['answer'] is! String ||
                (json['answer'] as String).runes.length > 8192)) ||
        (json['tool'] != null && !tools.contains(json['tool'])) ||
        json['tool_calls'] is! int ||
        json['tool_calls'] < 0 ||
        json['tool_calls'] > 1 ||
        (json['data'] != null && json['data'] is! Map<String, dynamic>) ||
        json['warnings'] is! List ||
        json['warnings'].length > 16 ||
        !(json['warnings'] as List).every((v) => v is String) ||
        json['reference_date'] is! String) {
      throw const FormatException('expense-assistant-v1');
    }
    final supported = {'ANSWERED', 'UNSUPPORTED', 'CLARIFICATION_REQUIRED'};
    if (json['ok'] != supported.contains(json['status']) ||
        (json['status'] == 'ANSWERED' &&
            (json['tool'] == null ||
                json['tool_calls'] != 1 ||
                json['data'] == null))) {
      throw const FormatException('inconsistent expense response');
    }
    return ExpenseAssistantResponse._(
      json['request_id'],
      json['status'],
      json['ok'],
      json['answer'],
      json['tool'],
      json['tool_calls'],
      _freeze(json['data']),
      List<String>.unmodifiable((json['warnings'] as List).cast<String>()),
      json['reference_date'],
    );
  }
}

dynamic _freeze(dynamic value) {
  if (value is Map<String, dynamic>) {
    return Map<String, dynamic>.unmodifiable(
      value.map((k, v) => MapEntry(k, _freeze(v))),
    );
  }
  if (value is List) return List<dynamic>.unmodifiable(value.map(_freeze));
  if (value == null ||
      value is String ||
      value is bool ||
      value is int ||
      (value is double && value.isFinite)) {
    return value;
  }
  throw const FormatException('invalid JSON evidence');
}
