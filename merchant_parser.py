"""Определение неизвестного продавца по шапке и признакам товаров."""
import re
import unicodedata
from category_rules import matching_categories


def normalize(text):
    return ''.join(c for c in unicodedata.normalize('NFKD', text.casefold()) if not unicodedata.combining(c))


# Full registered-owner signatures, separate from broad trade-name detection.
# These provide identity only; category defaults belong to receipt_parser.
_OWNER_LEGAL_FORM = r's\s*\.?\s*[al]\s*\.?(?:\s*u\s*\.?)?'
KNOWN_HEADER_OWNERS = (
    (r'adidas\s+espana\s*,?\s+s\s*\.?\s*a\s*\.?\s*u\s*\.?', 'ADIDAS'),
    (r'tedi\s+comercio\s*,?\s+s\s*\.?\s*l\s*\.?\s*u\s*\.?', 'TEDi'),
)


def _known_owner_name(text):
    key = re.sub(r'\s+', ' ', normalize(text)).strip()
    return next((name for pattern, name in KNOWN_HEADER_OWNERS
                 if re.fullmatch(pattern, key)), None)


def recognized_header_owner(lines, logos, selected, chain_patterns):
    """Whole legal-owner evidence in an otherwise unresolved merchant header.

    Never override a selected fiscal/native candidate or geometric logo. No
    fuzzy brand repair, tax grammar, category mapping, DB or network lookup.
    """
    if logos or selected is not None:
        return None
    header = receipt_header(lines)[:6]
    # A table, promotion or third-party attribution terminates owner authority,
    # even when the existing broad header helper has not reached an amount.
    stop = r'\b(?:fabric\w*|manufacturer|distrib\w*|proveedor|supplier|producto|product|articulo|item|qty|quantity|promo\w*|oferta|gracias|thank|visita|visit|marca|brand)\b'
    if any(re.search(stop, normalize(row)) for row in header):
        return None
    owners = [row for row in header if _known_owner_name(row)]
    if len(owners) != 1:
        return None
    owner = owners[0]
    # A second legal entity or another known brand is ambiguous, even if it
    # occurs after a terminating marker within the original bounded header.
    legal_rows = [row for row in header
                  if re.search(_OWNER_LEGAL_FORM + r'\s*$', normalize(row))]
    if legal_rows != [owner]:
        return None
    body = normalize('\n'.join(header))
    name = _known_owner_name(owner)
    if any(re.search(pattern, body) for pattern in chain_patterns):
        return None
    other_names = [other for _, other in KNOWN_HEADER_OWNERS if other != name]
    if any(re.search(r'\b' + re.escape(normalize(other)) + r'\b', body)
           for other in other_names):
        return None
    return name


def canonicalize_merchant(name, lines):
    """Canonical output names for exact owner/store variants, without guessing.

    Match the entire already selected name. Location suffixes require separate
    header evidence; brand mentions in products or footers are not authority.
    This helper does not select candidates or infer a category.
    """
    key = re.sub(r'\s+', ' ', normalize(name)).strip()
    legal = r's\s*\.?\s*[al]\s*\.?(?:\s*u\s*\.?)?'
    for brand, owner in (('C&A', r'c&a(?:\s+modas\s+' + legal + r')?'),
                         ('GAME', r'game(?:\s+stores\s+iberia\s+' + legal + r')?')):
        if re.fullmatch(owner, key):
            return brand
    if key == 'nike':
        return 'NIKE'
    if key == 'leroy merlin':
        return 'LEROY MERLIN'

    header = [re.sub(r'\s+', ' ', normalize(line)).strip()
              for line in receipt_header(lines)]
    # Restrict locations to words, with optional internal hyphens/apostrophes.
    word = r"[^\W\d_]+(?:[-'][^\W\d_]+)*"
    location = word + r'(?: ' + word + r')*'
    if (re.fullmatch(r'nike unite store ' + location, key)
            and 'nike retail sucursal en espana' in header):
        return 'NIKE'
    branch = re.fullmatch(r'leroy merlin (' + location + r')', key)
    if branch and any(re.fullmatch(r'\d{5} ' + re.escape(branch[1]), line)
                      for line in header):
        return 'LEROY MERLIN'
    return name


