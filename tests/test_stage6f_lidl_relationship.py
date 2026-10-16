import copy
import pytest
from tests.synthetic_receipts import resolve_lidl_fixture as resolve

def real():
    # Invented minimal previous-product weighted layout, no historical source.
    lines=['LIDL','ARTICULOS','SYNTHETIC FOOD 2,00 B','0,500 kg x 4,00 EUR/kg']
    obs=[dict(source_index=0,raw_text='SYNTHETIC FOOD',x=.1,y=.8,width=.3,height=.03),
         dict(source_index=1,raw_text='2,00 B',x=.7,y=.8,width=.15,height=.03),
         dict(source_index=2,raw_text=lines[3],x=.12,y=.75,width=.6,height=.03)]
    return dict(lines=lines,geometry=dict(coordinates='normalized-bottom-left',observations=obs,line_sources=[[],[],[0,1],[2]]))

def test_weight_relationship_and_no_quantity_inference():
    d=real();before=copy.deepcopy(d);r=resolve(d['lines'],d['geometry'])[0]
    assert d==before and r['product_line']==2 and r['detail_line']==3
    assert r['fields']['weight_kg']=='0.500' and r['fields']['line_total']=='2.00'
    assert all(r['fields'][k] is None for k in ('purchase_quantity','package_count','volume'))

@pytest.mark.parametrize('change',['merchant','multiple','geometry','arithmetic','missing_rate_unit'])
def test_fail_closed(change):
    d=real()
    if change=='merchant':d['lines'][0]='SYNTHETIC OTHER'
    if change=='multiple':d['geometry']['line_sources'][2].append(0)
    if change=='geometry':d['geometry']['observations'][2]['y']=.1
    if change=='arithmetic':d['geometry']['observations'][1]['raw_text']='2,01 B'
    if change=='missing_rate_unit':d['lines'][3]='0,500 kg x 4,00';d['geometry']['observations'][2]['raw_text']=d['lines'][3]
    rows=resolve(d['lines'],d['geometry']);assert not rows or rows[0]['fields'] is None
