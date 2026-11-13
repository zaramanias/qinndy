"""Conservative mapping using actual Vision rectangles, never reconstructed positions."""
import re
import unicodedata
from decimal import Decimal, ROUND_HALF_UP
from receipt_items import _PACKAGE_TOKEN, _HEADER, _normal


def _label(s):
    return ''.join(c for c in unicodedata.normalize('NFKD',s.casefold()) if c.isalnum())

def _cx(b):return b['x']+b['width']/2

def _cy(b):return b['y']+b['height']/2

def _row(a,b):
    overlap=min(a['y']+a['height'],b['y']+b['height'])-max(a['y'],b['y'])
    return (min(a['height'],b['height'])>0 and overlap>=.65*min(a['height'],b['height'])
            and abs(_cy(a)-_cy(b))<=.5*max(a['height'],b['height']))


def measured_volume(item, lines):
    """Single native table row: labeled liters and printed gross, never inferred units.

    A rate is independent evidence only under an exact EUR/l heading and with
    cent-rounded arithmetic. Missing/damaged rate labels do not invalidate liters.
    This deliberately does not assemble wrapped/unlabeled measurement rows.
    """
    from math import isfinite
    from receipt_item_services import service_kind
    if (item.kind != 'product' or len(item.source_lines) != 1
            or set(item.ambiguities) - {'multiple_amounts_no_column_mapping', 'inferred_item_section'}
            or item.quantity is not None or item.weighted_relationship or item.quantity_relationship):
        return None
    g = getattr(lines, 'geometry', None)
    if not g or g.get('coordinates') != 'normalized-bottom-left' or g.get('warnings'):
        return None
    try:
        observations = g['observations']
        obs = {o['source_index']: o for o in observations}
        sources = g['line_sources']
        if len(obs) != len(observations) or len(sources) != len(lines):
            return None
        index = item.source_lines[0]

        def native(n):
            ids = sources[n]
            if not ids or len(set(ids)) != len(ids):
                raise ValueError('ambiguous_native_ownership')
            boxes = sorted((obs[i] for i in ids), key=lambda o: o['x'])
            if ' '.join(o['raw_text'] for o in boxes) != lines[n].strip():
                raise ValueError('native_text_mismatch')
            tokens = []
            for o in boxes:
                if sum(row.count(o['source_index']) for row in sources) != 1:
                    raise ValueError('reused_native_observation')
                for t in o['tokens']:
                    a, b = t['span']
                    if (type(a) is not int or type(b) is not int or not 0 <= a < b <= len(o['raw_text'])
                            or o['raw_text'][a:b] != t['text']):
                        raise ValueError('native_span_mismatch')
                    if (not all(isfinite(t[k]) for k in ('x', 'y', 'width', 'height'))
                            or min(t['width'], t['height']) <= 0
                            or t['x'] < o['x'] - .005 or t['y'] < o['y'] - .005
                            or t['x'] + t['width'] > o['x'] + o['width'] + .005
                            or t['y'] + t['height'] > o['y'] + o['height'] + .005):
                        raise ValueError('native_bounds_mismatch')
                    tokens.append(dict(t, source_index=o['source_index']))
            if not tokens:
                raise ValueError('native_tokens_missing')
            return boxes, tokens

        boxes, tokens = native(index)
        # A separate literal description block is mandatory, not a number-only row.
        anchors = [o for o in boxes if any(c.isalpha() for c in o['raw_text'])]
        if len(anchors) != 1 or service_kind(anchors[0]['raw_text']):
            return None
        anchor = anchors[0]
        if (not all(_row(anchor, o) for o in boxes)
                or any(o['source_index'] not in sources[index] and _row(anchor, o)
                       for o in observations)):
            return None
        headers = None
        # Nearest exact measured header, bounded to this local table section.
        for n in range(index - 1, max(-1, index - 25), -1):
            if service_kind(lines[n]) in ('total', 'tax', 'payment', 'footer', 'discount'):
                break
            if not re.search(r'\blitros?\b', lines[n], re.I):
                if _HEADER.search(_normal(lines[n])):
                    break  # A new table cannot inherit the preceding table's dimension.
                continue
            _, ht = native(n)
            descriptions = [t for t in ht if _label(t['text']) in ('producto', 'descripcion', 'articulo')]
            quantities = [t for t in ht if t['text'].casefold() in ('litro', 'litros')]
            totals = [t for t in ht if t['text'].casefold() == 'importe']
            if len(descriptions) != 1 or len(quantities) != 1 or len(totals) != 1:
                return None
            desc, qh, th = descriptions[0], quantities[0], totals[0]
            if (not all(_row(desc, t) for t in ht) or _cy(desc) <= _cy(anchor)
                    or not _cx(desc) < _cx(qh) < _cx(th)
                    or any(o['source_index'] not in sources[n] and _row(desc, o)
                           for o in observations)):
                return None
            headers = (n, ht, desc, qh, th)
            break
        if headers is None:
            return None
        n, ht, desc, qh, th = headers
        ordered = sorted(ht, key=_cx)
        if (not 3 <= len(ordered) <= 4 or ordered[0] != desc or ordered[-1] != th
                or any(a['x'] + a['width'] >= b['x'] for a, b in zip(ordered, ordered[1:]))):
            return None
        # Detached numeric tokens crossing numeric-column ownership boundaries
        # must not disappear from the wholly-contained candidate lists below.
        # A token wholly within a separate unknown column remains permissible.
        boundaries = [(_cx(a) + _cx(b))/2 for a, b in zip(ordered[1:], ordered[2:])]
        if any(t['source_index'] != anchor['source_index']
               and re.fullmatch(r'[+-]?\d+(?:[.,]\d+)?', t['text'])
               and any(t['x'] < boundary < t['x'] + t['width'] for boundary in boundaries)
               for t in tokens):
            return None

        def column(h, grammar):
            position = ordered.index(h)
            left = (_cx(ordered[position-1]) + _cx(h))/2 if position else 0
            right = (_cx(h) + _cx(ordered[position+1]))/2 if position+1 < len(ordered) else 1
            candidates = [t for t in tokens if t['x'] >= left and t['x'] + t['width'] <= right]
            if len(candidates) > 1:
                raise ValueError('competing_column_values')
            if not candidates:
                return None
            t = candidates[0]
            if t['source_index'] == anchor['source_index'] or not re.fullmatch(grammar, t['text']):
                raise ValueError('invalid_column_value')
            return t

        left = (_cx(desc) + _cx(ordered[1]))/2
        if anchor['x'] + anchor['width'] >= left:
            return None
        qt = column(qh, r'\d{1,6}(?:[.,]\d{1,3})?')
        gt = column(th, r'\d{1,6}[.,]\d{2}')
        if qt is None or gt is None:
            return None
        q, gross = (Decimal(t['text'].replace(',', '.')) for t in (qt, gt))
        if min(q, gross) <= 0 or (item.amount is not None and item.amount != gross):
            return None
        rates = [t for t in ht if t['text'].casefold() in ('€/l', 'eur/l')]
        if len(rates) > 1:
            return None
        rt = column(rates[0], r'\d{1,6}[.,]\d{2,3}') if rates else None
        # Native spans use Python's half-open slicing convention. Independent
        # fields may share an observation, but never any of its printed characters.
        assigned = [qt, gt] + ([rt] if rt is not None else [])
        for i, a in enumerate(assigned):
            for b in assigned[i + 1:]:
                if (a['source_index'] == b['source_index']
                        and max(a['span'][0], b['span'][0]) < min(a['span'][1], b['span'][1])):
                    return None
        rate = Decimal(rt['text'].replace(',', '.')) if rt else None
        arithmetic = (rate is not None and rate > 0
                      and (q * rate).quantize(Decimal('.01'), rounding=ROUND_HALF_UP) == gross)

        def ref(t):
            return {k: t[k] for k in ('source_index', 'span', 'text', 'x', 'y', 'width', 'height')}
        return dict(quantity=q, unit='l', gross=gross, rate=rate if arithmetic else None,
                    rate_reason=('printed_volume_rate' if arithmetic else 'measured_rate_arithmetic_conflict'
                                 if rate is not None else 'measured_rate_not_proven'),
                    provenance=dict(source_lines=[n, index], description_source=anchor['source_index'],
                                    quantity=ref(qt), total=ref(gt), quantity_header=ref(qh), total_header=ref(th),
                                    rate=ref(rt) if rt else None, rate_header=ref(rates[0]) if rates else None,
                                    rounding='ROUND_HALF_UP', arithmetic_validated=arithmetic))
    except (KeyError, IndexError, TypeError, ValueError):
        return None

