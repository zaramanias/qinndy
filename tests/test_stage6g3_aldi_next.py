import copy,json
from pathlib import Path
from decimal import Decimal
import pytest
from ocr_layout import ReceiptLines
from receipt_items import extract_receipt_items
from receipt_weight_relationship import resolve_next,resolve
from assistant_foundation.verification import verify
ROOT=Path(__file__).resolve().parents[1]

def fixture(detail='0,394 kg × 8,69 €/kg',amount='3,42',code='3'):
 def o(i,text,x,y,w,tokens=None):return {'source_index':i,'raw_text':text,'text':text,'x':x,'y':y,'width':w,'height':.02,'tokens':tokens or []}
 money=amount+' € '+code
 obs=[o(0,detail,.15,.82,.6),o(1,'POLLO',.1,.79,.25),o(2,money,.6,.79,.22,[
  {'text':amount,'span':[0,len(amount)],'x':.6,'y':.79,'width':.08,'height':.02},
  {'text':code,'span':[len(amount)+3,len(money)],'x':.8,'y':.79,'width':.02,'height':.02}])]
 return ReceiptLines(['ALDI','ARTICULOS',detail,'POLLO '+money,'TOTAL '+amount,'IVA NETO TOTAL IVA BRUTO'],geometry={
  'coordinates':'normalized-bottom-left','warnings':[],'observations':obs,'line_sources':[[],[],[0],[1,2],[],[]]})

@pytest.mark.parametrize('weight,rate,total',[('0,394','8,69','3,42'),('0,544','6,39','3,48'),('0,438','2,49','1,09'),('0,554','2,19','1,21'),('.394','8.69','3.42')])
def test_aldi_next_proof(weight,rate,total):
 lines=fixture(f'{weight} kg × {rate} €/kg',total);before=copy.deepcopy(lines.geometry)
 ex=extract_receipt_items(lines,total=total.replace(',','.'));assert len(ex.items)==1
 item=ex.items[0];r=item.weighted_relationship
 assert r['direction']=='next' and r['parent_line']==3 and r['detail_line']==2
 assert Decimal(r['printed_line_total'])==Decimal(total.replace(',','.'))
 result=verify(item,ex,lines)
 for f in ('weight','unit_price_by_weight','printed_line_total'):
  assert result['verification'][f]['status']=='verified' and result['verification'][f]['provenance']['spans']
 assert item.quantity is None and result['verification']['purchase_quantity']['value'] is None
 assert result['verification']['pack']['value'] is None and result['total_volume'] is None
 assert result['verification']['line_total']['status']!='verified'  # parsed net not repaired
 assert lines.geometry==before
 assert resolve(lines,2,item) is None  # never PREVIOUS in Aldi

@pytest.mark.parametrize('code',['2','3','4'])
def test_iva_codes_are_not_amount_or_quantity(code):
 ex=extract_receipt_items(fixture(code=code));r=ex.items[0].weighted_relationship
 assert r and r['printed_line_total']=='3.42' and ex.items[0].quantity is None
 assert r['provenance']['iva_excluded'][0]['text']==code

@pytest.mark.parametrize('change',['geometry','kg','rate','arithmetic','repeated_total','intervening','ambiguous','competing','identity','legend','product_text','code_geometry'])
def test_aldi_fail_closed(change):
 lines=fixture()
 if change=='geometry':lines.geometry=None
 if change in ('kg','rate','arithmetic','repeated_total','product_text'):
  text={'kg':'0,394 × 8,69 €/kg','rate':'0,394 kg × 8,69 €','arithmetic':'0,394 kg × 9,69 €/kg','repeated_total':'0,394 kg × 8,69 €/kg = 3,43','product_text':'0,394 kg POLLO × 8,69 €/kg'}[change]
  lines[2]=text;lines.geometry['observations'][0]['raw_text']=text
 if change=='identity':lines[0]='LIDL'
 if change=='legend':lines[-1]='OTHER'
 if change=='intervening':
  lines.insert(3,'OTRO 2,00');lines.geometry['line_sources'].insert(3,[])
 if change in ('ambiguous','competing'):
  obs=copy.deepcopy(lines.geometry['observations'][1 if change=='ambiguous' else 2]);obs['source_index']=3
  lines.geometry['observations'].append(obs);lines.geometry['line_sources'][3].append(3)
 if change=='code_geometry':lines.geometry['observations'][2]['tokens'][1]['x']=.2
 ex=extract_receipt_items(lines)
 assert all(item.weighted_relationship is None for item in ex.items)


def test_synthetic_next_relationship_is_not_previous():
 lines=fixture('0,500 kg × 4,00 €/kg','2,00')
 ex=extract_receipt_items(lines,total='2.00')
 links=[i.weighted_relationship for i in ex.items if i.weighted_relationship]
 assert len(links)==1 and links[0]['direction']=='next'
 assert links[0]['parent_line']==3
