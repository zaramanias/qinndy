"""Bounded native Lidl weighted detail -> previous product. Never lookup financials."""
import re
from decimal import Decimal, ROUND_HALF_UP
from receipt_item_structure import exclusion
from receipt_item_services import service_kind

DETAIL=re.compile(r'^(\d+[.,]\d+)\s+kg\s*[x×х]\s*(\d+[.,]\d{2})\s+(?:EUR|€)/kg(?:\s*=\s*(\d+[.,]\d{2})(?:\s*(?:EUR|€))?)?$',re.I)
AMOUNT=re.compile(r'^(\d+[.,]\d{2})(?:\s+[A-Z])?$')

def resolve(lines,index,parent):
    g=getattr(lines,'geometry',None)
    if not g or g.get('coordinates')!='normalized-bottom-left' or g.get('warnings'):
        return None
    if any(s.strip().upper()=='ALDI' for s in lines[:4]):return None
    if not any(re.fullmatch(r'LIDL(?: SUPERMERCADOS S\.A\.U\.)?',s.strip(),re.I) for s in lines[:5]):return None
    if parent is None or parent.kind!='product' or parent.source_lines!=[index-1] or parent.amount is None or parent.quantity is not None:return None
    if exclusion(parent.raw_text) or service_kind(parent.name or '') or parent.ambiguities:return None
    m=DETAIL.fullmatch(lines[index].strip())
    if not m:return None
    try:
        obs={o['source_index']:o for o in g['observations']}
        ds=[obs[i] for i in g['line_sources'][index]];ps=[obs[i] for i in g['line_sources'][index-1]]
        if not ds or ' '.join(o['raw_text'] for o in sorted(ds,key=lambda o:o['x']))!=lines[index].strip():return None
        if ' '.join(o['raw_text'] for o in sorted(ps,key=lambda o:o['x']))!=lines[index-1].strip():return None
        names=[o for o in ps if re.search('[A-Za-zÁÉÍÓÚÑ]',o['raw_text']) and not AMOUNT.fullmatch(o['raw_text'])]
        amounts=[o for o in ps if AMOUNT.fullmatch(o['raw_text'])]
        if len(ps)!=2 or len(names)!=1 or len(amounts)!=1:return None
        name,price=names[0],amounts[0]
        cy=lambda o:o['y']+o['height']/2
        h=max(name['height'],price['height']);dh=max(o['height'] for o in ds)
        if min(h,dh)<=0 or price['x']<=name['x']+name['width'] or abs(cy(name)-cy(price))>h:return None
        dy=cy(name)-sum(cy(o) for o in ds)/len(ds)
        if not 0<dy<=2.5*max(h,dh) or not 0<=min(o['x'] for o in ds)-name['x']<=5*h:return None
        if max(cy(o) for o in ds)-min(cy(o) for o in ds)>dh:return None
        # Reject a second text anchor in the measured parent band, even if grouped elsewhere.
        used={o['source_index'] for o in ps+ds}
        if any(o['source_index'] not in used and re.search('[A-Za-zÁÉÍÓÚÑ]',o['raw_text'])
               and abs(cy(o)-cy(name))<.5*h and o['x']<price['x'] for o in obs.values()):return None
        pm=AMOUNT.fullmatch(price['raw_text']);total=Decimal(pm[1].replace(',','.'))
        proof=numeric_proof(m,ds,total)
        if proof is None or parent.amount!=total:return None
        w,r,spans=proof
        return {'direction':'previous','parent_line':index-1,'detail_line':index,
            'weight_kg':str(w),'rate_eur_per_kg':str(r),'printed_line_total':str(total),
            'provenance':{'detail_observations':ds,'parent_observations':ps,'spans':spans,
                'total_span':{'observation_id':price['source_index'],'span':list(pm.span(1))},
                'arithmetic':{'weight':str(w),'rate':str(r),'rounded':str(total),'rounding':'ROUND_HALF_UP'},
                'layout':'native_lidl_previous','vertical_distance':dy}}
    except (KeyError,IndexError,TypeError,ValueError):return None


def numeric_proof(match, detail_observations, printed_total):
    """Shared arithmetic and native span primitives, independent of direction."""
    weight,rate=(Decimal(match[i].replace(',','.')) for i in (1,2))
    if weight<=0 or rate<=0 or (weight*rate).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)!=printed_total:return None
    if match[3] and Decimal(match[3].replace(',','.'))!=printed_total:return None
    spans={};offset=0
    for o in sorted(detail_observations,key=lambda o:o['x']):
        for key,group in [('weight',1),('rate',2)]:
            start,end=match.span(group)
            if offset<=start<end<=offset+len(o['raw_text']):spans[key]={'observation_id':o['source_index'],'span':[start-offset,end-offset]}
        offset+=len(o['raw_text'])+1
    return (weight,rate,spans) if len(spans)==2 else None


ALDI_DETAIL=re.compile(DETAIL.pattern.replace(r'(\d+[.,]\d+)',r'(\d*[.,]\d+)',1),re.I)
ALDI_TAX_MARKER=re.compile(r'^(?:€|EUR)\s+([234])$',re.I)
ALDI_AMOUNT=re.compile(r'^(\d+[.,]\d{2})(?:\s*(?:€|EUR))?(?:\s+([234]))?$',re.I)

def resolve_next(lines,index,parent):
    """Strict weighted Aldi NEXT policy; integer rows cannot match this grammar."""
    return _resolve_aldi_next(lines,index,parent,ALDI_DETAIL,weighted=True)

