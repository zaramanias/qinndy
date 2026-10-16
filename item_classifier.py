"""Small experimental Spanish product lexicon, not merchant-based classification.

category_id=None means unknown, never canonical 'other'. product_type is diagnostic. Matches are explainable lexical
hints, not calibrated model confidence. No fuzzy correction or external lookup.
"""
from dataclasses import dataclass
import re
import unicodedata


@dataclass(frozen=True)
class ItemClassification:
    product_type: str | None
    category_id: str | None
    reason: str
    matched_terms: tuple[str, ...] = ()


_RULES = {
    'food': (
        'pan', 'leche', 'napolitana', 'vino', 'v.tinto', 'cerveza', 'jamon',
        'mozzarella', 'pollo', 'pasta', 'tagliatelle', 'arroz', 'galleta',
        'yogur', 'queso', 'mantequilla', 'patata', 'banana', 'platano', 'pera',
        'salmon', 'atun', 'maiz', 'ensalada', 'cafe', 'sal marina',
        'rabanitos', 'pizza', 'nesquik', 'macarron', 'bacon', 'tortilla',
        'albahaca', 'croissants', 'palomitas', 'uva', 'helado', 'nutella',
        'emmental', 'fideo', 'skittles', 'pimiento', 'huevo',
        'solomillo', 'carne', 'vacuno', 'pulpo',
        'spaghetti', 'espaguetis', 'longaniza', 'longanizas', 'pepinillo', 'pepinillos',
    ),
    'stationery': ('lapices', 'lapiz', 'rotulador', 'rotuladore', 'rotuladores', 'goma de borrar',
               'gomas de borrar', 'papel impresora', 'libreta', 'stabilo', 'cuaderno',
               'marc perman', 'ceras manley', 'cera plastidecor', 'cola blanca'),
    'toy': ('juguete', 'juguetes', 'peluche', 'muneca', 'puzzle'),
    'gift_packaging': ('bolsa regalo', 'papel regalo', 'caja regalo'),
    'clothing': ('camiseta', 'pantalon', 'pantalones', 'calcetines', 'vestido'),
    'personal_care': ('champu', 'pasta dental', 'desodorante', 'maquillaje'),
    'household_supplies': ('detergente', 'lavavajillas', 'papel higienico', 'bolsa basura'),
    'pet_supplies': ('comida para gatos', 'comida para perros', 'arena para gatos'),
}


# Qualified phrases: do not classify bare "grafito", "fundas", "bonito" or
# "Caribe". Boundaries exclude embedded words/codes; no store/price matching.
_PHRASE_RULES = {
    'food': (
        ('picada angus', r'picada\s+(?:de\s+)?angus'),
        ('bonito en aceite', r'bonito\s+(?:en\s+)?aceite'),
        ('salsa pesto', r'salsa\s+(?:(?:de|al)\s+)?pesto'),
        ('panecillo blanco', r'(?:panec\.?|panecillos?)\s+blancos?'),
        # Product range, not the brand alone: no inference from "D. Simon".
        ('d. simon caribe', r'(?:d\.?\s*|don\s+)simon\s+caribe'),
    ),
    'stationery': (
        ('grafito HB', r'grafito\s+h\.?\s*b\.?'),
        ('fundas office', r'fundas?\s+office'),
    ),
    'packaging': (
        ('bolsa troquelada', r'bolsas?\s+troqueladas?'),
    ),
}


# Diagnostic types are NOT new financial category IDs. Intended use is not
# established by a stationery/toy/gift-packaging name alone.
_DIRECT_CATEGORIES = {
    'food': 'groceries', 'clothing': 'clothing', 'personal_care': 'beauty',
    'household_supplies': 'home', 'pet_supplies': 'pets',
}


def classify_item(name: str | None) -> ItemClassification:
    if not name or not name.strip():
        return ItemClassification(None, None, 'missing_name')
    text = ''.join(c for c in unicodedata.normalize('NFKD', name.casefold())
                   if not unicodedata.combining(c))
    text = re.sub(r'\s+', ' ', text)
    hits = {category: tuple(term for term in terms
                           if re.search(r'(?<!\w)' + re.escape(term) + r'(?!\w)', text))
            for category, terms in _RULES.items()}
    for product_type, rules in _PHRASE_RULES.items():
        matched = tuple(label for label, pattern in rules
                        if re.search(r'(?<!\w)' + pattern + r'(?!\w)', text))
        hits[product_type] = hits.get(product_type, ()) + matched
    hits = {category: terms for category, terms in hits.items() if terms}
    if not hits:
        return ItemClassification(None, None, 'no_lexical_evidence')
    if len(hits) != 1:
        return ItemClassification(None, None, 'conflicting_product_types',
                                  tuple(term for terms in hits.values() for term in terms))
    product_type, terms = next(iter(hits.items()))
    category_id = _DIRECT_CATEGORIES.get(product_type)
    reason = 'explicit_product_terms' if category_id else 'ambiguous_purchase_purpose'
    return ItemClassification(product_type, category_id, reason, terms)
