"""Conservative line-item extraction shared by receipt diagnostics and persistence.

Amounts are printed line totals, NOT inferred unit prices. Confidence describes
rule certainty, not OCR probability. Source indices are zero-based in input lines.
"""
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
import re
import unicodedata
from receipt_item_services import service_kind
from receipt_item_structure import line_exclusion, aldi_tax_codes

from receipt_item_finance import build_financials, receipt_adjustment_kind


@dataclass
class ReceiptItem:
    raw_text: str
    name: str | None
    quantity: Decimal | None
    amount: Decimal | None
    source_lines: list[int]
    kind: str = 'product'
    quantity_unit: str | None = None
    confidence: str = 'medium'
    ambiguities: list[str] = field(default_factory=list)
    # Additive diagnostic fields; amount remains the original printed line amount.
    gross_amount: Decimal | None = None
    discount_amount: Decimal | None = None  # Signed deduction, not a positive saving.
    net_amount: Decimal | None = None
    discount_source_lines: list[int] = field(default_factory=list)
    finance_reasons: list[str] = field(default_factory=list)
    weighted_relationship: dict | None = None
    quantity_relationship: dict | None = None


@dataclass
class ItemExtraction:
    items: list[ReceiptItem]
    known_sum: Decimal
    receipt_total: Decimal | None
    difference: Decimal | None
    reconciled: bool | None
    warnings: list[str]
    financials: dict | None = None
    excluded_lines: list[dict] = field(default_factory=list)
    structural_evidence: list[dict] = field(default_factory=list)


def _normal(text):
    return ''.join(c for c in unicodedata.normalize('NFKD', text.lower()) if not unicodedata.combining(c))


def _decimal(text):
    text = text.replace(' ', '').replace('\u00a0', '')
    if ',' in text and '.' in text:
        if text.rfind(',') > text.rfind('.'):
            text = text.replace('.', '').replace(',', '.')
        else:
            text = text.replace(',', '')
    else:
        text = text.replace(',', '.')
    value = Decimal(text)
    if not value.is_finite():
        raise ValueError('Amount must be finite')
    return value


_MONEY = r'-?(?:\d{1,3}(?:[. ,\u00a0]\d{3})+|\d+)[.,]\d{2}'
# Attached unit suffix only. This classifies a token, never infers purchases/prices.
_PACKAGE_TOKEN = re.compile(r'\d+(?:[.,]\d+)?(?:kg|g|ml|cl|l|uds?)', re.I)


def _has_unassigned_money(text):
    packages = [m.span() for m in re.finditer(
        r'(?<![\w.,])' + _PACKAGE_TOKEN.pattern + r'(?![\w.,/])', text, re.I)]
    return any(not any(a <= m.start() and m.end() <= b for a, b in packages)
               for m in re.finditer(_MONEY, text))


_PRICE = re.compile(rf'(?<![\w.,])({_MONEY})\s*(?:€|EUR)?\s*(?:[A-C]|8)?\s*$', re.I)
_END = re.compile(r'^(?:e\*\s*)?(?:total\b|subtotal\b|tot\b|forma de pago|efectivo|cambio|entrega|tarjeta\b|visa\b|mastercard\b|tpv\b|contactless\b|iva\b|base imponible|base cuota|detalle.*impuesto|importe a (?:abonar|abunar))')
# The middle label is optional/uninterpreted. Only intact quantity/price/gross
# labels identify this table; a damaged description word is never corrected.
_UNIT_TABLE_HEADER = re.compile(r'^(?:unid\.?|cant(?:idad)?\.?)\s+(?:\S+\s+)?(?:precio|pvp)\s+(?:importe|total)(?:\s+€)?\s*$')
_HEADER = re.compile(r'^(?:descripcion\b|articulos\b|cant(?:idad)?\.?\s+articulo\b|articulo\s+cantidad\s+(?:_?(?:pvp|precio)(?:\s+(?:importe(?:\s+total)?|total))?|importe(?:\s+total)?)\s*$)|' + _UNIT_TABLE_HEADER.pattern)
_SERVICE = re.compile(r'^(?:dpto|.*codig[o0]|.*codi90|cif\b|n[. ]?i[. ]?f\b|es[b0-9]|calle\b|c/|avd|avda|tlf|t1f|tel\b|ticket\b|vendedor\b|soc[i1][o0]|registr|gracias|n[.ºo ]+document|pvp\b|eur\b|euros\b)')
# A standalone pack-size suffix, not a purchased quantity or arbitrary prose.
_PACK_SUFFIX = re.compile(r'^[1-9]\d{0,3}\s*hojas$', re.I)
_ARTICLE = re.compile(r'^\d{6,14}\s+')
_WEIGHT = re.compile(r'^(\d+(?:[.,]\d+)?)\s*(kg|g|ud|uds)?\s*[x×]\s*(\d+[.,]\d{2})\s*(?:EUR|€)?(?:/kg)?\s*$', re.I)


