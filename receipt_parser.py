from categories import normalize_category
import re
from datetime import datetime
from receipt_models import ReceiptContext, ReceiptResult
from merchant_parser import infer_merchant, receipt_header, normalize, is_mall_like_name, select_merchant_candidate, product_category, canonicalize_merchant, recognized_header_owner

# --- СЛОВАРИ И ПРАВИЛА ---
KNOWN_CHAINS = [
    (r"\bsitval\b", "SITVAL", "transport"),
    (r"\bkbello\b", "Kbello", "beauty"),
    ('\\bprimor\\b', 'Primor', 'beauty'),
    ('\\bdruni\\b', 'Druni', 'beauty'),
    ('\\bdouglas\\b', 'Douglas', 'beauty'),
    ('\\bclarel\\b', 'Clarel', 'beauty'),
    ('\\barenal\\b', 'Arenal', 'beauty'),
    ('\\bkiko(?:\\s+milano)?\\b', 'KIKO Milano', 'beauty'),
    ('\\blove\\s+shopping(?:\\s+valencia)?\\b', 'Love Shopping Valencia', 'home'),
    ('\\baldi\\b', 'Aldi', 'groceries'),
    ('\\balcampo\\b', 'Alcampo', 'groceries'),
    ('\\beroski\\b', 'Eroski', 'groceries'),
    ('\\bcaprabo\\b', 'Caprabo', 'groceries'),
    ('\\bsupercor\\b', 'Supercor', 'groceries'),
    ('\\bhipercor\\b', 'Hipercor', 'groceries'),
    ('\\bahorramas\\b', 'Ahorramas', 'groceries'),
    ('\\bgadis\\b', 'Gadis', 'groceries'),
    ('\\bfroiz\\b', 'Froiz', 'groceries'),
    ('\\balimerka\\b', 'Alimerka', 'groceries'),
    ('\\bcoviran\\b', 'Coviran', 'groceries'),
    ('\\bcondis\\b', 'Condis', 'groceries'),
    ('\\bbonpreu\\b', 'Bonpreu', 'groceries'),
    ('\\besclat\\b', 'Esclat', 'groceries'),
    ('\\bbonarea\\b', 'Bonarea', 'groceries'),
    ('\\bhiperdino\\b', 'HiperDino', 'groceries'),
    ('\\bsuperdino\\b', 'SuperDino', 'groceries'),
    ('\\blupa\\b', 'Lupa', 'groceries'),
    ('\\bfamily\\s+cash\\b', 'Family Cash', 'groceries'),
    ('\\beconomy\\s+cash\\b', 'Economy Cash', 'groceries'),
    ('\\bsupeco\\b', 'Supeco', 'groceries'),
    ('\\bdialprix\\b', 'Dialprix', 'groceries'),
    ('\\bmasymas\\b', 'Masymas', 'groceries'),
    ('\\bveritas\\b', 'Veritas', 'groceries'),
    ('\\bametller\\s+origen\\b', 'Ametller Origen', 'groceries'),
    ('\\bspar\\b', 'Spar', 'groceries'),
    ('\\bcostco\\b', 'Costco', 'groceries'),
    ('\\bmakro\\b', 'Makro', 'groceries'),
    ('(?m)^\\s*(?:supermercados?\\s+)?dia(?:\\s+(?:market|supermercados?|retail|s\\.?\\s*a\\.?))?\\s*$', 'DIA', 'groceries'),
    ('(?m)^\\s*(?:supermercados?\\s+)?bm(?:\\s+supermercados?)?\\s*$', 'BM', 'groceries'),

    (r"\b(?:sephora|сефора)\b", "Sephora", "beauty"),
    (r"\b(?:decathlon|декатлон)\b", "Decathlon", "sports"),
    (r"new\s*style", "NEW STYLE", "home"),
    (r"\bcharter\b", "Charter", "groceries"),
    (r"\bconsum\b", "Consum", "groceries"),
    (r"primaprix", "Primaprix", "groceries"),
    (r"shopping\s+(?:center|house)", "Shopping Center Valencia", "home"),
    (r"(?:m\s*)?action\b", "Action", "home"),
    (r"popeyes?|plk\s*chicken", "Popeyes", "restaurants"),
    (r"mcdonald", "McDonald's", "restaurants"),
    (r"burger\s*king", "Burger King", "restaurants"),
    (r"kfc", "KFC", "restaurants"),
    (r"corte\s*ingl[eé]s?", "El Corte Inglés", "clothing"),
    (r"l[io]dl", "Lidl", "groceries"),
    (r"mercadona", "Mercadona", "groceries"),
    (r"carrefour", "Carrefour", "groceries"),
    (r"tangra", "Tienda Tangra", "groceries"),
    (r"rossmann", "Rossmann", "beauty"),
    (r"ruskniga", "RusKniga", "books")
]