def unit_table_header(lines, index):
    """Nearest live unit-table section, including when its native proof is invalid."""
    from receipt_items import _UNIT_TABLE_HEADER, _END
    from receipt_item_services import service_kind
    for n in range(index - 1, -1, -1):
        text = _normal(lines[n].strip())
        if _UNIT_TABLE_HEADER.fullmatch(text):
            return n
        if _HEADER.search(text) or _END.search(text) or service_kind(lines[n]) in (
                'total', 'tax', 'payment', 'footer', 'discount'):
            break
    return None


def native_unit_columns(item, lines, header):
    """Independent printed pcs/price/gross fields; never arithmetic reconstruction.

    Header text admits a candidate table; only native token ownership authorizes
    fields. Description header semantics may be unknown without repairing text.
    """
    from math import isfinite
    from receipt_items import _END
    from receipt_item_services import service_kind
    from assistant_foundation.geometry_grouping import measured_columns
    if (item.kind != 'product' or len(item.source_lines) != 1 or item.weighted_relationship
            or item.quantity_relationship or set(item.ambiguities) - {'multiple_amounts_no_column_mapping', 'missing_amount'}):
        return None
    g = getattr(lines, 'geometry', None)
    if not g or g.get('coordinates') != 'normalized-bottom-left' or g.get('warnings'):
        return None
    try:
        observations = g['observations']
        obs = {o['source_index']: o for o in observations}
        sources = g['line_sources']
        index = item.source_lines[0]
        if len(obs) != len(observations) or len(sources) != len(lines) or not 0 <= header < index:
            return None

        def native(n):
            ids = sources[n]
            if not ids or len(ids) != len(set(ids)):
                raise ValueError('ambiguous_native_sources')
            boxes = sorted((obs[i] for i in ids), key=lambda o: o['x'])
            if ' '.join(o['raw_text'] for o in boxes) != lines[n].strip():
                raise ValueError('source_text_mismatch')
            tokens = []
            for o in boxes:
                if sum(row.count(o['source_index']) for row in sources) != 1:
                    raise ValueError('reused_native_observation')
                for t in o['tokens']:
                    a, b = t['span']
                    if (type(a) is not int or type(b) is not int or not 0 <= a < b <= len(o['raw_text'])
                            or o['raw_text'][a:b] != t['text']
                            or not all(isfinite(t[k]) for k in ('x', 'y', 'width', 'height'))
                            or min(t['width'], t['height']) <= 0
                            or t['x'] < o['x'] - .005 or t['y'] < o['y'] - .005
                            or t['x'] + t['width'] > o['x'] + o['width'] + .005
                            or t['y'] + t['height'] > o['y'] + o['height'] + .005):
                        raise ValueError('invalid_native_token')
                    tokens.append(dict(t, source_index=o['source_index']))
            return boxes, tokens

        _, ht = native(header)
        qhs = [t for t in ht if _label(t['text']) in ('unid', 'cant', 'cantidad')]
        phs = [t for t in ht if _label(t['text']) in ('precio', 'pvp')]
        ghs = [t for t in ht if _label(t['text']) in ('importe', 'total')]
        if len(qhs) != 1 or len(phs) != 1 or len(ghs) != 1:
            return None
        qh, ph, gh = qhs[0], phs[0], ghs[0]
        ordered_header = sorted(ht, key=_cx)
        if (not _cx(qh) < _cx(ph) < _cx(gh)
                or not all(_row(a, b) for a, b in zip(ordered_header, ordered_header[1:]))
                or max(_cy(t) for t in ht) - min(_cy(t) for t in ht) > max(t['height'] for t in ht)):
            return None
        middle = [t for t in ht if _cx(qh) < _cx(t) < _cx(ph)]
        if len(middle) > 1 or any(o['source_index'] not in sources[header] and _row(qh, o) for o in observations):
            return None
        dh = middle[0] if middle else qh  # Spatial band only; unknown label grants no name authority.
        description_known = bool(middle and _label(dh['text']) in ('descripcion', 'articulo'))
        boxes, tokens = native(index)
        anchors = [o for o in boxes if any(c.isalpha() for c in o['raw_text'])]
        if len(anchors) != 1 or service_kind(anchors[0]['raw_text']):
            return None
        anchor = anchors[0]
        if (not all(_row(anchor, o) for o in boxes) or _cy(qh) <= _cy(anchor)
                or any(o['source_index'] not in sources[index] and _row(anchor, o) for o in observations)):
            return None
        # Financial-band support must come only from this table, never a later section.
        end = len(lines)
        for n in range(header + 1, len(lines)):
            if (_HEADER.search(_normal(lines[n])) or _END.search(_normal(lines[n]))
                    or service_kind(lines[n]) in ('total', 'tax', 'payment', 'footer', 'discount')):
                end = n
                break
        if index >= end:
            return None
        section_ids = {i for row in sources[header:end] for i in row}
        section = [o for o in observations if o['source_index'] in section_ids]
        left = (_cx(dh) + _cx(ph))/2
        frame = measured_columns(section, dh, ph, gh, left, _row)
        split = frame['split'] if frame else (_cx(ph) + _cx(gh))/2
        qright = (_cx(qh) + _cx(dh))/2 if middle else qh['x'] + qh['width']
        if anchor['x'] >= left:
            return None
        # Adjacent semantic bands: quantity | description | price | gross.
        # Inspect every native numeric token before candidate filtering, including
        # numbers in the description observation. Edge contact is not straddling.
        boundaries = (qright, left, split)

        if any(re.fullmatch(r'[+-]?\d+(?:[.,]\d+)?', t['text'])
               and any(t['x'] < boundary < t['x'] + t['width'] for boundary in boundaries)
               for t in tokens):
            return None
        qs = [t for t in tokens if t['x'] + t['width'] <= qright and re.search(r'\d', t['text'])]
        ps = [t for t in tokens if left <= t['x'] and t['x'] + t['width'] <= split]
        gs = [t for t in tokens if t['x'] >= split]
        if any(len(c) > 1 for c in (qs, ps, gs)):
            return None
        description = [t for t in tokens if t['source_index'] == anchor['source_index']
                       and t not in ps + gs]
        description_right = (max((d['x'] + d['width'] for d in description), default=anchor['x'])
                             if any(t['source_index'] == anchor['source_index'] for t in ps + gs)
                             else anchor['x'] + anchor['width'])
        if any(description_right > t['x'] for t in ps + gs):
            return None  # Description geometry must not intrude into assigned financial tokens.
        qt = qs[0] if qs and re.fullmatch(r'[1-9]\d{0,3}', qs[0]['text']) else None
        if qt:
            following = sorted((t for t in tokens if t['source_index'] == qt['source_index']
                                and t['span'][0] >= qt['span'][1]), key=lambda t: t['span'][0])
            if following and _label(following[0]['text']) in ('g', 'gr', 'kg', 'l', 'ml', 'cl'):
                qt = None  # A description/package measurement is not a purchase count.
        pt = ps[0] if ps and re.fullmatch(r'\d{1,6}[.,]\d{2}', ps[0]['text']) else None
        gt = gs[0] if gs and re.fullmatch(r'\d{1,6}[.,]\d{2}', gs[0]['text']) else None
        assigned = [t for t in (qt, pt, gt) if t is not None]
        # Each entry produced by native() is one distinct source token record.
        # Exclude only that very record, never another equal-looking dictionary.
        for a in assigned:
            for b in tokens:
                if (b is not a and a['source_index'] == b['source_index']
                        and max(a['span'][0], b['span'][0]) < min(a['span'][1], b['span'][1])):
                    return None
        number = lambda t: Decimal(t['text'].replace(',', '.')) if t else None
        q, price, gross = map(number, (qt, pt, gt))
        if any(v is not None and v <= 0 for v in (q, price, gross)):
            return None
        conflict = (all(v is not None for v in (q, price, gross))
                    and (q * price).quantize(Decimal('.01'), rounding=ROUND_HALF_UP) != gross)
        if item.amount is not None and gross is not None and item.amount != gross:
            return None
        ref = lambda t: ({k: t[k] for k in ('source_index', 'span', 'text', 'x', 'y', 'width', 'height')} if t else None)
        shared = {key: dict(value=value, evidence=ref(token))
                  for key, value, token in [('unit_price', price, pt), ('gross', gross, gt)]
                  if token is not None and token['source_index'] == anchor['source_index']}
        return dict(quantity=q, unit_price=None if conflict or 'unit_price' in shared else price,
                    gross=None if 'gross' in shared else gross, shared_financial_fields=shared,
                    arithmetic_conflict=conflict, description_known=description_known,
                    provenance=dict(source_lines=[header, index], quantity=ref(qt),
                                    unit_price=None if 'unit_price' in shared else ref(pt),
                                    total=None if 'gross' in shared else ref(gt),
                                    headers=[ref(qh), ref(ph), ref(gh)], description_header=ref(middle[0]) if middle else None,
                                    description_header_known=description_known, anchor_source=anchor['source_index'],
                                    financial_bands=frame, rounding='ROUND_HALF_UP'))
    except (KeyError, IndexError, TypeError, ValueError, ArithmeticError):
        return None


