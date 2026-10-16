/// Minimal text view contract shared by the separate product/expense DTOs.
abstract interface class AssistantReply {
  String? get answer;
  bool get ok;
  bool get answered;
}
