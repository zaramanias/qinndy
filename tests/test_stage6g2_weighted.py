import copy
from decimal import Decimal
import pytest
from ocr_layout import ReceiptLines
from receipt_items import extract_receipt_items
from assistant_foundation.verification import verify


def fixture(detail='0,557 kg × 8,19 EUR/kg = 4,56',amount='4,56'):
 def o(i,text,x,y,w):return {'source_index':i,'raw_text':text,'text':text,'x':x,'y':y,'width':w,'height':.02,'tokens':[]}
 obs=[o(0,'PECHUGA',.1,.8,.2),o(1,amount,.7,.8,.08),o(2,detail,.14,.77,.6)]
 return ReceiptLines(['LIDL','ARTICULOS','PECHUGA '+amount,detail,'TOTAL '+amount],geometry={'coordinates':'normalized-bottom-left','warnings':[],
 'observations':obs,'line_sources':[[],[],[0,1],[2],[]]})

def process(lines):
 ex=extract_receipt_items(lines,total='4.56');return ex,ex.items[0],verify(ex.items[0],ex,lines)

@pytest.mark.parametrize('detail,amount',[('0,557 kg × 8,19 EUR/kg = 4,56','4,56'),('0,500 kg × 8,00 €/kg = 4,00','4,00'),('0,557 kg × 8,19 EUR/kg','4,56')])
def test_previous_explicit_native_proof(detail,amount):
 lines=fixture(detail,amount);old=copy.deepcopy(lines.geometry)
 ex,item,parsed=process(lines)
 assert len(ex.items)==1 and item.weighted_relationship['direction']=='previous'
 assert item.quantity is None and item.quantity_unit is None
 assert item.weighted_relationship['printed_line_total']==amount.replace(',','.')
 assert parsed['verification']['weight']['status']=='verified'
 assert parsed['verification']['unit_price_by_weight']['unit']=='EUR/kg'
 assert parsed['verification']['purchase_quantity']['value'] is None
 assert parsed['verification']['pack']['value'] is None and parsed['total_volume'] is None
 assert parsed['verification']['unit_price']['value'] is None
 assert lines.geometry==old and item.weighted_relationship['provenance']['spans']

@pytest.mark.parametrize('change',['arithmetic','kg','rate','geometry','ambiguous','intervening','competing','before','aldi','product_text','native_conflict'])
def test_fail_closed(change):
 lines=fixture()
 if change in ('arithmetic','kg','rate','product_text'):
  detail={'arithmetic':'0,557 kg × 8,19 EUR/kg = 4,99','kg':'0,557 × 8,19 EUR/kg = 4,56','rate':'0,557 kg × 8,19 = 4,56','product_text':'0,557 kg PECHUGA × 8,19 EUR/kg = 4,56'}[change]
  lines[3]=detail;lines.geometry['observations'][2]['raw_text']=detail
 if change=='geometry':lines.geometry=None
 if change=='aldi':lines[0]='ALDI'
 if change in ('ambiguous','competing'):
  other=copy.deepcopy(lines.geometry['observations'][0 if change=='ambiguous' else 1]);other['source_index']=3
  lines.geometry['observations'].append(other);lines.geometry['line_sources'][2].append(3)
 if change=='intervening':lines[2]='OTHER PRODUCT 4,56'
 if change=='before':lines[2],lines[3]=lines[3],lines[2];lines.geometry['line_sources'][2],lines.geometry['line_sources'][3]=lines.geometry['line_sources'][3],lines.geometry['line_sources'][2]
 if change=='native_conflict':lines.geometry['observations'][2]['raw_text']='0,557 kg × 9,19 EUR/kg = 4,56'
 ex=extract_receipt_items(lines,total=4.56)
 assert all(i.weighted_relationship is None for i in ex.items)


def test_unallocated_discount_not_net_evidence():
 lines=fixture();lines.insert(4,'Desc. -0,10');lines.geometry['line_sources'].insert(4,[])
 ex=extract_receipt_items(lines,total='4.46');item=ex.items[0]
 # Force unresolved allocation as receipt finance may not attach the printed discount.
 item.net_amount=None;item.finance_reasons=['unallocated_discount_prevents_net_assignment']
 result=verify(item,ex,lines)
 assert result['verification']['printed_line_total']['value']==Decimal('4.56')
 assert result['verification']['line_total']['status']!='verified'
 assert result['eligibility']['spend'] is False