# Для категории по покупкам нужны хотя бы два разных признака.
PRODUCT_SIGNALS = {
    'groceries': [r'\b(leche|молоко)\b', r'\b(huevos|яица)\b', r'\b(pan|хлеб)\b', r'\b(queso|сыр)\b', r'\b(manzanas?|яблоки)\b', r'\b(arroz|рис)\b'],
    'clothing': [r'\b(camiseta|футболка)\b', r'\b(pantalon|брюки)\b', r'\b(zapatos|обувь)\b', r'\b(vestido|платье)\b'],
    'beauty': [r'\b(champu|shampoo|шампунь)\b', r'\b(perfume|духи)\b', r'\b(crema|крем)\b', r'\b(desodorante|дезодорант)\b'],
    'books': [r'\b(libro|книга)\b', r'\b(cuaderno|тетрадь)\b', r'\b(boligrafo|ручка)\b', r'\b(lapiz|карандаш)\b'],
    'home': [r'\b(tornillos?|шурупы)\b', r'\b(martillo|молоток)\b', r'\b(destornillador|отвертка)\b', r'\b(bombilla|лампочка)\b'],
}


def product_category(lines):
    """Conservative product evidence: unique winner, or specific cleaning phrase."""
    body = normalize('\n'.join(lines))
    scores = {category: sum(bool(re.search(pattern, body)) for pattern in patterns)
              for category, patterns in PRODUCT_SIGNALS.items()}
    # A product type plus household surface distinguishes cleaners from cosmetics.
    # Printed/OCR product descriptions may truncate ALFOMBRA to ALFOMBR;
    # accept the surface stem here without rewriting raw item evidence.
    if re.search(r'\blimpiador(?:a)?\s+(?:de\s+|para\s+)?(?:alfombr(?:as?)?|suelos?|banos?|cristales?)\b', body):
        scores['home'] = max(scores['home'], 2)
    ranked = sorted(((score, category) for category, score in scores.items()), reverse=True)
    if ranked[0][0] >= 2 and ranked[0][0] > ranked[1][0]:
        return ranked[0][1]
    return None


def receipt_header(lines):
    header = []
    for line in lines[:14]:
        low = normalize(line.strip())
        if re.search(r'\b(descripcion|articulo|producto|cantidad|pvp|итого|наименование)\b', low):
            break
        if re.search(r'\b(total|subtotal)\b', low) or re.search(r'\d+[.,]\d{2}\s*(?:€|eur)?\s*$', low):
            break
        header.append(line.strip())
    return header


def is_mall_like_name(name):
    return bool(re.search(r'^centro\s+comercial\b|\bshopping\s+center$', normalize(name.strip())))


def infer_merchant(lines, *, language=None):
    header = receipt_header(lines)
    candidates = []
    for index, line in enumerate(header):
        low = normalize(line)
        # A payment processor heading is not the merchant accepting payment.
        if re.fullmatch(r'paycomet(?:\s+s\.?\s*l\.?)?', low):
            continue
        if re.match(r'^(?:comercio|tpv|tran|aplic|venta|aut|contactless)\b', low):
            continue
        if re.search(r'^(?:marca|domicilio|domicili|nombre|nom|numero de matricula|matricula|servicio a que|denominacion comercial|apellidos|rcm-fnmt|m rcm-fnmt)\b', low):
            continue
        if sum(c.isalpha() for c in line) < 3:
            continue
        if re.search(r'https?://|www\.|@|\b(?:cif|nif|iva|tel|telefono|fecha|hora|ticket|factura|cajero|caja|cliente|pedido|registro|terminal|bienvenid\w*|gracias)\b', low):
            continue
        if re.search(r'^(?:calle|c/|c\.|avenida|av\.|avda(?:\.|\b)|avd(?:\.|\b)|plaza|paseo|carretera|cp\b|\d{5}\b)', low):
            continue
        if re.search(r'\b\d{1,4}[/-]\d{1,2}[/-]\d{2,4}\b|\b\d{2}:\d{2}\b', low):
            continue
        if sum(c.isdigit() for c in line) > sum(c.isalpha() for c in line):
            continue
        if re.fullmatch(r'[A-Z]\d{7,}[A-Z]?', line):
            continue
        # Верхняя строка обычно содержит вывеску, а ниже — реквизиты юрлица.
        candidates.append(line)
    # Mall-like names remain valid, but ordinary candidates take precedence.
    company = min(candidates, key=is_mall_like_name) if candidates else 'Не найдено'
    # Keep the original header order for category inference.
    for text in candidates:
        categories = matching_categories(text, language=language)
        if categories:
            return company, categories[0]
    body = normalize('\n'.join(lines[len(header):]))
    inferred = product_category([body])
    if inferred:
        return company, inferred
    return company, 'other'


