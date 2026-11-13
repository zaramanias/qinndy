"""Explainable field checks, not OCR probabilities or human approval."""
import re
from decimal import Decimal, ROUND_HALF_UP
from assistant_foundation.quantities import parse

VERSION = 'verification-v9-native-unit-table'


def _compatible_unit_legacy(table, legacy):
    """Compose only the same already validated native fields/current header."""
    if not table or not legacy or not table['description_known']:
        return False
    proof, old = table['provenance'], legacy['evidence']
    def same(a, b):
        if a is None or b is None:
            return a is b
        if not isinstance(a, dict) or not isinstance(b, dict):
            return False
        ab, bb = a.get('bbox', a), b.get('bbox', b)
        return (isinstance(ab, dict) and isinstance(bb, dict)
            and all(a.get(k) == b.get(k) for k in ('source_index', 'span', 'text'))
            and all(k in ab and k in bb and ab[k] == bb[k] for k in ('x','y','width','height')))
    shared = table['shared_financial_fields']
    gross = shared.get('gross', {}).get('value', table['gross'])
    price = shared.get('unit_price', {}).get('value', table['unit_price'])
    headers = [proof['description_header'], *proof['headers'][1:]]
    return (old['anchor_source'] == proof['anchor_source']
        and len(old['headers']) == len(headers)
        and all(same(a, b) for a, b in zip(old['headers'], headers))
        and table['quantity'] is not None and legacy['purchase_quantity'] == table['quantity']
        and same(old['quantity'], proof['quantity'])
        and gross is not None and legacy.get('printed_line_total', legacy.get('line_total')) == gross
        and same(old['total'], shared.get('gross', {}).get('evidence', proof['total']))
        and same(old.get('unit_price'), shared.get('unit_price', {}).get('evidence', proof['unit_price']))
        and bool(legacy.get('arithmetic_conflict')) == table['arithmetic_conflict']
        and (table['arithmetic_conflict'] or legacy.get('unit_price') == price))


def _non_product_reason(text):
    """Narrow labels, not fuzzy matching arbitrary product names."""
    text = (text or '').strip().casefold()
    rules = {
        'coupon_label': r'^(?:cup[oó]n|coupon|supon)(?:\s|$)',
        'welcome_discount': r'^(?:(?:ms|\d+)\s+)?(?:wel\s*come|hel\s*come)\s+\d+(?:[.,]\d+)?\s*%',
        'unit_price_attribute': r'^precio\s+unitario(?:\s|$)',
        'excise_tax_label': r'^estatales\s*\(general\s+y\s+especial\)',
        'future_credit_label': r'^acumulas?\s+(?:al|a\s+tu)\s+cheque\b',
    }
    return next((reason for reason, pattern in rules.items() if re.search(pattern, text)), None)


def _amount_conflict(item, extraction, lines):
    """Grouped OCR has no per-row geometry: abstain on conflicting column evidence.

    Never repair a price or allocate an adjacent number. A missing unrelated
    product or a receipt-total mismatch alone does not trigger this guard.
    """
    if not item.source_lines:
        return None
    # One detached price may belong to a missing product; it is not enough.
    # A separate multi-price row conflicts with an already assigned amount.
    end = max(item.source_lines)
    money = r'\d+[.,]\d{2}'
    if end + 1 < len(lines) and re.fullmatch(
            rf'\s*{money}(?:\s+{money})+\s*', lines[end + 1]):
        return 'adjacent_unassigned_amounts'
    column_header = any(re.search(r'\bPVP\b.*\bEUROS?\b', line, re.I)
                        for line in lines[:min(item.source_lines)])
    if column_header:
        for other in extraction.items:
            if (other is not item and 'multiple_amounts_no_column_mapping' in other.ambiguities
                    and any(abs(a - b) == 1 for a in item.source_lines for b in other.source_lines)):
                return 'adjacent_unmapped_price_columns'
    return None