def extract_receipt_items(lines, total=None) -> ItemExtraction:
    """Extract explicit rows; never infer missing amounts or distribute the total."""
    source = list(lines)
    items, warnings = [], []
    in_table = False
    quantity_first = False
    explicit_table = False
    pending = []
    excluded, structural_evidence = [], []
    integer_details = []

    def emit(indices, name, amount, quantity=None, unit=None, kind='product', reasons=()):
        items.append(ReceiptItem('\n'.join(source[i] for i in indices), name, quantity,
                                 amount, list(indices), kind, unit,
                                 'low' if reasons else 'medium', list(reasons)))

    def flush_pending():
        for index in pending:
            emit([index], source[index].strip(), None, reasons=['missing_amount'])
        pending.clear()

    for index, raw in enumerate(source):
        text = raw.strip()
        normalized = _normal(text)
        if not text:
            continue
        # Only explicit detail grammar enters relationship handling. Other rows
        # retain Stage6G-1 exclusion behavior, including native-conflict abstention.
        from receipt_weight_relationship import DETAIL, ALDI_DETAIL, resolve
        from receipt_weight_relationship import INTEGER_SHAPE
        if INTEGER_SHAPE.fullmatch(text) and any(s.strip().upper()=='ALDI' for s in source[:4]):
            flush_pending()
            warnings.append(f'line {index}: integer_relationship_unproven')
            integer_details.append(index)
            continue
        legacy_weight = _WEIGHT.fullmatch(text)
        if (DETAIL.fullmatch(text) or (legacy_weight and legacy_weight[2] == 'kg')
                or (ALDI_DETAIL.fullmatch(text) and any(s.strip().upper()=='ALDI' for s in source[:4]))):
            parent = items[-1] if items and not pending else None
            relationship = resolve(lines,index,parent)
            if relationship:
                parent.weighted_relationship = relationship
                parent.source_lines.append(index)
                parent.raw_text += '\n' + raw
                excluded.append({'source_line':index,'raw_text':raw,'reason':'weighted_detail_bound_previous',
                                 'relationship':relationship,'financial_assignment':'explicit_printed_gross_only'})
            else:
                flush_pending()
                warnings.append(f'line {index}: weighted_relationship_unproven')
            continue
        guard = line_exclusion(lines, index)
        if guard:
            flush_pending()
            excluded.append({'source_line':index,'raw_text':raw,**guard})
            continue
        codes = aldi_tax_codes(lines,index)
        if codes:
            structural_evidence.append({'source_line':index,'tax_code_tokens':codes})
        metadata = service_kind(text)
        if metadata in ('total','tax','payment','footer'):
            if metadata == 'footer' and not in_table:
                following = next((s.strip() for s in source[index + 1:] if s.strip()), '')
                if _HEADER.search(_normal(following)):
                    continue  # Pre-table service metadata, not a completed item section.
            flush_pending()
            break
        if metadata == 'reference':
            flush_pending()
            continue
        if receipt_adjustment_kind(normalized):
            flush_pending()
            continue  # Receipt-level adjustments are not product rows.
        if _END.search(normalized):
            flush_pending()
            break  # Do not reinterpret taxes/payment/footer promotions as products.
        if _HEADER.search(normalized):
            flush_pending()
            in_table = True
            explicit_table = True
            quantity_first = bool(re.match(r'^cant(?:idad)?\.?\s+articulo\b', normalized))
            continue
        if _SERVICE.search(normalized) or re.search(r'\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{2}:\d{2}', text):
            flush_pending()
            continue
        if "/kg" in text.casefold() and _WEIGHT.fullmatch(text):
            warnings.append(f'line {index}: weighted_units_unproven')
            flush_pending()
            continue
        weight = _WEIGHT.fullmatch(text)
        if weight:
            if items and items[-1].kind == 'product' and items[-1].source_lines[-1] == index - 1:
                item = items[-1]
                if item.quantity is None:
                    item.quantity, item.quantity_unit = _decimal(weight[1]), weight[2] or 'units'
                    item.source_lines.append(index)
                    item.raw_text += '\n' + raw
                else:
                    warnings.append(f'line {index}: conflicting_quantity')
            else:
                warnings.append(f'line {index}: unattached_quantity')
            continue
        if re.match(r'^\d+(?:[.,]\d+)?\s*(?:kg|g|uds?)?\s*[x×]', normalized):
            warnings.append(f'line {index}: unreadable_quantity')
            flush_pending()
            continue
        if (explicit_table and pending and pending[-1] == index - 1 and _ARTICLE.match(text)
                and all(_ARTICLE.match(source[n].strip()) for n in pending[:-1])):
            from assistant_foundation.geometry_columns import multiline_detail
            proof = multiline_detail(lines, index)
            if proof:
                description = pending.pop()
                flush_pending()  # Earlier unresolved coded products retain UNKNOWN amounts.
                emit([description, index], source[description].strip(), proof['line_total'],
                     proof['purchase_quantity'], 'units' if proof['purchase_quantity'] is not None else None,
                     reasons=['possible_wrapped_description'])
                structural_evidence.append({'reason':'native_multiline_description_detail',
                                            'source_lines':[description,index], 'evidence':proof})
                in_table = True
                continue
        price = _PRICE.search(text)
        if not price:
            # Only immediate, short pack text after an explicit article+price row.
            # Do not cross blanks, metadata, discounts, weights or pending names.
            previous = items[-1] if items else None
            if (explicit_table and not pending and _PACK_SUFFIX.fullmatch(text)
                    and previous is not None and previous.kind == 'product'
                    and previous.name and previous.amount is not None and previous.amount > 0
                    and len(previous.source_lines) == 1
                    and previous.source_lines[-1] == index - 1
                    and _ARTICLE.match(source[index - 1].strip())):
                previous.name += ' ' + text
                previous.raw_text += '\n' + raw
                previous.source_lines.append(index)
                continue
            if in_table and any(c.isalpha() for c in text):
                pending.append(index)
            elif in_table and re.search(r'\d+[.,]\d', text):
                warnings.append(f'line {index}: unassigned_numeric_line')
            continue
        name = text[:price.start()].strip()
        reasons = []
        # Article-coded tables: an uncoded priced continuation is not a new
        # priced product merely because Vision grouped a neighbouring price here.
        coded_context = any(_ARTICLE.match(source[n].strip()) for previous in items
                            for n in previous.source_lines)
        if explicit_table and coded_context and not _ARTICLE.match(text) and metadata != 'discount':
            reasons.append('uncoded_price_in_article_table')
        kind = 'discount' if re.match(r'^(?:desc\.?|descuento\b|dto\b|discount\b)', normalized) else 'product'
        amount = _decimal(price[1])
        inline_quantity = re.search(r'\s+(\d+(?:[.,]\d+)?)\s*[x×]\s*(\d+[.,]\d{2})\s*$', name)
        quantity = unit = None
        if inline_quantity:
            quantity, unit = _decimal(inline_quantity[1]), 'units'
            if quantity * _decimal(inline_quantity[2]) != amount:
                reasons.append('quantity_price_mismatch')
            name = name[:inline_quantity.start()].strip()
        if _has_unassigned_money(name):
            emit([index], name or None, None, reasons=['multiple_amounts_no_column_mapping'])
            in_table = True
            continue
        # Department-store quantity and tax code: "NAME 1 C 3,95".
        q = re.search(r'(?:^|\s)(\d+)\s+[A-C]\s*$', name, re.I)
        if q:
            quantity, unit = Decimal(q[1]), 'units'
            name = name[:q.start()].strip()
        elif quantity_first:
            q = re.match(r'^(\d+)\s+(.+)$', name)
            if q:
                quantity, unit, name = Decimal(q[1]), 'units', q[2]
        name = re.sub(r'^\d{6,14}\s+', '', name).strip()  # Explicit article code.
        if not in_table and not name:
            warnings.append(f'line {index}: amount_outside_item_table')
            continue
        if quantity is None and not any(c.isalpha() for c in name):
            # A detached amount can be a subtotal, payment or lost product price.
            # Keep it unassigned rather than counting it as a product.
            warnings.append(f'line {index}: unassigned_amount')
            continue
        indices = [index]
        if pending:
            if (len(pending) == 1 and pending[0] == index - 1
                    and _ARTICLE.match(source[pending[0]].strip())
                    and not _ARTICLE.match(text) and kind == 'product'
                    and amount >= 0 and any(c.isalpha() for c in name)):
                indices = [pending[0], index]
                prefix = re.sub(r'^\d{6,14}\s+', '', source[pending[0]]).strip()
                name = (prefix + ' ' + name).strip()
                reasons.append('possible_wrapped_description')
                pending.clear()
            else:
                flush_pending()
        if not name:
            name = None
            reasons.append('missing_name')
        if not in_table:
            reasons.append('inferred_item_section')
        if kind == 'discount' and amount >= 0:
            # Never assume an omitted minus sign.
            amount = None
            reasons.append('discount_sign_unclear')
        emit(indices, name, amount, quantity, unit, kind, reasons)
        in_table = True
    flush_pending()
    # Resolve NEXT only after actual product candidates exist. No search beyond
    # the immediately preceding source row and no financial fields rewritten.
    from receipt_weight_relationship import resolve_next
    for item in items:
        if len(item.source_lines)!=1:
            continue
        index=item.source_lines[0]-1
        relationship=resolve_next(lines,index,item)
        if relationship:
            item.weighted_relationship=relationship
            warning=f'line {index}: weighted_relationship_unproven'
            if warning in warnings: warnings.remove(warning)
            excluded.append({'source_line':index,'raw_text':source[index],'reason':'weighted_detail_bound_next',
                             'relationship':relationship,'financial_assignment':'explicit_printed_gross_only'})
    from receipt_weight_relationship import resolve_integer_next
    for item in items:
        if len(item.source_lines)!=1 or item.weighted_relationship:
            continue
        index=item.source_lines[0]-1
        relationship=resolve_integer_next(lines,index,item)
        if relationship:
            item.quantity_relationship=relationship
            warning=f'line {index}: integer_relationship_unproven'
            if warning in warnings: warnings.remove(warning)
            excluded.append({'source_line':index,'raw_text':source[index],'reason':'integer_detail_bound_next',
                             'relationship':relationship,'financial_assignment':'explicit_printed_gross_only'})
    bound_integer={item.quantity_relationship['detail_line'] for item in items if item.quantity_relationship}
    for index in integer_details:
        if index not in bound_integer:
            excluded.append({'source_line':index,'raw_text':source[index],
                'reason':'integer_relationship_unproven','relationship':'unknown','financial_assignment':None})
    known_sum = sum((item.amount for item in items if item.amount is not None), Decimal('0'))
    try:
        receipt_total = _decimal(str(total)) if total is not None else None
    except (InvalidOperation, ValueError):
        raise ValueError('Receipt total must be a finite number') from None
    difference = known_sum - receipt_total if receipt_total is not None else None
    if not items:
        warnings.append('no_reliable_item_rows')
    if any(i.amount is None or i.ambiguities for i in items):
        warnings.append('incomplete_or_ambiguous_items')
    if receipt_total is None:
        warnings.append('receipt_total_unavailable')
    elif difference != 0:
        warnings.append('item_sum_mismatch')
    reconciled = None if receipt_total is None else bool(items) and difference == 0 and not warnings
    result = ItemExtraction(items, known_sum, receipt_total, difference, reconciled, warnings)
    result.excluded_lines = excluded
    result.structural_evidence = structural_evidence
    result.financials = build_financials(source, result)
    return result