# Fiscal candidates are restricted to tax-ID rows and their immediate neighbors.
_LEGAL_FORM = r"\bs\s*\.?\s*(?:a|l(?:\s*\.?\s*u)?)\s*\.?(?!\w)"
_TAX_LABEL = r"\b[cn]\s*\.?\s*i\s*\.?\s*f\s*\.?"
_TAX_ID = _TAX_LABEL + r"\s*[:.-]?\s*(?:es\s*)?[a-z0-9](?:[ -]*[a-z0-9]){7,8}\b"
_PHONE = r"\b(?:tlf|tel|telefono)\.?\s*:?\s*(?:\+34\s*)?(?:\d[ ()-]*){9}\b"
_ADDRESS = r"(?:\bc/|\bcalle\b|\bavenida\b|\bavda\b|\bs/n\b|\b\d{5}\b)"


def _grouped_fiscal_owner(lines):
    """Recover an independent native owner, never a fiscal text substring."""
    geometry = getattr(lines, 'geometry', None)
    if not isinstance(geometry, dict) or geometry.get('schema') != 'vision-observations-v1':
        return None
    observations = geometry.get('observations')
    mapping = geometry.get('line_sources')
    if not isinstance(observations, list) or not isinstance(mapping, list) or len(mapping) != len(lines):
        return None
    sources = {}
    for observation in observations:
        if not isinstance(observation, dict):
            return None
        source = observation.get('source_index')
        if type(source) is not int or source in sources or not isinstance(observation.get('text'), str):
            return None
        sources[source] = observation['text']
    # Every native source must belong to exactly one grouped row.
    used = []
    for row, ids in zip(lines, mapping):
        if (not isinstance(ids, list) or not ids
                or any(type(i) is not int or i not in sources for i in ids)
                or row != ' '.join(sources[i] for i in ids)):
            return None
        used.extend(ids)
    if len(used) != len(set(used)) or set(used) != set(sources):
        return None
    header = receipt_header(lines)
    def eligible_owner(text):
        low = normalize(text)
        return (bool(re.search(_LEGAL_FORM + r'\s*$', low))
                and not re.search(r'\d|' + _ADDRESS + r'|\b(?:edificio|building|centro|registro|registr\w*|inscrit\w*|tomo|folio|producto|articulo|marca|fabric\w*|distrib\w*)\b', low)
                and infer_merchant([text])[0] == text
                and not is_mall_like_name(text))
    owners = [sources[i] for ids in mapping[:len(header)] for i in ids
              if eligible_owner(sources[i])]
    if len(owners) != 1:
        return None
    supported = []
    for index in range(1, min(4, len(header))):
        ids = mapping[index]
        if len(ids) != 2:
            continue
        fiscal = [sources[i] for i in ids if re.search(_TAX_ID, normalize(sources[i]))]
        legal = [sources[i] for i in ids if eligible_owner(sources[i])]
        if len(fiscal) != 1 or len(legal) != 1 or fiscal[0] == legal[0]:
            continue
        low = normalize(fiscal[0])
        # The complete native fiscal source must start with the tax ID and
        # have registered-office/address support; no inline legal owner.
        if (re.match(_TAX_ID, low) and not re.search(_LEGAL_FORM, low)
                and re.search(r'\bdom\s*[.,]?\s*soc\b', low)
                and re.search(r'\b\d{5}\b', low)):
            supported.append(legal[0])
    return supported[0] if len(supported) == 1 else None