def _evidence(item,lines,*,forbidden_name,diagnostics=None,frame=False,allow_partial=False,
              validated_unit_table=False):
    from receipt_items import _UNIT_TABLE_HEADER
    def reject(reason):
        if diagnostics is not None:diagnostics.append(reason)
        return None
    g=getattr(lines,'geometry',None)
    if not g or g.get('coordinates')!='normalized-bottom-left':return reject('geometry_unavailable')
    if g.get('warnings'):return reject('incomplete_native_geometry')
    if len(item.source_lines)!=1:return reject('wrapped_or_multiple_source_lines')
    observations=g.get('observations',[]);sources=g.get('line_sources',[])
    raw_observations={b['source_index']:b for b in observations}
    orientation=None;column_frame=None
    if item.source_lines[0]>=len(sources):return reject('source_link_missing')
    ids=sources[item.source_lines[0]]
    anchors=[b for b in observations if b['source_index'] in ids and any(c.isalpha() for c in b['text'])]
    # Multiple text blocks/wrapped labels require separate work, not nearest-number merging.
    if len(anchors)!=1:return reject('ambiguous_text_anchor')
    anchor=anchors[0]
    if frame:
        from assistant_foundation.geometry_grouping import measured_orientation,transform
        orientation=measured_orientation(observations,anchor)
        if orientation:
            slope=orientation['slope']
            observations=[dict(transform(b,slope),tokens=[transform(t,slope) for t in b.get('tokens',[])]) for b in observations]
            anchor=next(b for b in observations if b['source_index']==anchor['source_index'])
    if forbidden_name(re.sub(r'^\d+\s+','',anchor['text'])):return reject('service_or_discount')
    tokens=[]
    for obs in observations:
        for t in obs.get('tokens',[]):
            tokens.append(dict(t,source_index=obs['source_index']))
    headers=[]
    for desc in tokens:
        if _label(desc['text']) not in ('descripcion','articulo','articulos') or _cy(desc)<=_cy(anchor):continue
        if not validated_unit_table and any(desc['source_index'] in ids and _UNIT_TABLE_HEADER.fullmatch(_normal(lines[n]))
               for n, ids in enumerate(sources)):
            continue  # This family has its own section/partial-field ownership proof.
        band=[t for t in tokens if _row(desc,t)]
        prices=[t for t in band if _label(t['text']) in ('pvp','precio','unit')]
        totals=[t for t in band if _label(t['text']) in ('importe','euros','total','imp')]
        qs=[t for t in band if _label(t['text']) in ('cant','cantidad','unid','unidades')]
        if len(prices)!=1 or len(totals)!=1 or len(qs)>1:continue
        ph,th=prices[0],totals[0]
        if not _cx(desc)<_cx(ph)<_cx(th):continue
        headers.append((desc,ph,th,qs[0] if qs else None))
    if not headers:return reject('no_unique_measured_header')
    headers.sort(key=lambda h:_cy(h[0])) # nearest preceding measured header, never nearest price
    desc,ph,th,qh=headers[0]
    if sum(_row(desc,h[0]) for h in headers)>1:return reject('competing_headers')
    split=(_cx(ph)+_cx(th))/2
    left=(_cx(desc)+_cx(ph))/2
    if qh and _cx(desc)<_cx(qh)<_cx(ph):left=(_cx(qh)+_cx(ph))/2
    if frame:
        from assistant_foundation.geometry_grouping import measured_columns
        column_frame=measured_columns(observations,desc,ph,th,left,_row)
        if column_frame:split=column_frame['split']
        if not orientation and not column_frame:return reject('no_proven_local_frame')
    if anchor['x']>=left:return reject('anchor_outside_description_column')
    row=[t for t in tokens if _row(anchor,t)]
    # Other textual observations competing for this same row disallow assignment.
    others=[b for b in observations if b['source_index']!=anchor['source_index']
            and b['x']<left and any(c.isalpha() for c in b['text']) and _row(anchor,b)]
    if others:return reject('competing_text_on_row')
    detached_money=[t for t in row if t['source_index'] in ids
                    and t['source_index']!=anchor['source_index'] and t['x']>=left
                    and re.fullmatch(r'\d+[.,]\d{2}',t['text'])]
    for t in row:
        # Only a complete package token owned by the description observation,
        # wholly before the total column. Never ignore a detached price token.
        if (t['source_index']==anchor['source_index'] and _PACKAGE_TOKEN.fullmatch(t['text'])
                and t['x']+t['width']<=split):
            continue
        # A one-decimal fragment can remain description DATA only when the
        # native description ends before two separate printed money tokens.
        # This grants neither package units nor a repaired monetary value.
        if (t['source_index']==anchor['source_index'] and re.fullmatch(r'\d+[.,]\d',t['text'])
                and len(detached_money)==2
                and anchor['x']+anchor['width']<=min(m['x'] for m in detached_money)):
            continue
        if t['x']>=left and (any(c.isdigit() for c in t['text']) or t['text'] in ('-', '−')):
            if not re.fullmatch(r'\d+[.,]\d{2}',t['text']):return reject('unreadable_or_signed_financial_column')
    amounts=[]
    for t in row:
        if not re.fullmatch(r'\d+[.,]\d{2}',t['text']):continue
        if t['x']>=left:
            # Rectangles straddling the price/amount partition do not prove a column.
            if t['x']<split<t['x']+t['width']:return reject('number_straddles_columns')
            amounts.append(t)
    ps=[t for t in amounts if t['x']+t['width']<=split]
    ts=[t for t in amounts if t['x']>=split]
    if len(ts)!=1 or len(ps)>1:return reject('missing_or_multiple_price_columns')
    # Every selected financial token must have only this one plausible product row.
    for t in amounts:
        competing=[b for b in observations if b['source_index']!=anchor['source_index']
                   and b['x']<left and any(c.isalpha() for c in b['text'])
                   and _cy(b)<_cy(desc) and _row(b,t)]
        if competing:return reject('number_matches_multiple_rows')
    integers=[t for t in row if re.fullmatch(r'[1-9]\d*',t['text'])]
    if qh:
        if _cx(qh)<_cx(desc):
            qs=[t for t in integers if t['x']+t['width']<(_cx(qh)+_cx(desc))/2]
        else:
            qs=[t for t in integers if (_cx(desc)+_cx(qh))/2<t['x'] and t['x']+t['width']<left]
    else:
        # Descripcion with a native, explicitly separate leading integer token.
        native=[t for t in row if t['source_index']==anchor['source_index']]
        native.sort(key=lambda t:t['span'][0])
        qs=[native[0]] if (len(native)>1 and native[0] in integers
            and native[0]['span'][0]==0 and native[0]['x']+native[0]['width']<native[1]['x']
            and _label(native[1]['text']) not in ('g','kg','l','ml','gr')) else []
    if len(qs)!=1:return reject('missing_or_multiple_quantity')
    q=Decimal(qs[0]['text']);total=Decimal(ts[0]['text'].replace(',','.'))
    if total<=0:return reject('nonpositive_total')
    result=dict(purchase_quantity=q,line_total=total)
    if ps:
        price=Decimal(ps[0]['text'].replace(',','.'))
        if price<=0:return reject('arithmetic_conflict')
        if (q*price).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)!=total:
            if not allow_partial:return reject('arithmetic_conflict')
            # Independent printed fields only: never repair PVP or authorize net.
            result.pop('line_total')
            result.update(printed_line_total=total,arithmetic_conflict=True)
        else:
            result['unit_price']=price
    elif q!=1:return reject('missing_unit_price_for_multiple_units')
    # A contradicting previously assigned price is never silently repaired.
    if item.amount is not None and item.amount!=total:return reject('existing_amount_conflicts_with_geometry')
    # Prevent accidental authorization of known detached-price/service conflicts.
    if any(forbidden_name(t['text']) for t in row if any(c.isalpha() for c in t['text'])):return reject('service_token_on_row')
    def ref(t):
        matches=[x for x in raw_observations[t['source_index']]['tokens'] if x['span']==t['span']]
        if len(matches)!=1 or matches[0]['text']!=t['text']:
            return None
        original=matches[0]
        return dict(source_index=t['source_index'],span=t['span'],text=t['text'],
                    bbox={k:original[k] for k in ('x','y','width','height')})
    refs=[ref(t) for t in (desc,ph,th,qs[0],ts[0],*ps)]
    if any(r is None for r in refs):
        return reject('ambiguous_native_reference')
    result.update(reason='vision_geometry_columns',source_lines=item.source_lines,
        evidence={'anchor_source':anchor['source_index'],'headers':refs[:3],
                  'quantity':refs[3],'total':refs[4],'unit_price':refs[5] if ps else None,
                  'local_orientation':orientation,'measured_columns':column_frame})
    return result


