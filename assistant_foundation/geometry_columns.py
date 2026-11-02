"""Conservative mapping using actual Vision rectangles, never reconstructed positions."""
import re
import unicodedata
from decimal import Decimal, ROUND_HALF_UP
from receipt_items import _PACKAGE_TOKEN


def _label(s):
    return ''.join(c for c in unicodedata.normalize('NFKD',s.casefold()) if c.isalnum())

def _cx(b):return b['x']+b['width']/2

def _cy(b):return b['y']+b['height']/2

def _row(a,b):
    overlap=min(a['y']+a['height'],b['y']+b['height'])-max(a['y'],b['y'])
    return (min(a['height'],b['height'])>0 and overlap>=.65*min(a['height'],b['height'])
            and abs(_cy(a)-_cy(b))<=.5*max(a['height'],b['height']))

def _evidence(item,lines,*,forbidden_name,diagnostics=None,frame=False,allow_partial=False):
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
        original=next(x for x in raw_observations[t['source_index']]['tokens'] if x['span']==t['span'])
        return dict(source_index=t['source_index'],span=t['span'],text=t['text'],
                    bbox={k:original[k] for k in ('x','y','width','height')})
    result.update(reason='vision_geometry_columns',source_lines=item.source_lines,
        evidence={'anchor_source':anchor['source_index'],'headers':[ref(desc),ref(ph),ref(th)],
                  'quantity':ref(qs[0]),'total':ref(ts[0]),'unit_price':ref(ps[0]) if ps else None,
                  'local_orientation':orientation,'measured_columns':column_frame})
    return result


def evidence(item,lines,*,forbidden_name,diagnostics=None,allow_partial=False):
    """Preserve proven Stage6C mappings; retry only with an independently measured frame."""
    original=[]
    result=_evidence(item,lines,forbidden_name=forbidden_name,diagnostics=original,allow_partial=allow_partial)
    if result:return result
    retry=[]
    result=_evidence(item,lines,forbidden_name=forbidden_name,diagnostics=retry,frame=True,allow_partial=allow_partial)
    if result:
        result['reason']='vision_local_frame_columns'
        return result
    if diagnostics is not None:diagnostics.extend(retry if retry and retry!=['no_proven_local_frame'] else original)
    return None
