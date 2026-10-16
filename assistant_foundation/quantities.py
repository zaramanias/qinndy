"""Conservative package grammar and per-capability evidence. No implicit purchases."""
from decimal import Decimal
import re

VERSION = 'quantities-v2'
_SIZE = re.compile(r'(?<![\w.,])(?:(\d+)\s*[x×]\s*)?(\d+(?:[.,]\d+)?)\s*(ml|kg|l|g)(?!\w)', re.I)
_UNITS = {'units':'pcs','ud':'pcs','uds':'pcs','pcs':'pcs','kg':'kg','g':'g','l':'l','ml':'ml'}


def number(value):
    if value is None:
        return None
    value = Decimal(str(value).replace(',','.'))
    if not value.is_finite():
        raise ValueError('Non-finite quantity')
    return value


def parse(name, *, purchase_quantity=None, purchase_unit=None, line_total=None,
          currency=None, trusted_fields=(), source='extractor'):
    trusted = set(trusted_fields)
    q = number(purchase_quantity)
    unit = _UNITS.get((purchase_unit or '').lower())
    # Known abbreviated receipt words can adjoin a size. Do not split arbitrary SKUs.
    size_text = re.sub(r'(?i)(consum)(?=\d+(?:[.,]\d+)?\s*(?:ml|l)\b)',r'\1 ',name or '')
    matches = list(_SIZE.finditer(size_text))
    size = pack = size_unit = None
    reasons = []
    if len(matches) == 1:
        match = matches[0]
        # Reject nested multipacks and trailing per-unit price syntax.
        prefix, suffix = size_text[:match.start()], size_text[match.end():]
        if re.search(r'[\dx×]\s*[x×]\s*$',prefix,re.I) or suffix.lstrip().startswith('/'):
            reasons.append('ambiguous_package')
        else:
            pack = number(match[1]) if match[1] else None
            size, size_unit = number(match[2]), match[3].lower()
            if size <= 0 or (pack is not None and pack <= 0):
                size = pack = size_unit = None
                reasons.append('nonpositive_package')
    elif len(matches) > 1:
        reasons.append('multiple_sizes')
    eligible = {'search':bool(name), 'purchased_units':False, 'packages':False,
                'volume':False,'weight':False,'spend':False,'price_per_l':False,'price_per_kg':False}
    quantity_ok = q is not None and q > 0 and unit is not None and 'purchase_quantity' in trusted
    volume = weight = units = packages = None
    if quantity_ok:
        if unit == 'pcs':
            units = q
            eligible['purchased_units'] = True
            if size is not None and 'package' in trusted:
                physical = q * size * (pack if pack is not None else Decimal(1))
                if pack is not None:
                    packages = q
                    eligible['packages'] = True
                if size_unit in ('l','ml'):
                    volume = physical / (1000 if size_unit == 'ml' else 1)
                else:
                    weight = physical / (1000 if size_unit == 'g' else 1)
        elif unit in ('l','ml'):
            volume = q / (1000 if unit == 'ml' else 1)
        elif unit in ('kg','g'):
            weight = q / (1000 if unit == 'g' else 1)
    eligible['volume'],eligible['weight'] = volume is not None,weight is not None
    total = number(line_total)
    eligible['spend'] = total is not None and bool(currency) and 'line_total' in trusted and 'currency' in trusted
    per_l = total / volume if eligible['spend'] and volume else None
    per_kg = total / weight if eligible['spend'] and weight else None
    eligible['price_per_l'],eligible['price_per_kg'] = per_l is not None,per_kg is not None
    if not quantity_ok:
        reasons.append('purchase_quantity_unknown_or_untrusted')
    return dict(parser_version=VERSION,source=source,purchase_quantity=q,purchase_unit=unit,
                pack_count=pack,unit_size=size,unit_size_unit=size_unit,
                total_quantity=units,package_quantity=packages,
                contained_units=units*pack if units is not None and pack is not None and 'package' in trusted else None,
                total_volume=volume,total_weight=weight,line_total=total,currency=currency,
                unit_price=total/q if eligible['spend'] and quantity_ok else None,
                normalized_unit_price={'per_l':per_l,'per_kg':per_kg},
                confidence={f:('confirmed' if f in trusted else 'unverified') for f in
                            ('purchase_quantity','package','line_total','currency')},
                eligibility=eligible,reasons=reasons)


def aggregate(items):
    """Input: (expense_id, parsed) pairs. Rates use only paired spend + physical quantity."""
    fields={'purchased_units':'total_quantity','packages':'package_quantity',
            'volume':'total_volume','weight':'total_weight','spend':'line_total'}
    totals={}; coverage={}
    for capability,field in fields.items():
        selected=[(eid,p) for eid,p in items if p['eligibility'][capability]]
        groups={}
        for _,p in selected:
            key=p['currency'] if capability=='spend' else capability
            groups[key]=groups.get(key,Decimal(0))+number(p[field])
        totals[capability]=groups
        coverage[capability]={'included_items':len(selected),'matched_items':len(items),
            'included_receipts':len({eid for eid,_ in selected}),
            'missing_items':len(items)-len(selected)}
    rates={}
    for cap,physical in [('price_per_l','total_volume'),('price_per_kg','total_weight')]:
        groups={}; selected=[(eid,p) for eid,p in items if p['eligibility'][cap]]
        for _,p in selected:
            group=groups.setdefault(p['currency'],[Decimal(0),Decimal(0)])
            group[0]+=number(p['line_total']); group[1]+=number(p[physical])
        rates[cap]={k:a/b for k,(a,b) in groups.items()}
        coverage[cap]={'included_items':len(selected),'matched_items':len(items),
            'included_receipts':len({eid for eid,_ in selected}),'missing_items':len(items)-len(selected)}
    return {'occurrence_count':len(items),'receipt_count':len({eid for eid,_ in items}),
            'known_totals':totals,'rates':rates,'coverage':coverage}