def evidence(item,lines,*,forbidden_name,diagnostics=None,allow_partial=False,
             validated_unit_table=False):
    """Preserve proven Stage6C mappings; retry only with an independently measured frame."""
    original=[]
    result=_evidence(item,lines,forbidden_name=forbidden_name,diagnostics=original,allow_partial=allow_partial,
                     validated_unit_table=validated_unit_table)
    if result:return result
    retry=[]
    result=_evidence(item,lines,forbidden_name=forbidden_name,diagnostics=retry,frame=True,allow_partial=allow_partial,
                     validated_unit_table=validated_unit_table)
    if result:
        result['reason']='vision_local_frame_columns'
        return result
    if diagnostics is not None:diagnostics.extend(retry if retry and retry!=['no_proven_local_frame'] else original)
    return None


def multiline_detail(lines, index):
    """Conservative assembly proof, not VERIFIED financial/quantity authority.

    Only an adjacent description and article-coded numeric row under measured
    columns. Original spans are retained; missing quantity is never inferred.
    """
    from receipt_items import _ARTICLE, _PRICE, _END, _HEADER, _normal
    from receipt_item_services import service_kind
    detail = re.compile(r'(?P<code>\d{6,14})\s+(?:(?P<q>[1-9]\d*)\s+)?'
                        r'(?P<p>\d+[.,]\d{2})\s+(?P<t>\d+[.,]\d{2})')
    try:
        g = getattr(lines, 'geometry', None)
        if (not g or g.get('coordinates') != 'normalized-bottom-left' or g.get('warnings')
                or index < 1 or index >= len(lines)):
            return None
        match = detail.fullmatch(lines[index].strip())
        description = lines[index - 1].strip()
        if (not match or not description or not any(c.isalpha() for c in description)
                or _ARTICLE.match(description) or _PRICE.search(description)
                or service_kind(description) or _END.search(_normal(description))
                or _HEADER.search(_normal(description))):
            return None
        if index + 1 < len(lines) and detail.fullmatch(lines[index + 1].strip()):
            return None  # More than one plausible numeric detail.
        observations = {o['source_index']: o for o in g['observations']}
        if len(observations) != len(g['observations']):
            return None

        def tokens(line):
            result = []
            for source_index in g['line_sources'][line]:
                obs = observations[source_index]
                for token in obs.get('tokens', []):
                    a, b = token['span']
                    if obs['raw_text'][a:b] != token['text']:
                        raise ValueError('native_span_mismatch')
                    result.append(dict(token, source_index=source_index))
            return result

        descriptions = [observations[i] for i in g['line_sources'][index - 1]]
        if len(descriptions) != 1 or descriptions[0]['raw_text'] != description:
            return None
        anchor = descriptions[0]
        row = tokens(index)
        row.sort(key=lambda t: t['x'])
        expected = [match['code']] + ([match['q']] if match['q'] else []) + [match['p'], match['t']]
        if [t['text'] for t in row] != expected:
            return None
        code, p, total = row[0], row[-2], row[-1]
        if not all(_row(code, t) for t in row) or _row(anchor, code):
            return None
        gap = _cy(anchor) - _cy(code)
        if not 0 < gap <= 1.5 * max(anchor['height'], code['height']):
            return None
        if abs(anchor['x'] - code['x']) > 2 * max(anchor['height'], code['height']):
            return None
        owned = set(g['line_sources'][index - 1] + g['line_sources'][index])
        if any(sum(refs.count(i) for refs in g['line_sources']) != 1 for i in owned):
            return None  # A native observation cannot belong to two item blocks.
        for obs in observations.values():
            if obs['source_index'] in owned:
                continue
            if _row(code, obs):
                return None
            if (any(c.isalpha() for c in obs['raw_text'])
                    and abs(obs['x'] - anchor['x']) <= 2 * max(obs['height'], anchor['height'])
                    and 0 < _cy(obs) - _cy(code) <= 1.5 * max(obs['height'], code['height'])):
                return None  # Another plausible description.
        header = None
        for n in range(index - 2, -1, -1):
            if service_kind(lines[n]) in ('total', 'tax', 'payment', 'footer'):
                break
            if _HEADER.search(_normal(lines[n])):
                header = tokens(n)
                break
        if header is None:
            return None
        desc = [t for t in header if _label(t['text']) == 'articulo']
        quantity = [t for t in header if _label(t['text']) == 'cantidad']
        price = [t for t in header if _label(t['text']) in ('pvp', 'precio')]
        totals = [t for t in header if _label(t['text']) in ('importe', 'total')]
        if len(totals) == 2:
            totals.sort(key=lambda t: t['x'])
            if ([_label(t['text']) for t in totals] != ['importe', 'total']
                    or totals[0]['source_index'] != totals[1]['source_index']):
                return None
        elif len(totals) != 1:
            return None
        if len(desc) != 1 or len(quantity) != 1 or len(price) != 1:
            return None
        dh, qh, ph, th = desc[0], quantity[0], price[0], totals[-1]
        if not (all(_row(dh, t) for t in [qh, ph, *totals])
                and _cy(dh) > _cy(anchor) and _cx(dh) < _cx(qh) < _cx(ph) < _cx(th)):
            return None
        left, split = (_cx(qh) + _cx(ph)) / 2, (_cx(ph) + _cx(th)) / 2
        if not (code['x'] + code['width'] < (_cx(dh) + _cx(qh)) / 2
                and left <= p['x'] and p['x'] + p['width'] <= split and total['x'] >= split):
            return None
        q = Decimal(match['q']) if match['q'] else None
        unit_price = Decimal(match['p'].replace(',', '.'))
        line_total = Decimal(match['t'].replace(',', '.'))
        if unit_price <= 0 or line_total <= 0:
            return None
        if q is not None:
            qt = row[1]
            if not ((_cx(dh) + _cx(qh)) / 2 < qt['x'] and qt['x'] + qt['width'] < left
                    and (q * unit_price).quantize(Decimal('.01'), rounding=ROUND_HALF_UP) == line_total):
                return None
        return dict(source_lines=[index - 1, index], article_code=match['code'],
                    purchase_quantity=q, unit_price=unit_price, line_total=line_total,
                    native={'description_source': anchor['source_index'], 'headers': header,
                            'article': code, 'quantity': row[1] if q is not None else None,
                            'unit_price': p, 'total': total})
    except (KeyError, IndexError, TypeError, ValueError, ArithmeticError):
        return None
