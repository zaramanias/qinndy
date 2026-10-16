"""Small literal receipt identity projection, independent of item extraction.

Only backend-extracted observations are accepted. Missing native confidence is
not hard evidence. No OCR correction, timestamp inference or raw-text matching
in the duplicate policy.
"""
from dataclasses import asdict, dataclass
import math
import re
import unicodedata

MIN_CONFIDENCE = 0.95
CORROBORATED_TIME_CONFIDENCE = 0.80
_RELIABLE_REASONS = {"reliable_native_confidence", "literal_native_high_confidence"}
_TIME = re.compile(r'(?<![\d:])(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?(?![\d:])')
_DATE = re.compile(r'\b\d{1,2}[/.\-](?:\d{1,2}|[a-z]{3,9})[/.\-]\d{2,4}\b')
_NUMBER = re.compile(
    r'^\s*(?:ticket|recibo|receipt|factura|invoice|operaci[oó]n|transaction|transacci[oó]n|'
    r'n[.\sº°o]*\s*documento|n[uú]mero\s+(?:de\s+)?(?:ticket|factura|recibo))\b'
    r'\s*(?:de\s+venta\s*)?(?:(?:n[.\sº°o]*(?=\s|[:#])|num(?:ero)?\.?\b)\s*)?'
    r'[:#=\-]?\s*([a-z0-9][a-z0-9/._\-]{0,63})\s*$', re.I)
_REJECT = re.compile(r'\b(?:nif|cif|tax|telefono|tel|phone|tarjeta|card|visa|mastercard|'
                     r'horario|opening|apertura|cierre)\b')


@dataclass(frozen=True)
class IdentityValue:
    value: str
    reliable: bool
    confidence: float | None
    source_index: int
    reason: str


@dataclass(frozen=True)
class ReceiptIdentity:
    transaction_time: IdentityValue | None = None
    receipt_number: IdentityValue | None = None
    version: str = 'literal-receipt-identity-v1'


def _fold(text):
    return ''.join(c for c in unicodedata.normalize('NFKD', text.lower())
                   if not unicodedata.combining(c))


def extract(lines) -> ReceiptIdentity:
    """Return typed nullable values with observation provenance, not raw OCR."""
    geometry = getattr(lines, 'geometry', None) or {}
    observations = geometry.get('observations')
    if observations is None:
        observations = [{'text': text, 'source_index': i} for i, text in enumerate(lines)]
    times, numbers = [], []
    for obs in observations:
        raw_text = obs.get('raw_text', obs.get('text', ''))
        text = _fold(raw_text)
        if _REJECT.search(text):
            continue
        confidence = obs.get('confidence')
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not math.isfinite(confidence) or not 0 <= confidence <= 1:
            confidence = None
        reliable = confidence is not None and confidence >= MIN_CONFIDENCE
        reason = 'reliable_native_confidence' if reliable else 'missing_or_low_native_confidence'
        index = obs.get('source_index')
        if not isinstance(index, int) or isinstance(index, bool) or index < 0:
            continue
        matches = list(_TIME.finditer(text))
        # Exclude unlabelled footer/store opening hours and other arbitrary times.
        if _DATE.search(text) or re.search(r'\b(?:hora|time|transaction|transaccion|operacion)\b', text):
            for match in matches:
                times.append(IdentityValue(match.group(), reliable, confidence, index, reason))
        match = _NUMBER.fullmatch(raw_text)
        if match and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9/._\-]{0,63}', match[1]) and re.search(r'\d', match[1]) and not re.fullmatch(r'\d+\.\d{2}', match[1]):
            numbers.append(IdentityValue(match[1].upper(), reliable, confidence, index, reason))

    def unique(candidates):
        if not candidates:
            return None
        if len({c.value for c in candidates}) != 1:
            first = candidates[0]
            return IdentityValue(first.value, False, first.confidence, first.source_index, 'ambiguous_printed_values')
        return max(candidates, key=lambda c: c.confidence if c.confidence is not None else -1)
    return ReceiptIdentity(unique(times), unique(numbers))


def encode(identity):
    return asdict(identity)


def _evidence_value(identity, field, *, corroborating_time=False):
    """Validate backend typed provenance; ambiguity never becomes corroboration."""
    if not isinstance(identity, dict) or identity.get('version') != 'literal-receipt-identity-v1':
        return None
    value = identity.get(field)
    if not isinstance(value, dict) or not isinstance(value.get("reason"), str):
        return None
    confidence = value.get('confidence')
    index = value.get('source_index')
    minimum = CORROBORATED_TIME_CONFIDENCE if corroborating_time else MIN_CONFIDENCE
    if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not math.isfinite(confidence) or not minimum <= confidence <= 1:
        return None
    if confidence >= MIN_CONFIDENCE:
        if value.get('reliable') is not True or value.get('reason') not in _RELIABLE_REASONS:
            return None
    elif value.get('reliable') is not False or value.get('reason') != 'missing_or_low_native_confidence':
        return None
    if isinstance(index, bool) or not isinstance(index, int) or index < 0:
        return None
    text = value.get('value')
    if not isinstance(text, str):
        return None
    if field == 'transaction_time':
        return text if _TIME.fullmatch(text) else None
    return text if re.fullmatch(r'[A-Z0-9][A-Z0-9/._\-]{0,63}', text) and re.search(r'\d', text) else None


def reliable_value(identity, field):
    """Standalone trusted fields still require >=0.95; old stored reasons accepted."""
    return _evidence_value(identity, field)


def classify(new, existing):
    """Evaluate one already-scoped merchant/date/total candidate."""
    a, b = reliable_value(new, 'receipt_number'), reliable_value(existing, 'receipt_number')
    t, u = reliable_value(new, 'transaction_time'), reliable_value(existing, 'transaction_time')
    c = _evidence_value(new, 'transaction_time', corroborating_time=True)
    d = _evidence_value(existing, 'transaction_time', corroborating_time=True)
    corroborated_same = bool(c and d and c == d)
    time_match = None
    if t and u:
        if t == u:
            time_match = True
        elif len(t) != len(u) and t[:5] == u[:5]:
            time_match = None  # Different precision cannot prove different times.
        else:
            time_match = False
    if a and b:
        number_match = a == b
        if (time_match is not None and number_match != time_match) or (corroborated_same and not number_match):
            return 'possible', 'conflicting_identifiers'
        return ('exact', 'same_receipt_number') if number_match else ('distinct', 'different_receipt_number')
    if t and u:
        if time_match is None:
            return 'possible', 'time_precision_ambiguity'
        return ('exact', 'same_transaction_time') if time_match else ('distinct', 'different_transaction_time')
    if corroborated_same:
        return 'exact', 'corroborated_same_transaction_time'
    return 'possible', 'insufficient_identity'
