"""Category matching across existing languages, with stable rule priority."""
import re
import unicodedata
from . import common, es, en, ru

SUPPORTED_LANGUAGES = ("ru", "es", "en")
_LANGUAGE_PACKS = {"ru": ru, "es": es, "en": en}

_RULES = sorted((*common.RULES, *es.RULES, *en.RULES, *ru.RULES), key=lambda rule: rule[0])


def matching_categories(text, *, exclude_vehicle_context=False, language=None):
    """Return matches in original priority order for merchant inference."""
    if language is None:
        rules = _RULES
    elif language in SUPPORTED_LANGUAGES:
        rules = sorted((*common.RULES, *_LANGUAGE_PACKS[language].RULES,
                        *(es.LOCALE_RULES if language == "es" else ())),
                       key=lambda rule: rule[0])
    else:
        raise ValueError(f"Unsupported category language: {language!r}; expected one of {SUPPORTED_LANGUAGES}")
    text = ''.join(c for c in unicodedata.normalize('NFKD', text.casefold())
                   if not unicodedata.combining(c))
    # Preserve the existing excluded vehicle sector context.
    if exclude_vehicle_context and language in (None, "es"):
        for pattern in es.EXCLUDED_CONTEXTS:
            text = re.sub(pattern, '', text)
    return tuple(dict.fromkeys(category for _, pattern, category in rules
                               if re.search(pattern, text)))


def match_categories(text, language=None) -> set[str]:
    """Match common and selected language rules; None includes every pack.

    Unsupported languages raise ValueError rather than falling back silently.
    """
    return set(matching_categories(text, exclude_vehicle_context=True, language=language))
