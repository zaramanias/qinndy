import copy
from decimal import Decimal
import pytest
from ocr_layout import ReceiptLines
from receipt_items import extract_receipt_items
from assistant_foundation.verification import verify
from assistant_foundation.quantities import aggregate
from receipt_weight_relationship import resolve_integer_next


def fixture(detail='3 × 0,96 €',amount='2,88',name='LECHE',code='3'):
 def o(i,text,x,y,w,tokens=None):return {'source_index':i,'raw_text':text,'text':text,'x':x,'y':y,'width':w,'height':.02,'tokens':tokens or []}
 money=amount+' € '+code
 obs=[o(0,detail,.15,.82,.4),o(1,name,.1,.79,.25),o(2,money,.6,.79,.22,[
  {'text':amount,'span':[0,len(amount)],'x':.6,'y':.79,'width':.08,'height':.02},
  {'text':code,'span':[len(amount)+3,len(money)],'x':.8,'y':.79,'width':.02,'height':.02}])]
 return ReceiptLines(['ALDI','ARTICULOS',detail,name+' '+money,'TOTAL '+amount,'IVA NETO TOTAL IVA BRUTO'],geometry={
  'coordinates':'normalized-bottom-left','warnings':[],'observations':obs,'line_sources':[[],[],[0],[1,2],[],[]]})

@pytest.mark.parametrize('n,price,total',[('3','0,96','2,88'),('6','0,26','1,56'),('2','0,20','0,40'),('1','0,99','0,99')])
def test_purchase_units_only(n,price,total):
 lines=fixture(f'{n} × {price} € = {total}',total);before=copy.deepcopy(lines.geometry)
 ex=extract_receipt_items(lines);assert len(ex.items)==1
 item=ex.items[0];r=item.quantity_relationship
 assert r['purchase_quantity']==n and r['quantity_semantics']=='purchase_line_units'
 assert r['provenance']['spans'].keys()=={'quantity','unit_price'}
 result=verify(item,ex,lines)
 assert result['purchase_quantity']==Decimal(n) and result['total_quantity']==Decimal(n)
 assert result['unit_price']==Decimal(price.replace(',','.'))
 for field in ('purchase_quantity','unit_price','printed_line_total'):assert result['verification'][field]['provenance']
 for field in ('pack_count','unit_size','total_weight','total_volume','package_quantity','contained_units'):assert result[field] is None
 assert not result['eligibility']['spend'] and result['verification']['line_total']['status']!='verified'
 assert lines.geometry==before and item.weighted_relationship is None
 assert aggregate([(1,result)])['known_totals']['purchased_units']['purchased_units']==Decimal(n)

@pytest.mark.parametrize('detail',['0 × 0,96 €','-1 × 0,96 €','1,5 × 0,96 €','3 0,96 €','3 × 0,97 €','3 × 0,96 € = 2,89','3 × LECHE 0,96 €','0,394 kg × 8,69 €/kg'])
def test_bad_or_weighted_grammar_never_integer(detail):
 lines=fixture(detail);ex=extract_receipt_items(lines)
 assert all(i.quantity_relationship is None for i in ex.items)

@pytest.mark.parametrize('change',['geometry','identity','legend','intervening','competing','span','iva'])
def test_fail_closed_layout(change):
 lines=fixture()
 if change=='geometry':lines.geometry=None
 if change=='identity':lines[0]='LIDL'
 if change=='legend':lines[-1]='OTHER'
 if change=='intervening':lines.insert(3,'OTRO 1,00');lines.geometry['line_sources'].insert(3,[])
 if change=='competing':
  other=copy.deepcopy(lines.geometry['observations'][1]);other['source_index']=3
  lines.geometry['observations'].append(other);lines.geometry['line_sources'][3].append(3)
 if change=='span':lines.geometry['observations'][0]['raw_text']='3 × 0,96 € OTHER'
 if change=='iva':lines.geometry['observations'][2]['tokens'][1]['x']=.2
 ex=extract_receipt_items(lines);assert all(i.quantity_relationship is None for i in ex.items)


def test_existing_size_does_not_trigger_volume_from_new_quantity():
 lines=fixture(name='AGUA 0,5L');ex=extract_receipt_items(lines);p=verify(ex.items[0],ex,lines)
 assert p['unit_size']==Decimal('.5')
 assert p['total_volume'] is None and not p['eligibility']['volume']
 assert p['package_quantity'] is None and p['contained_units'] is None
