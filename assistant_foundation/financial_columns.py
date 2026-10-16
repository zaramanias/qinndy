"""Strict textual column evidence. No geometry, merchant knowledge or total fitting."""
import re
import unicodedata
from decimal import Decimal, ROUND_HALF_UP

MONEY = r'\d+[.,]\d{2}'

def _normal(text):
    return ''.join(c for c in unicodedata.normalize('NFKD',text.casefold()) if not unicodedata.combining(c))

def _header(text):
    text=_normal(text)
    if re.fullmatch(r'\s*articulo\s+cant\.?\s+pvp\s+total\s*',text):return 'suffix'
    if re.fullmatch(r'\s*(?:cant|unid)\.?\s+(?:articulo|descripcion)\s+(?:pvp|precio)\s+(?:euros|importe)\s*',text):return 'prefix'
    if re.fullmatch(r'\s*descripcion\s+p\.\s*unit\s+imp\.\s*\(€\)\s*',text):return 'prefix'
    return None

def evidence(item, lines, *, forbidden_name):
    """Return printed q/p/t only for a unique positional parse + exact arithmetic.

    A single price with qty1 is only supported immediately under a complete
    header; no unit price is inferred from that singleton. Sizes in the name
    are not interpreted here. Negative amounts/service rows fail closed.
    """
    if len(item.source_lines)!=1:return None
    index=item.source_lines[0]
    header=None;header_index=None
    for n in range(index-1,-1,-1):
        if _header(lines[n]):header=_header(lines[n]);header_index=n;break
        if re.match(r'^(?:total|subtotal|iva|base|efectivo|cambio)\b',_normal(lines[n]).strip()):return None
    if not header:return None
    text=lines[index].strip()
    # OCR-separated decimal fragments and extra numbers are deliberately not repaired.
    if header=='prefix':
        pattern=rf'(?P<q>[1-9]\d*)\s+(?P<name>.+?)\s+(?:[×x•]\s*)?(?P<p>{MONEY})\s+(?:=\s*)?(?P<t>{MONEY})'
    else:
        pattern=rf'(?P<name>.+?)\s+(?P<q>[1-9]\d*)\s+(?P<p>{MONEY})\s+(?P<t>{MONEY})'
    match=re.fullmatch(pattern,text)
    if match:
        name=match['name'].strip()
        # A second price/negative number embedded in the label offers another mapping.
        if not any(c.isalpha() for c in name) or re.search(MONEY,name) or forbidden_name(name):return None
        q=Decimal(match['q']);p=Decimal(match['p'].replace(',','.'));t=Decimal(match['t'].replace(',','.'))
        if p<=0 or t<=0 or (q*p).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)!=t:return None
        # Multiple detached prices immediately after the row are conflicting evidence.
        if index+1<len(lines) and re.fullmatch(rf'\s*{MONEY}(?:\s+{MONEY})+\s*',lines[index+1]):return None
        return dict(purchase_quantity=q,unit_price=p,line_total=t,reason='printed_columns_quantity_times_price',source_lines=[index])
    if header=='prefix' and header_index==index-1:
        match=re.fullmatch(rf'1\s+(?P<name>.+?)\s+(?P<t>{MONEY})',text)
        if (match and any(c.isalpha() for c in match['name']) and not re.search(MONEY,match['name'])
                and not forbidden_name(match['name']) and not re.match(r'\d+[.,]',match['name'])):
            # First row anchored directly to header; no preceding orphan amount.
            # Refuse a following detached number rather than infer its role.
            if index+1<len(lines) and re.fullmatch(rf'\s*{MONEY}(?:\s+{MONEY})*\s*',lines[index+1]):return None
            # A conflicting adjacent row can only be dismissed when that row
            # itself has an explicit, arithmetically consistent price/total pair.
            if index+1>=len(lines):return None
            neighbor=re.fullmatch(rf'(?P<q>[1-9]\d*)\s+(?P<name>.+?)\s+(?P<p>{MONEY})\s+(?P<t>{MONEY})',lines[index+1].strip())
            if not neighbor or forbidden_name(neighbor['name']) or re.search(MONEY,neighbor['name']):return None
            nq=Decimal(neighbor['q']);np=Decimal(neighbor['p'].replace(',','.'));nt=Decimal(neighbor['t'].replace(',','.'))
            if np<=0 or (nq*np).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)!=nt:return None
            return dict(purchase_quantity=Decimal(1),line_total=Decimal(match['t'].replace(',','.')),
                        reason='first_quantity_one_row_under_header',source_lines=[index])
    return None
