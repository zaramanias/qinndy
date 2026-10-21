import 'dart:convert';

class ConversationTurn {
  final String role;
  final String content;
  const ConversationTurn(this.role, this.content);
  Map<String, String> toJson() => {'role': role, 'content': content};
}

/// Recent whole messages only; never clip text or include UI error states.
List<ConversationTurn> boundedHistory(Iterable<ConversationTurn> turns) {
  final result = <ConversationTurn>[];
  var bytes = 0;
  for (final turn in turns.toList().reversed) {
    final size = utf8.encode(turn.content).length;
    if (turn.role != 'user' && turn.role != 'assistant') {
      continue;
    }
    if (turn.content.trim().isEmpty ||
        turn.content.runes.length > 4096 ||
        size > 4096) {
      break;
    }
    if (result.length == 8 || bytes + size > 16384) break;
    result.add(turn);
    bytes += size;
  }
  return result.reversed.toList(growable: false);
}
