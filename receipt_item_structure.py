"""Conservative receipt structure guards. No merchant lookup, gold or storage access."""
import re
from decimal import Decimal, ROUND_HALF_UP

_EXCLUSIONS = (
    ('excise_tax', r'^(?:Imp\.\s*especiales\b|Estatales\s*\(general\s+y\s+especial\))'),
    ('loyalty_credit', r'^Acumulas?\s+(?:al|a\s+tu)\s+cheque\b'),
    ('customer_identifier', r'^(?:NIE\s+)?Socio[- ]Cliente\b'),
    ('unit_price_detail', r'^Precio\s+unitario(?:\s|:|$)'),
    ('statutory_plastic_fee', r'^Productos\s+Pl[aá]sticos\s*\(Ley\b'),
)
_WEIGHTED = re.compile(r'^(\d+[.,]\d+)\s+kg\s+(?:[x×]\s*)?(\d+[.,]\d{2})\s+(?:€|EUR)/kg\s+(\d+[.,]\d{2})$', re.I)


def exclusion(text, *, native_text=None):
    """No parent assignment; standalone weighted rows require all three printed values."""
    text = text.strip()
    for reason, pattern in _EXCLUSIONS:
        if re.search(pattern, text, re.I):
            return {'reason':reason, 'relationship':'unknown', 'financial_assignment':None}
    match = _WEIGHTED.fullmatch(text)
    if not match or (native_text is not None and native_text != text):
        return None
    weight, rate, total = (Decimal(x.replace(',', '.')) for x in match.groups())
    if weight <= 0 or rate < 0 or (weight*rate).quantize(Decimal('.01'), rounding=ROUND_HALF_UP) != total:
        return None
    return {'reason':'standalone_weighted_detail','relationship':'unknown','financial_assignment':None,
            'arithmetic':{'weight_kg':str(weight),'rate_per_kg':str(rate),'printed_total':str(total),
                          'rounding':'ROUND_HALF_UP'}}


def line_exclusion(lines, index):
    geometry = getattr(lines, 'geometry', None)
    native = None
    if geometry:
        # Missing/malformed native evidence must not authorize a weighted exclusion.
        native = ''
        try:
            observations = {o['source_index']:o for o in geometry['observations']}
            native = ' '.join(observations[i]['raw_text'] for i in geometry['line_sources'][index])
        except (KeyError, IndexError, TypeError):
            pass
    return exclusion(lines[index], native_text=native)


def aldi_tax_codes(lines, index):
    """Return only measured rightmost code spans in explicit ALDI + IVA layout."""
    if not any(s.strip().upper() == 'ALDI' for s in lines[:4]):
        return []
    if not any('IVA NETO TOTAL IVA BRUTO' in s for s in lines):
        return []
    g = getattr(lines, 'geometry', None)
    if not g or g.get('coordinates') != 'normalized-bottom-left' or g.get('warnings'):
        return []
    try:
        obs = {o['source_index']:o for o in g['observations']}
        row = [obs[i] for i in g['line_sources'][index]]
        names = [o for o in row if re.search('[A-Za-zÁÉÍÓÚÑ]',o['raw_text']) and not re.search(r'\d+[.,]\d{2}',o['raw_text'])]
        if not names:
            return []
        tokens = [(o,t) for o in row for t in o['tokens']]
        prices = [(o,t) for o,t in tokens if re.fullmatch(r'\d+[.,]\d{2}',t['text'])]
        codes = [(o,t) for o,t in tokens if t['text'] in ('2','3','4')]
        if len(prices) != 1:
            return []
        price = prices[0][1]
        right = max(o['x']+o['width'] for o in names)
        if price['x'] <= right:
            return []
        out = []
        for o,t in codes:
            overlap = min(t['y']+t['height'],price['y']+price['height'])-max(t['y'],price['y'])
            if t['x'] < price['x']+price['width'] or overlap < .65*min(t['height'],price['height']):
                continue
            if any(other['x']>t['x'] for _,other in tokens):
                continue
            start,end=t['span']
            if o['raw_text'][start:end] != t['text']:
                continue
            out.append({'source_index':o['source_index'],'span':t['span'],'text':t['text'],
                        'reason':'aldi_measured_iva_code_not_quantity'})
        return out if len(out)==1 else []
    except (KeyError, IndexError, TypeError, ValueError):
        return []


def quantity_is_tax_code(lines, source_lines, reference):
    if not reference:
        return False
    return any(reference.get('source_index')==code['source_index'] and reference.get('span')==code['span']
               for index in source_lines for code in aldi_tax_codes(lines,index))