# Category-only defaults for identities already selected and canonicalized.
# Keep these separate from KNOWN_CHAINS regexes: category knowledge must not
# recognize a new merchant or match a near-name. Existing product/sector
# evidence takes precedence over this fallback.
CANONICAL_MERCHANT_CATEGORY_DEFAULTS = {
    'C&A': 'clothing',
    'NIKE': 'clothing',
    'ADIDAS': 'clothing',
    'BAUHAUS': 'home',
    'LEROY MERLIN': 'home',
}

# Only mixed-assortment chains may override their generic category fallback.
MULTI_CATEGORY_CHAINS = {'El Corte Inglés', 'Action', 'Alcampo', 'Carrefour',
                        'Hipercor', 'Costco', 'Makro', 'Primaprix'}

# --- ПАРСЕР ЧЕКОВ ---
def parse_receipt(lines, fallback_date=None, merchant_lookup=None, *, context: ReceiptContext | None = None) -> ReceiptResult:
    if not lines:
        return ReceiptResult(merchant="Не найдено", category="other", total=0.0, date=fallback_date)

    source_lines = lines
    logo_candidates = getattr(lines, "logo_candidates", [])
    # Нормализуем разделители тысяч до поиска денежных значений.
    lines = [re.sub(r"(?<!\d)(\d{1,3}(?:[. \u00a0]\d{3})+),([0-9]{2})(?!\d)",
                    lambda m: re.sub(r"[. \u00a0]", "", m[1]) + "," + m[2], line) for line in lines]
    lines = [re.sub(r"(?<!\d)(\d{1,3}(?:,\d{3})+)\.([0-9]{2})(?!\d)",
                    lambda m: m[1].replace(",", "") + "." + m[2], line) for line in lines]
    full_text = "\n".join(lines)
    full_lower = full_text.lower()

    # 1. Бренд и категория
    company = None
    category = None
    # Читаемая крупная надпись имеет приоритет над реквизитами и фоном.
    valid_logos = [logo for logo in logo_candidates
                   if infer_merchant([logo])[0] != "Не найдено"
                   and not any(normalize(line).startswith(normalize(logo.strip()))
                               and re.search(r'\d+[.,]\d{2}', line)
                               for line in lines)]
    merchant_candidate = select_merchant_candidate(lines, valid_logos, source_lines=source_lines)
    owner_candidate = recognized_header_owner(
        lines, valid_logos, merchant_candidate, (pattern for pattern, _, _ in KNOWN_CHAINS))
    if owner_candidate is not None:
        merchant_candidate = owner_candidate
    merchant_lines = [merchant_candidate, *lines] if merchant_candidate else lines
    brand_header = merchant_candidate if merchant_candidate else "\n".join(receipt_header(lines))
    # Confirmed by the user: this terminal and location identify airport parking.
    header_text = normalize("\n".join(receipt_header(lines)))
    if re.search(r'\bcajeros\s+auto\s+p1\b', header_text) and re.search(r'\bmanises\b', header_text):
        company, category = "CAJEROS AUTO P1", "transport"
    for pattern, brand, cat in KNOWN_CHAINS:
        if company:
            break
        if re.search(pattern, normalize(brand_header)):
            company, category = brand, cat
            matching_lines = [line for line in brand_header.splitlines() if re.search(pattern, normalize(line))]
            if matching_lines and all(is_mall_like_name(line) for line in matching_lines):
                company = infer_merchant(merchant_lines)[0]
            break

    if not company:
        company, category = infer_merchant(merchant_lines, language=context.language if context else None)
        if company != "Не найдено" and merchant_lookup is not None:
            online_category = merchant_lookup(company)
            if online_category:
                category = online_category

    canonical_company = canonicalize_merchant(company, lines)
    if category == 'other':
        category = CANONICAL_MERCHANT_CATEGORY_DEFAULTS.get(canonical_company, category)

    # Department/mixed-assortment chains have a fallback, not a product identity.
    if company in MULTI_CATEGORY_CHAINS:
        from receipt_items import extract_receipt_items
        item_names = [item.name for item in extract_receipt_items(lines).items
                      if item.kind == 'product' and item.name]
        item_category = product_category(item_names)
        if item_category:
            category = item_category

    # 2. Поиск даты
    def validated_date(year, month, day):
        try:
            return datetime(year, month, day).strftime("%Y-%m-%d")
        except ValueError:
            return None

    receipt_date = None
    SPANISH_MONTHS = {
        'ene': 1, 'feb': 2, 'mar': 3, 'abr': 4, 'may': 5, 'jun': 6,
        'jul': 7, 'ago': 8, 'sep': 9, 'set': 9, 'oct': 10, 'nov': 11, 'dic': 12
    }
    # Frozen OCR can confuse the final l in jul with 1; accept only this
    # complete month token, without rewriting OCR or arbitrary digits.
    month_regex = r'(?:(?:ene|feb|mar|abr|may|jun|jul|ago|sep|set|oct|nov|dic)[a-z]*|ju1)'
    SEP = r'[./\-\\\s•·–—~_]+'

    # Collect non-overlapping dates in every supported format before ranking.
    date_pattern = re.compile(
        rf'(?<!\d)(?:'
        rf'(?P<iso>20[2-3][0-9]{SEP}[01]?[0-9]{SEP}[0-3]?[0-9])|'
        rf'(?P<text>(?<!\w)[0-3]?[0-9]{SEP}{month_regex}{SEP}(?:20[2-3][0-9]|[2-3][0-9])(?!\w))|'
        rf'(?P<numeric>[0-3]?[0-9]{SEP}[01]?[0-9]{SEP}(?:20[2-3][0-9]|[2-3][0-9]))'
        rf')(?!\d)'
    )
    clean_lines = [re.sub(
        r"(?<!\d)([0-3]?\d[./-][01]?\d[./-](?:20\d{2}|\d{2}))(?=(?:[01]\d|2[0-3]):[0-5]\d(?!\d))",
        r"\1 ", normalize(line.strip()),
    ) for line in lines]
    matches_by_line = [list(date_pattern.finditer(line)) for line in clean_lines]
    expiry_pattern = (r'\b(?:caduc\w*|vencimiento|vence\w*)\b|\bvalido\s+hasta\b|'
                      r'\b(?:oferta|promocion|fidelidad|loyalty)\b.{0,40}\bhasta\b')
    time_pattern = r'(?<!\d)(?:[01]\d|2[0-3]):[0-5]\d(?!\d)'
    fiscal_pattern = r'\b(?:cif|nif|caja|cajero|ticket|operacion|transaccion|terminal)\b'
    date_candidates = []
    for index, matches in enumerate(matches_by_line):
        for position, match in enumerate(matches):
            parts = re.split(SEP, match.group())
            if match.lastgroup == 'iso':
                year, month, day = map(int, parts)
            elif match.lastgroup == 'text':
                month_token = 'jul' if parts[1] == 'ju1' else parts[1][:3]
                day, month, year = int(parts[0]), SPANISH_MONTHS[month_token], int(parts[2])
            else:
                day, month, year = map(int, parts)
            if year < 100:
                year += 2000
            candidate = validated_date(year, month, day)
            if candidate is None:
                continue
            # Separate contexts when one OCR row contains multiple dates.
            left = matches[position - 1].end() if position else 0
            right = matches[position + 1].start() if position + 1 < len(matches) else len(clean_lines[index])
            prefix = clean_lines[index][left:match.start()]
            suffix = clean_lines[index][match.end():right]
            local = prefix + ' ' + suffix
            # Do not borrow another date's expiry label or transaction evidence.
            neighbors = ' '.join(clean_lines[j] for j in (index - 1, index + 1)
                                 if 0 <= j < len(lines) and not matches_by_line[j])
            score = 6 * bool(re.search(time_pattern, local))
            score += 3 * bool(re.search(time_pattern, neighbors))
            score += 3 * bool(re.search(fiscal_pattern, local))
            score += 2 * bool(re.search(fiscal_pattern, neighbors))
            score += 2 * bool(re.search(r'\b(?:fecha|date|дата)\b', prefix))
            expiry_context = prefix + (' ' + suffix if position + 1 == len(matches) else '')
            score -= 20 * bool(re.search(expiry_pattern, expiry_context))
            score -= 12 * bool(re.search(expiry_pattern, neighbors))
            # Preserve established traversal preference only as a tie-breaker.
            order = index if company == "Rossmann" else -index
            date_candidates.append((score, order, -match.start(), candidate))

    receipt_date = max(date_candidates)[3] if date_candidates else fallback_date

    # 3. Поиск суммы
    total_val = None
    money_pattern = r'(?<![\w.,+-])(-?\d+[.,]\d{2})(?![\w.,]|\s*%)'
    excluded_context = (
        r'\b(?:ahorr\w*|descont\w*|descuento\w*|acumul\w*|saldo|fidelidad|loyalty|'
        r'cambio|efectivo|tarjeta|visa|mastercard|cash|change|entregado|contado|subtotal)\b|'
        r'\b(?:num(?:ero)?\.?\s+(?:total\s+)?(?:art\w*|productos?|unidades)|'
        r'(?:total|tot)\s+(?:de\s+)?(?:art\w*|productos?|unidades)|'
        r'(?:art\w*|productos?|unidades)\s+(?:total|tot))\b'
    )
    STRICT_BAD = [r'\biva\b', r'\bcuota\b', r'\bbase\b', r'\bimpuesto\b',
                  r'\btasa\b', r'pl[aá]sticos', r'ley\s*7/2022']

    def is_strictly_bad(text):
        low = normalize(text)
        # Percentage rows are rates/adjustments, not receipt monetary totals.
        # This also guards detached borrowing from a coalesced tax-table header.
        if '%' in low:
            return True
        # Tax-inclusive totals remain valid; this never exempts savings/payment.
        if re.search(excluded_context, low):
            return True
        if "incluido" in low or "incl" in low:
            return False
        return any(re.search(pattern, low) for pattern in STRICT_BAD)

    def excluded_neighbor(index):
        # A detached amount still belongs to an immediately preceding label.
        return index > 0 and not re.search(money_pattern, lines[index - 1]) and is_strictly_bad(lines[index - 1])

    total_candidates = []
    for index, line in enumerate(lines):
        # Vision can coalesce a purchase total and payment row. Evaluate only
        # the fiscal prefix when it already contains an explicit monetary value.
        payment = re.search(r'\b(?:efectivo|cash|entregado|cambio|change|tarjeta|visa|mastercard)\b',
                            line, re.IGNORECASE)
        if payment:
            prefix = line[:payment.start()]
            if re.search(r'\b(?:total|tot)\b', normalize(prefix)) and re.search(money_pattern, prefix):
                line = prefix
        low = normalize(line)
        if is_strictly_bad(line):
            continue
        strong = re.search(r'\ba\s+pagar\b|\bimporte\s+total\b|\btotal\s+(?:factura|compra)\b|\btomar\s+total\b|^\s*importe\s+de\s+compra\s*:', low)
        marker = re.search(r'\b(?:total|tot)\b', low)
        if not (strong or marker):
            continue
        amounts = re.findall(money_pattern, line)
        if amounts:
            # Monetary digits are required: a bare TOT is not enough.
            total_candidates.append((30 if strong else 20, -index,
                                     float(amounts[-1].replace(',', '.'))))
        elif marker and marker.group() == 'total':
            for offset in (1, -1, 2):
                neighbor_index = index + offset
                if not 0 <= neighbor_index < len(lines):
                    continue
                neighbor = lines[neighbor_index].strip()
                if is_strictly_bad(neighbor) or excluded_neighbor(neighbor_index):
                    continue
                # Borrow only a standalone monetary value, never a product price.
                match = re.fullmatch(r'(?:€\s*)?(-?\d+[.,]\d{2})\s*(?:EUR|€)?', neighbor, re.IGNORECASE)
                if match:
                    total_candidates.append((30 if strong else 10, -index, float(match[1].replace(',', '.'))))
                    break
    # A later printed total following a receipt-level adjustment is payable,
    # not the earlier merchandise total. Do not calculate from the adjustment:
    # its digits may be damaged even when the subsequent total is legible.
    adjustment_label = r'^\s*(?:saldo\s+descontado|descuento\s+(?:total|ticket|compra)|dto\.?\s+(?:total|ticket|compra))\b'
    settlement_boundary = r'\b(?:efectivo|tarjeta|visa|mastercard|contado|cash|cambio|change|entrega(?:do)?|iva|cuota|base|fidelidad)\b'
    ranked_totals = []
    for score, order, value in total_candidates:
        index = -order
        prior = [c for c in total_candidates if c[0] >= 20 and 0 < index + c[1] <= 6]
        for _, previous_order, _ in prior:
            between = [normalize(line) for line in lines[-previous_order + 1:index]]
            if (any(re.search(adjustment_label, line) for line in between)
                    and not any(re.search(settlement_boundary, line) for line in between)):
                score = max(score, 40)
                break
        ranked_totals.append((score, order, value))
    if ranked_totals:
        total_val = max(ranked_totals)[2]

    if total_val is None and company == "McDonald's":
        eur_val = None
        cambio_val = None
        for line in lines:
            low = line.lower().strip()
            if re.match(r'^eur\b', low) or "eur " in low:
                m = re.findall(r'(-?[0-9]+[.,][0-9]{2})', line)
                if m:
                    eur_val = float(m[-1].replace(',', '.'))
            elif "cambio" in low:
                m = re.findall(r'(-?[0-9]+[.,][0-9]{2})', line)
                if m:
                    cambio_val = float(m[-1].replace(',', '.'))

        if eur_val is not None and cambio_val is not None and eur_val > cambio_val:
            total_val = round(eur_val - cambio_val, 2)

        if total_val is None:
            for idx, line in enumerate(lines):
                low = line.lower()
                if "tomar" in low or "toma total" in low:
                    sub_block = " ".join(lines[idx : min(len(lines), idx + 3)])
                    nums = re.findall(r'\b(-?[0-9]+[.,][0-9]{2})\b', sub_block)
                    floats = [float(n.replace(',', '.')) for n in nums if float(n.replace(',', '.')) not in (10.0, 0.0)]
                    if floats:
                        candidates = [f for f in floats if f >= 1.0]
                        total_val = min(candidates[0], candidates[1]) if len(candidates) >= 2 else floats[0]
                        break

    if total_val is None:
        # Card slips may print only a standalone amount followed by EUR.
        standalone = []
        for index, line in enumerate(lines):
            if excluded_neighbor(index):
                continue
            match = re.fullmatch(r'\s*(-?\d+[.,]\s*\d{2})\s*(?:EUR|€)\s*', line, re.IGNORECASE)
            if match:
                standalone.append(float(re.sub(r'\s+', '', match[1]).replace(',', '.')))
        if len(standalone) == 1:
            total_val = standalone[0]

    if total_val is None:
        for index in reversed(range(len(lines))):
            line = lines[index]
            if is_strictly_bad(line) or excluded_neighbor(index):
                continue
            m = re.findall(r'€\s*' + money_pattern, line)
            if m:
                total_val = float(m[-1].replace(',', '.'))
                break

    if total_val is None:
        total_val = 0.0

    if receipt_date:
        try:
            datetime.strptime(receipt_date, "%Y-%m-%d")
        except ValueError:
            receipt_date = None
    return ReceiptResult(merchant=canonical_company, category=normalize_category(category), total=total_val, date=receipt_date)