INTEGER_DETAIL=re.compile(r'^([1-9]\d*)\s*[x×х]\s*(\d+[.,]\d{2})(?:\s*(?:€|EUR))?(?:\s*=\s*(\d+[.,]\d{2})(?:\s*(?:€|EUR))?)?$',re.I)
INTEGER_SHAPE=re.compile(r'^[+-]?\d+(?:[.,]\d+)?\s*[x×х]\s*\d+[.,]\d{2}(?:\s*(?:€|EUR))?(?:\s*=\s*\d+[.,]\d{2}(?:\s*(?:€|EUR))?)?$',re.I)

def resolve_integer_next(lines,index,parent):
    """Purchase-line units only. No kg/rate/package grammar accepted."""
    return _resolve_aldi_next(lines,index,parent,INTEGER_DETAIL,weighted=False)

def _resolve_aldi_next(lines,index,parent,grammar,*,weighted):
    """Shared measured Aldi layout; separate strict semantic entry points."""
    from receipt_item_structure import aldi_tax_codes
    g=getattr(lines,'geometry',None)
    if not g or g.get('coordinates')!='normalized-bottom-left' or g.get('warnings'):return None
    if not any(s.strip().upper()=='ALDI' for s in lines[:4]):return None
    if not any('IVA NETO TOTAL IVA BRUTO' in s for s in lines):return None
    if parent is None or parent.kind!='product' or parent.source_lines!=[index+1] or parent.quantity is not None:return None
    if parent.weighted_relationship or set(parent.ambiguities)-{'missing_amount'}:return None
    if exclusion(parent.raw_text) or service_kind(parent.name or ''):return None
    if index<0:return None
    m=grammar.fullmatch(lines[index].strip())
    if not m:return None
    try:
        obs={o['source_index']:o for o in g['observations']}
        ds=[obs[i] for i in g['line_sources'][index]];ps=[obs[i] for i in g['line_sources'][index+1]]
        if len(ds)!=1 or len(ps) not in (2,3):return None
        if ' '.join(o['raw_text'] for o in sorted(ds,key=lambda o:o['x']))!=lines[index].strip():return None
        if ' '.join(o['raw_text'] for o in sorted(ps,key=lambda o:o['x']))!=lines[index+1].strip():return None
        amounts=[(o,ALDI_AMOUNT.fullmatch(o['raw_text'])) for o in ps if ALDI_AMOUNT.fullmatch(o['raw_text'])]
        names=[o for o in ps if re.search('[A-Za-zÁÉÍÓÚÑ]',o['raw_text']) and not ALDI_AMOUNT.fullmatch(o['raw_text']) and not ALDI_TAX_MARKER.fullmatch(o['raw_text'])]
        if len(names)!=1 or len(amounts)!=1:return None
        name=names[0];price,pm=amounts[0];detail=ds[0]
        markers=[(o,ALDI_TAX_MARKER.fullmatch(o['raw_text'])) for o in ps if ALDI_TAX_MARKER.fullmatch(o['raw_text'])]
        if len(ps)!=2+len(markers) or len(markers)>1 or (markers and pm[2]):return None
        if exclusion(name['raw_text']) or service_kind(name['raw_text']):return None
        cy=lambda o:o['y']+o['height']/2
        h=max(name['height'],price['height']);dy=cy(detail)-cy(name)
        if min(h,detail['height'])<=0 or price['x']<=name['x']+name['width']:return None
        if abs(cy(price)-cy(name))>h or not 0<dy<=2.5*max(h,detail['height']):return None
        if not .5*h<=detail['x']-name['x']<=6*h:return None
        used={o['source_index'] for o in ds+ps}
        # Competing numeric or text observation on the parent band blocks ownership.
        if any(o['source_index'] not in used and abs(cy(o)-cy(name))<.5*h
               and re.search(r'[\w]',o['raw_text']) for o in obs.values()):return None
        codes=aldi_tax_codes(lines,index+1)
        if pm[2] and not any(c['source_index']==price['source_index'] and c['span']==list(pm.span(2)) for c in codes):return None
        if markers:
            marker,mm=markers[0]
            if marker['x']<price['x']+price['width'] or abs(cy(marker)-cy(price))>h:return None
            if not any(c['source_index']==marker['source_index'] and c['span']==list(mm.span(1)) for c in codes):return None
        total=Decimal(pm[1].replace(',','.'))
        if parent.amount is not None and parent.amount!=total:return None
        proof=numeric_proof(m,ds,total)
        if proof is None:return None
        weight,rate,spans=proof
        result={'direction':'next','parent_line':index+1,'detail_line':index,
            'weight_kg':str(weight),'rate_eur_per_kg':str(rate),'printed_line_total':str(total),
            'provenance':{'detail_observations':ds,'parent_observations':ps,'spans':spans,
                'total_span':{'observation_id':price['source_index'],'span':list(pm.span(1))},
                'iva_excluded':codes,
                'arithmetic':{'weight':str(weight),'rate':str(rate),'rounded':str(total),'rounding':'ROUND_HALF_UP'},
                'layout':'native_aldi_next','vertical_distance':dy}}
        if not weighted:
            result.pop('weight_kg');result.pop('rate_eur_per_kg')
            result.update(purchase_quantity=str(weight),unit_price=str(rate),quantity_semantics='purchase_line_units')
            result['provenance']['spans']={'quantity':spans['weight'],'unit_price':spans['rate']}
            result['provenance']['arithmetic']={'quantity':str(weight),'unit_price':str(rate),'rounded':str(total),'rounding':'ROUND_HALF_UP'}
            result['provenance']['layout']='native_aldi_integer_next'
        return result
    except (KeyError,IndexError,TypeError,ValueError):return None
