"""Purpose-built invented OCR, never copied from a receipt or GOLD corpus."""
from ocr_layout import ReceiptLines

def identity_receipt():
    lines=['SYNTHETIC MARKET','ARTICULOS','1 AGUA SIN GAS FRIO 2,00',
           '1 12 HUEVOS GRANDES-L 5,00','TOTAL 7,00']
    observations=[dict(source_index=i,raw_text=t,text=t,x=.1,y=.9-i*.08,width=.8,height=.03,tokens=[]) for i,t in enumerate(lines)]
    geometry=dict(coordinates='normalized-bottom-left',warnings=[],observations=observations,line_sources=[[i] for i in range(len(lines))])
    return dict(lines=lines,raw_ocr='\n'.join(lines),geometry=geometry),7

import sqlite3
from pathlib import Path
from unittest.mock import patch
from assistant_foundation.writer import save
from assistant_foundation import identity_integration as integration
R=Path(__file__).resolve().parents[1]
def run(source,total,enabled=True):
 c=sqlite3.connect(':memory:')
 c.execute('CREATE TABLE expenses(id INTEGER PRIMARY KEY,user_id INTEGER,date TEXT,amount REAL)')
 c.execute("INSERT INTO expenses VALUES(1,3,'2026-09-01',?)",(total,));c.executescript((R/'assistant_foundation/schema.sql').read_text())
 if enabled:out=save(c,3,1,source,total)
 else:
  with patch.object(integration,'after_verification',side_effect=lambda item,parsed,*args,**kw:parsed):out=save(c,3,1,source,total)
 stored={t:c.execute('SELECT * FROM '+t).fetchall() for t in ['assistant_receipt_items','assistant_item_quantities','assistant_parse_runs','assistant_receipt_sources']}
 # created_at only is nondeterministic between runs; compare core data.
 stored['assistant_parse_runs']=[x[:-1] for x in stored['assistant_parse_runs']]
 stored['assistant_receipt_sources']=[x[:-1] for x in stored['assistant_receipt_sources']]
 assert all(row[6] is None for row in stored['assistant_receipt_items']) # product_id
 c.close();return out,stored


"""Human-approved Lidl weighted layout; experimental diagnostic sidecar only."""
import re,json,hashlib
from pathlib import Path
from decimal import Decimal,ROUND_HALF_UP
VERSION='lidl-previous-weight-human-v1'
DETAIL=re.compile(r'^(\d+[.,]\d+)\s+kg\s*[x×х]\s*(\d+[.,]\d{2})\s+(?:EUR|€)/kg$',re.I)
AMOUNT=re.compile(r'^(\d+[.,]\d{2})(?:\s+[A-Z])?$')
def center(o):return o['y']+o['height']/2

def resolve_lidl_fixture(lines,geometry):
    if not any(re.fullmatch(r'LIDL(?: SUPERMERCADOS S\.A\.U\.)?',s.strip(),re.I) for s in lines[:5]):return []
    if geometry.get('coordinates')!='normalized-bottom-left':return []
    obs={o['source_index']:o for o in geometry['observations']};sources=geometry['line_sources'];result=[]
    for i,text in enumerate(lines):
        if not re.search(r'kg\s*[x×х]',text,re.I):continue
        r=dict(detail_line=i,product_line=None,relationship='unknown',fields=None,reason='detail_format_not_explicit',rule_version=VERSION,authority='explicit human-approved Lidl weighted previous-product rule');result.append(r)
        m=DETAIL.fullmatch(text.strip())
        if not m or i==0:continue
        ds=[obs[j] for j in sources[i]];ps=[obs[j] for j in sources[i-1]]
        # Strict native reassembly: no text cleanup or invented values.
        if ' '.join(o['raw_text'] for o in sorted(ds,key=lambda o:o['x']))!=text:continue
        names=[o for o in ps if re.search('[A-Za-zÁÉÍÓÚÑ]',o['raw_text']) and not AMOUNT.fullmatch(o['raw_text'])]
        prices=[(o,AMOUNT.fullmatch(o['raw_text'])) for o in ps if AMOUNT.fullmatch(o['raw_text'])]
        r['reason']='parent_not_unique'
        if len(names)!=1 or len(prices)!=1 or len(ps)!=2:continue
        n=names[0];po,pm=prices[0]
        if re.match(r'^(?:TOTAL|SUBTOTAL|IVA|TAX|DESC|EFECTIVO|CAMBIO|TARJETA|A PAGAR)\b',n['raw_text'],re.I):continue
        h=max(n['height'],po['height']);dy=center(n)-sum(center(o) for o in ds)/len(ds)
        r['reason']='incompatible_geometry'
        if po['x']<=n['x']+n['width'] or abs(center(po)-center(n))>h:continue
        if not 0<dy<=2.5*max(h,max(o['height'] for o in ds)):continue
        if not 0<=min(o['x'] for o in ds)-n['x']<=5*h:continue
        if max(center(o) for o in ds)-min(center(o) for o in ds)>max(o['height'] for o in ds):continue
        weight=Decimal(m[1].replace(',','.'));rate=Decimal(m[2].replace(',','.'));total=Decimal(pm[1].replace(',','.'))
        expected=(weight*rate).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)
        r['reason']='arithmetic_mismatch'
        if weight<=0 or rate<0 or expected!=total:continue
        # Exact native span references for every numeric input across split observations.
        spans={};offset=0
        for o in sorted(ds,key=lambda o:o['x']):
            for key,group in [('weight',1),('rate',2)]:
                start,end=m.span(group)
                if offset<=start and end<=offset+len(o['raw_text']):spans[key]={'observation_id':o['source_index'],'span':[start-offset,end-offset]}
            offset+=len(o['raw_text'])+1
        if len(spans)!=2:r['reason']='numeric_span_not_unique';continue
        r.update(product_line=i-1,relationship='detail_to_previous_product',reason='human_layout_and_rounded_arithmetic',fields={'weight_kg':str(weight),'unit_price_by_weight':{'value':str(rate),'unit':'EUR/kg'},'line_total':str(total),'quantity_semantics':'weighted_product','purchase_quantity':None,'package_count':None,'package_size':None,'volume':None},provenance={'detail_observations':ds,'product_observations':ps,'native_numeric_spans':spans,'total_span':{'observation_id':po['source_index'],'span':list(pm.span(1))},'arithmetic':{'weight':str(weight),'rate':str(rate),'rounded_product':str(expected),'printed_total':str(total),'rounding':'ROUND_HALF_UP to 0.01'},'direction':'previous','adjacent_grouped_rows':True})
    return result