def verify(item, extraction, lines, *, normalized_product=None, corrections=None):
    # corrections is reserved for trusted server-side edits, never receipt/model input.
    corrections = corrections or {}
    fields = {}
    def mark(field, value, ok, reason):
        fields[field] = {'value':value, 'status':('verified' if ok else 'extracted' if value is not None else 'unknown'),
                         'reason':reason}
    from receipt_item_services import service_kind
    noisy_name = bool(re.search(r'[а-яА-Я]', item.name or '') and re.search(r'[a-zA-Z]', item.name or ''))
    from receipt_item_structure import exclusion, quantity_is_tax_code
    structural_guard = exclusion(item.raw_text)
    non_product = _non_product_reason(item.name) or (structural_guard['reason'] if structural_guard else None)
    structural = not non_product and not item.ambiguities and item.confidence != 'low' and not service_kind(item.name or '') and not noisy_name
    quantity_conflict = any('conflicting_quantity' in w for w in extraction.warnings)
    mark('name',item.name,bool(item.name) and structural,'explicit_item_structure' if structural else non_product or 'extractor_ambiguity')
    mark('purchase_quantity',item.quantity,structural and not quantity_conflict and item.quantity is not None and item.quantity > 0,
         'explicit_quantity' if item.quantity is not None else 'quantity_not_printed')
    candidate = parse(item.name or '')
    mark('pack',{'count':candidate['pack_count'],'size':candidate['unit_size'],'unit':candidate['unit_size_unit']}
         if candidate['unit_size'] is not None else None, structural and candidate['unit_size'] is not None,
         'unambiguous_size_grammar' if candidate['unit_size'] is not None else 'no_unique_size')
    finances=extraction.financials or {}
    excluded_money = any(re.search(r'(?<![\w.,])\d+[.,]\d{2}(?!\d)',r['raw_text'])
                         for r in getattr(extraction,'excluded_lines',[])
                         if r['reason'] not in ('standalone_weighted_detail','weighted_detail_bound_previous','weighted_detail_bound_next','weighted_relationship_unproven','integer_detail_bound_next'))
    overcount = finances.get('unallocated_amount') is not None and finances['unallocated_amount'] < 0
    global_adjustment = any(r['kind'] in ('receipt_discount','balance_redemption') for r in finances.get('records',[]))
    amount_conflict = _amount_conflict(item, extraction, lines)
    net_ok=not excluded_money and not amount_conflict and structural and item.net_amount is not None and not item.finance_reasons and not overcount and not global_adjustment
    mark('line_total',item.net_amount,net_ok,
         'explicit_net_no_financial_conflict' if net_ok else non_product or amount_conflict or ('unresolved_excluded_monetary_evidence' if excluded_money else 'financial_conflict_or_unallocated_receipt_adjustment'))
    # Currency must be actually printed; never assume EUR from the store or app.
    currency='EUR' if any(re.search(r'€|\bEUR(?:OS?)?\b',line,re.I) for line in lines) else None
    other=any(re.search(r'\b(?:USD|GBP|CHF)\b|[$£]',line,re.I) for line in lines)
    mark('currency',currency,currency is not None and not other,'explicit_currency' if not other else 'currency_conflict')
    prices=[]
    for index in item.source_lines:
        for match in re.finditer(r'(\d+(?:[.,]\d+)?)\s*(?:kg|g|uds?)?\s*[x×]\s*(\d+[.,]\d{2})(?!\d)',lines[index],re.I):
            prices.append((Decimal(match[1].replace(',','.')),Decimal(match[2].replace(',','.'))))
    arithmetic = len(prices)==1 and item.gross_amount is not None and (
        prices[0][0]*prices[0][1]).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)==item.gross_amount
    mark('unit_price',prices[0][1] if len(prices)==1 else None,structural and arithmetic,'quantity_times_price_matches_gross' if arithmetic else 'no_unique_consistent_price')
    if prices and not arithmetic:
        for key in ('purchase_quantity','line_total'):
            fields[key]['status']='ambiguous'; fields[key]['reason']='quantity_price_mismatch'
    # Financial evidence is independent of name/normalization/package verification.
    from assistant_foundation.geometry_columns import evidence, measured_volume, unit_table_header, native_unit_columns
    geometry_rejections = []
    table_header = unit_table_header(lines, min(item.source_lines)) if item.source_lines else None
    table_proof = (native_unit_columns(item, lines, table_header)
                   if table_header is not None and not corrections and not non_product else None)
    measured = measured_volume(item, lines) if not corrections and not non_product else None
    column_evidence = (None if measured or table_header is not None else evidence(item, lines,
        forbidden_name=lambda name: _non_product_reason(name) or service_kind(name),
        diagnostics=geometry_rejections, allow_partial=True))
    unit_legacy = False
    # None is a failed safety gate, never a reason to try legacy. Only a successful
    # proof with explicitly validated shared fields permits representation fallback.
    if table_proof and table_proof['shared_financial_fields'] and not measured:
        candidate = evidence(item, lines,
            forbidden_name=lambda name: _non_product_reason(name) or service_kind(name),
            diagnostics=geometry_rejections, allow_partial=True, validated_unit_table=True)
        if _compatible_unit_legacy(table_proof, candidate):
            column_evidence, unit_legacy = candidate, True
    if column_evidence and quantity_is_tax_code(lines,item.source_lines,column_evidence.get('evidence',{}).get('quantity')):
        geometry_rejections.append('aldi_iva_code_not_quantity')
        mark('purchase_quantity',None,False,'aldi_iva_code_not_quantity')
        column_evidence = None
    partial_columns_ok = (column_evidence and column_evidence.get('arithmetic_conflict')
        and not non_product and not quantity_conflict
        and set(item.ambiguities) <= {'multiple_amounts_no_column_mapping'})
    if partial_columns_ok:
        mark('purchase_quantity',column_evidence['purchase_quantity'],True,column_evidence['reason'])
        mark('printed_line_total',column_evidence['printed_line_total'],True,'printed_gross_not_net')
        fields['printed_line_total']['provenance']=column_evidence['evidence']
        mark('unit_price',None,False,'quantity_price_mismatch')
        mark('line_total',item.net_amount,False,'quantity_price_mismatch')
    financial_columns_ok = (column_evidence and not column_evidence.get('arithmetic_conflict') and not non_product and not quantity_conflict
        and not overcount and not excluded_money and not global_adjustment and not item.discount_source_lines
        and set(item.ambiguities) <= {'multiple_amounts_no_column_mapping'}
        and not any('discount' in reason for reason in item.finance_reasons))
    if financial_columns_ok:
        for field in ('purchase_quantity', 'unit_price', 'line_total'):
            if field in column_evidence:
                mark(field, column_evidence[field], True, column_evidence['reason'])
    from assistant_foundation.product_matching import product_key
    normalized_product = normalized_product or product_key(item.name)
    mark('normalized_product',normalized_product,structural and normalized_product is not None,'exact_reviewed_alias' if normalized_product else 'no_reviewed_alias')
    for key,edit in corrections.items():
        if key not in fields or not edit.get('source'):
            raise ValueError('Correction needs a known field and provenance')
        fields[key]={'value':edit['value'],'status':'user-corrected','reason':edit['source']}
    def trusted(key): return fields[key]['status'] in ('verified','user-corrected')
    name=fields['name']['value'] or ''
    # Package edits need their own structured computation contract; reject until implemented.
    if 'pack' in corrections:
        raise ValueError('Package corrections are not supported yet')
    if table_header is not None and not corrections:
        proof = table_proof or {}
        for key, value in [('purchase_quantity', proof.get('quantity')),
                           ('unit_price', proof.get('unit_price')),
                           ('printed_line_total', proof.get('gross'))]:
            if value is None and unit_legacy:
                if key == 'unit_price' and financial_columns_ok and key in column_evidence:
                    fields[key]['provenance'] = column_evidence['evidence']
                    continue
                if key == 'printed_line_total' and (financial_columns_ok or partial_columns_ok):
                    mark(key, column_evidence.get('printed_line_total', column_evidence.get('line_total')),
                         True, 'legacy_native_printed_gross')
                    fields[key]['provenance'] = column_evidence['evidence']
                    continue
            mark(key, value, value is not None, 'native_unit_table' if value is not None else 'native_unit_field_not_proven')
            if table_proof:
                fields[key]['provenance'] = table_proof['provenance']
        # Preserve independently established net only when the actual gross column
        # agrees. A lone printed price must never become a payable line amount.
        if unit_legacy and financial_columns_ok:
            fields['line_total']['provenance'] = column_evidence['evidence']
        elif (not table_proof or proof['gross'] is None or proof['arithmetic_conflict']
                or not proof['description_known'] or item.net_amount != proof['gross']):
            mark('line_total', None, False, 'native_unit_payable_net_not_proven')
        if not table_proof or not proof['description_known']:
            mark('name', item.name, False, 'unrecognized_description_header')
            for key in ('pack', 'normalized_product'):
                mark(key, fields[key]['value'], False, 'native_description_not_proven')
        if proof.get('quantity') is not None:
            mark('quantity_semantics', 'purchase_line_units', True, 'native_unit_table')
    if measured:
        # Independently proven measurement/gross do not authorize payable net.
        mark('purchase_quantity', measured['quantity'], True, 'native_measured_volume')
        fields['purchase_quantity'].update(unit='l', provenance=measured['provenance'])
        mark('printed_line_total', measured['gross'], True, 'printed_gross_not_net')
        fields['printed_line_total']['provenance'] = measured['provenance']
        mark('line_total', None, False, 'measured_payable_net_not_proven')
        mark('unit_price', None, False, 'measured_rate_is_not_each_price')
        mark('quantity_semantics', 'measured_volume', True, 'native_measured_volume')
    trusted_fields=[target for field,target in [('purchase_quantity','purchase_quantity'),('pack','package'),
                    ('line_total','line_total'),('currency','currency')] if trusted(field)]
    parsed=parse(name,purchase_quantity=fields['purchase_quantity']['value'],purchase_unit=('l' if measured else 'units' if table_header is not None or financial_columns_ok or partial_columns_ok else item.quantity_unit),
                 line_total=fields['line_total']['value'],currency=fields['currency']['value'],
                 trusted_fields=trusted_fields,source=VERSION)
    for field,cap,value in [('volume','volume',parsed['total_volume']),('weight','weight',parsed['total_weight'])]:
        mark(field,value,parsed['eligibility'][cap],'derived_from_verified_inputs' if value is not None else 'insufficient_verified_inputs')
    if measured:
        fields['volume']['provenance'] = measured['provenance']
        fields['unit_price_by_volume'] = dict(value=measured['rate'], unit='EUR/l',
            status='verified' if measured['rate'] is not None else 'unknown',
            reason=measured['rate_reason'], provenance=measured['provenance'])
    relationship = getattr(item,'weighted_relationship',None)
    if relationship:
        evidence=relationship['provenance']
        weighted_reason='native_weighted_'+relationship['direction']
        mark('weight',Decimal(relationship['weight_kg']),True,weighted_reason)
        fields['weight']['provenance']=evidence
        fields['weight']['unit']='kg'
        fields['unit_price_by_weight']={'value':Decimal(relationship['rate_eur_per_kg']),'unit':'EUR/kg',
            'status':'verified','reason':weighted_reason,'provenance':evidence}
        fields['printed_line_total']={'value':Decimal(relationship['printed_line_total']),'status':'verified',
            'reason':'printed_gross_not_net','provenance':evidence}
        mark('unit_price',None,False,'weighted_rate_is_not_each_price')
        fields['quantity_semantics']={'value':'weighted_product','status':'verified','reason':weighted_reason}
        parsed['total_weight']=Decimal(relationship['weight_kg'])
        parsed['eligibility']['weight']=True
        # Existing net/spend guards stay authoritative; printed gross is separate.
    quantity_relationship=getattr(item,'quantity_relationship',None)
    if quantity_relationship:
        evidence=quantity_relationship['provenance']
        quantity=Decimal(quantity_relationship['purchase_quantity'])
        each_price=Decimal(quantity_relationship['unit_price'])
        for key,value in [('purchase_quantity',quantity),('unit_price',each_price),
                          ('printed_line_total',Decimal(quantity_relationship['printed_line_total']))]:
            mark(key,value,True,'native_aldi_integer_next' if key!='printed_line_total' else 'printed_gross_not_net')
            fields[key]['provenance']=evidence
        fields['quantity_semantics']={'value':'purchase_line_units','status':'verified',
                                     'reason':'native_aldi_integer_next','provenance':evidence}
        # Deliberately after independent package/physical calculations. This stage
        # must not turn N into volume, weight, pack count or physical item count.
        parsed['purchase_quantity']=quantity
        parsed['purchase_unit']='pcs'
        parsed['total_quantity']=quantity  # purchased line units, not contained physical count
        parsed['confidence']['purchase_quantity']='confirmed'
        parsed['reasons']=[r for r in parsed['reasons'] if r!='purchase_quantity_unknown_or_untrusted']
        parsed['unit_price']=each_price
        parsed['eligibility']['purchased_units']=True
    parsed['eligibility']['search']=trusted('name')
    if financial_columns_ok and 'unit_price' in column_evidence:
        parsed['unit_price']=fields['unit_price']['value']
    if table_header is not None and not corrections:
        parsed['unit_price'] = fields['unit_price']['value']  # Printed, never gross / quantity.
    parsed['verification']=fields
    parsed['signals']={'confidence':item.confidence,'ambiguities':item.ambiguities,
                       'finance_reasons':item.finance_reasons,'receipt_reconciled':finances.get('net_reconciled'),
                       'receipt_warnings':extraction.warnings,
                       'financial_columns':column_evidence if financial_columns_ok or partial_columns_ok else None,
                       'geometry_rejections':geometry_rejections}
    if measured:
        parsed['signals']['measured_columns'] = measured['provenance']
    if table_proof:
        parsed['signals']['native_unit_columns'] = table_proof['provenance']
    parsed['verification_version']=VERSION
    return parsed
