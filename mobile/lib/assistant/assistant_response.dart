import 'dart:convert';

import 'contract_schema.dart';
import 'assistant_reply.dart';

/// Validates the frozen published DTO, including nested facts/claims. No calculations.
final Map<String, dynamic> _schema = jsonDecode(assistantContractJson);
bool _valid(dynamic value, Map<String, dynamic> rule) {
  if (rule.containsKey(r'$ref')) {
    return _valid(
      value,
      _schema[r'$defs'][(rule[r'$ref'] as String).split('/').last],
    );
  }
  if (rule['anyOf'] case List alternatives) {
    return alternatives.any((r) => _valid(value, r));
  }
  if (rule.containsKey('const') && value != rule['const']) return false;
  if (rule['enum'] case List values) {
    if (!values.contains(value)) return false;
  }
  switch (rule['type']) {
    case 'null':
      return value == null;
    case 'boolean':
      return value is bool;
    case 'string':
      if (value is! String) return false;
      final length = value.runes.length;
      if (length < (rule['minLength'] ?? 0) ||
          length > (rule['maxLength'] ?? 100000)) {
        return false;
      }
      if (rule['pattern'] case String pattern) {
        if (!RegExp(pattern).hasMatch(value)) return false;
      }
    case 'integer':
      if (value is! int) return false;
      if (rule.containsKey('minimum') && value < rule['minimum']) return false;
      if (rule.containsKey('maximum') && value > rule['maximum']) return false;
    case 'array':
      if (value is! List || value.length > (rule['maxItems'] ?? 100000)) {
        return false;
      }
      if (value.length < (rule['minItems'] ?? 0)) return false;
      if (!value.every(
        (v) => _valid(v, rule['items'] ?? <String, dynamic>{}),
      )) {
        return false;
      }
    case 'object':
      if (value is! Map<String, dynamic>) return false;
      final properties = rule['properties'] as Map<String, dynamic>? ?? {};
      for (final key in rule['required'] ?? []) {
        if (!value.containsKey(key)) return false;
      }
      for (final entry in value.entries) {
        if (properties.containsKey(entry.key)) {
          if (!_valid(entry.value, properties[entry.key])) return false;
        } else if (rule['additionalProperties'] == false) {
          return false;
        } else if (rule['additionalProperties']
            case Map<String, dynamic> additional) {
          if (!_valid(entry.value, additional)) return false;
        }
      }
  }
  return true;
}

dynamic _freeze(dynamic value) => value is Map<String, dynamic>
    ? Map<String, dynamic>.unmodifiable(
        value.map((k, v) => MapEntry(k, _freeze(v))),
      )
    : value is List
    ? List<dynamic>.unmodifiable(value.map(_freeze))
    : value;

class AssistantResponse implements AssistantReply {
  final String status;
  @override
  final bool ok;
  @override
  final String? answer;
  final String? intent;
  final String resolutionStatus;
  final Map<String, dynamic>? data;
  final Map<String, dynamic>? claims;
  final List<String> warnings;
  const AssistantResponse._(
    this.status,
    this.ok,
    this.answer,
    this.intent,
    this.resolutionStatus,
    this.data,
    this.claims,
    this.warnings,
  );
  @override
  bool get answered => status == 'ANSWERED';
  factory AssistantResponse.fromJson(dynamic json) {
    if (!_valid(json, _schema)) throw const FormatException('assistant-api-v1');
    if (json['status'] == 'ANSWERED' &&
        (json['ok'] != true ||
            json['answer'] == null ||
            (json['answer'] as String).trim().isEmpty ||
            json['data'] == null ||
            json['claims'] == null ||
            json['resolution_status'] != 'RESOLVED' ||
            json['intent'] == null)) {
      throw const FormatException('incomplete answer');
    }
    return AssistantResponse._(
      json['status'],
      json['ok'],
      json['answer'],
      json['intent'],
      json['resolution_status'] ?? 'NOT_RUN',
      _freeze(json['data']),
      _freeze(json['claims']),
      List<String>.unmodifiable(
        (json['warnings'] as List? ?? []).cast<String>(),
      ),
    );
  }
}