def select_merchant_candidate(lines, logos, *, source_lines=None):
    """Compare a geometric logo with independently supported fiscal names.

    An isolated name in the header strengthens a logo. Fiscal evidence must
    combine a tax ID with a legal form or contact details; a tax ID alone
    must not promote an adjacent product or an unrelated brand mention.
    """
    header = receipt_header(lines)
    selected = logos[0] if logos else None
    best_score = (8 + 2 * any(normalize(line.strip()) == normalize(selected)
                            for line in header)) if selected else 7
    # A detached registered-office block can independently identify its owner.
    # Keep geometric logos authoritative and require one unambiguous legal row.
    legal_rows = [row for row in header
                  if re.search(_LEGAL_FORM + r"\s*$", normalize(row))
                  and infer_merchant([row])[0] != 'Не найдено']
    supported_boundary = []
    grouped_owner = _grouped_fiscal_owner(source_lines if source_lines is not None else lines) if not logos else None
    for index, line in enumerate(lines):
        tax = re.search(_TAX_ID, normalize(line))
        if not tax:
            continue
        # Original spelling is retained; normalization is for matching only.
        prefix = re.split(_TAX_LABEL, line, maxsplit=1, flags=re.IGNORECASE)[0].strip()
        prefix = re.sub(r'^\s*\d{1,2}[./-]\d{1,2}[./-]\d{2,4}\s*', '', prefix)
        legal = re.search(_LEGAL_FORM, normalize(prefix)) is not None
        window = lines[max(0, index - 1):index + 2]
        context = normalize(' '.join(window))
        score = (6 + 2 * legal + bool(re.search(_PHONE, context))
                 + bool(re.search(_ADDRESS, context)))
        # A detached legal form is not itself a merchant name.
        name_part = re.sub(_LEGAL_FORM, '', normalize(prefix)).strip(' ,.')
        candidates = [prefix] if name_part else [
            lines[neighbor] for neighbor in (index - 1, index + 1)
            if 0 <= neighbor < len(lines)
        ]
        for candidate in candidates:
            candidate = re.split(_TAX_LABEL + r'|\b(?:tlf|tel|telefono)\b|\bc/|\b(?:calle|avenida|avda)\b',
                                 candidate, maxsplit=1, flags=re.IGNORECASE)[0].strip(' ,')
            name, _ = infer_merchant([candidate])
            if name == 'Не найдено' or is_mall_like_name(name):
                continue
            if (score == 7 and not logos and not prefix
                    and 1 <= index <= 3 and index < len(header)
                    and candidate == lines[index - 1] and len(legal_rows) == 1
                    and candidate == legal_rows[0]
                    and not re.search(r'\d|' + _ADDRESS, normalize(candidate))
                    and re.search(r'\bdom\s*[.,]?\s*soc\b', normalize(line))
                    and re.search(r'\b\d{5}\b', normalize(line))):
                supported_boundary.append(name)
            if score > best_score:
                selected, best_score = name, score
    # Only the first three header rows compete, and only with an established
    # fiscal/legal header. A product list with fiscal details in the footer
    # must not gain this trade-name bonus.
    fiscal_header = any(re.search(_TAX_ID, normalize(line)) for line in header)
    legal_header = any(re.search(_LEGAL_FORM, normalize(line)) for line in header)
    if fiscal_header and legal_header:
        for index, line in enumerate(header[:3]):
            low = normalize(line)
            if (re.search(_TAX_LABEL, low) or re.search(_LEGAL_FORM, low)
                    or re.search(_ADDRESS, low)
                    or re.search(r'^(?:tel\w*|fax|c\.?p\.?|codigo|cod\.|factura|ticket)\b', low)
                    or re.search(r'\d', low)):
                continue
            name, _ = infer_merchant([line])
            if name == 'Не найдено' or is_mall_like_name(name):
                continue
            score = 11 - index
            if score > best_score:
                selected, best_score = name, score
    # Existing trade-name scores top out at 11. Only the independently supported
    # boundary owner may outrank them; ordinary score=7/ties stay unchanged.
    if len(supported_boundary) == 1 and best_score <= 11:
        selected = supported_boundary[0]
    if grouped_owner is not None and best_score <= 11 and not supported_boundary:
        selected = grouped_owner
    return selected
