"""Conservative, local receipt-language detection, independent of parsing."""
import re
import unicodedata

from receipt_models import ReceiptContext


# Generic receipt vocabulary only. Shared words such as TOTAL are not evidence.
_TERMS = {
    "es": ("efectivo", "gracias", "fecha", "caja", "cambio", "factura"),
    "en": ("cash", "change", "receipt", "date", "thank you"),
    "ru": ("итого", "наличные", "сдача", "чек", "дата", "касса"),
}


def _normalize(text):
    text = ''.join(c for c in unicodedata.normalize("NFKD", text.casefold())
                   if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", text).strip()


def _is_receipt_field(line, term):
    # Require a standalone term or a field with numeric data. A term embedded
    # in a merchant name (e.g. CASH & CHANGE STORE) is not language evidence.
    match = re.fullmatch(re.escape(term) + r"(?:\b)(.*)", line)
    if not match:
        return False
    payload = match.group(1).strip(" :;.!#№")
    if not payload:
        return True
    payload = re.sub(r"\b(?:eur|usd|gbp|rub)\b", "", payload)
    return bool(re.search(r"\d", payload) and
                re.fullmatch(r"[\d\s.,:/€$£₽%()+#№\-]+", payload))


_COUNTRY_NAMES = {
    "ES": r"(?:espana|spain)",
    "RU": r"(?:россия|russia)",
    "GB": r"united kingdom",
    "US": r"(?:united states|usa)",
}


def _detect_country(lines):
    """Use explicit location fields or independent fiscal/contact evidence.

    Bare country names in the first nonempty line may be merchant names.
    Country words embedded in arbitrary text are deliberately ignored.
    """
    evidence = set()
    phone_es = tax_es = rubles = False
    russian_markers = set()
    first_content = True
    for original in lines:
        line = _normalize(original)
        if not line:
            continue
        for country, name in _COUNTRY_NAMES.items():
            labelled = re.fullmatch(r"(?:country|pais|страна)\s*:\s*" + name + r"[.,]?", line)
            standalone = not first_content and re.fullmatch(name + r"[.,]?", line)
            address = (re.match(r"(?:address|direccion|адрес)\s*:", line)
                       and re.search(r"\d", line)
                       and re.search(r"[,;]\s*" + name + r"[.,]?$", line))
            if labelled or standalone or address:
                evidence.add(country)
        first_content = False
        # A +34 phone and an explicitly labelled ES tax identifier are
        # independent signals; neither alone establishes the receipt country.
        if re.fullmatch(r"(?:tel(?:efono)?\.?|phone)\s*:?\s*\+34[\s()-]*(?:\d[\s()-]*){9}", line):
            phone_es = True
        if re.fullmatch(r"(?:vat|nif|cif|tax id)\s*:?\s*es\s*[a-z0-9]{9}", line):
            tax_es = True
        if re.search(r"\d[\d\s.,]*\s*(?:₽|руб\.?|rub)(?!\w)", line):
            rubles = True
        marker = re.fullmatch(r"(инн|кпп|фн|фд|фп)\s*[:#№]?\s*(\d+)", line)
        if marker:
            kind, number = marker.groups()
            lengths = {"инн": (10, 12), "кпп": (9,), "фн": (16,),
                       "фд": range(1, 11), "фп": range(1, 11)}
            if len(number) in lengths[kind]:
                russian_markers.add(kind)
    if phone_es and tax_es:
        evidence.add("ES")
    if rubles and len(russian_markers) >= 2:
        evidence.add("RU")
    return next(iter(evidence)) if len(evidence) == 1 else None


def detect_receipt_context(lines) -> ReceiptContext:
    """Require three distinct terms across two lines, without a rival language.

    A rival with two distinct terms makes the result ambiguous. Repetitions
    never increase evidence. Country evidence is evaluated independently.
    """
    lines = tuple(lines)
    country = _detect_country(lines)
    terms = {language: set() for language in _TERMS}
    matching_lines = {language: set() for language in _TERMS}
    for index, original in enumerate(lines):
        line = _normalize(original)
        for language, vocabulary in _TERMS.items():
            for term in vocabulary:
                if _is_receipt_field(line, term):
                    terms[language].add(term)
                    matching_lines[language].add(index)
    candidates = [language for language in _TERMS
                  if len(terms[language]) >= 3 and len(matching_lines[language]) >= 2]
    if len(candidates) == 1:
        language = candidates[0]
        if all(len(terms[other]) < 2 for other in _TERMS if other != language):
            return ReceiptContext(language=language, country=country)
    return ReceiptContext(language=None, country=country)
