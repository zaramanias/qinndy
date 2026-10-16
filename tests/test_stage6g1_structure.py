import copy,json
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
import pytest
from ocr_layout import ReceiptLines
from receipt_items import extract_receipt_items
from receipt_item_structure import exclusion,aldi_tax_codes,quantity_is_tax_code
from assistant_foundation.verification import verify

@pytest.mark.parametrize('text,reason',[
 ('Imp. especiales 0,32','excise_tax'),('Estatales (general y especial): 422.69','excise_tax'),
 ('Acumula al cheque 0,50','loyalty_credit'),('NIE Socio-Cliente Z0958****','customer_identifier'),
 ('Socio-Cliente 1234','customer_identifier'),('Precio unitario 3,25','unit_price_detail'),
 ('Productos Plásticos (Ley 7/2022) 0,01','statutory_plastic_fee'),
 ('0,916 kg 2,65 €/kg 2,43','standalone_weighted_detail'),
 ('0,557 kg × 8,19 EUR/kg 4,56','standalone_weighted_detail')])
def test_guards_preserve_neighboring_products_and_raw(text,reason):
 lines=['ARTICULOS','PAN 1,00',text,'LECHE 2,00','TOTAL 3,00'];before=list(lines)
 result=extract_receipt_items(lines,total=3)
 assert [i.name for i in result.items]==['PAN','LECHE']
 assert result.excluded_lines[0]['raw_text']==text
 assert result.excluded_lines[0]['reason']==reason
 assert result.excluded_lines[0]['financial_assignment'] is None
 assert lines==before

@pytest.mark.parametrize('text',[
 '0,916 kg 2,65 €/kg 2,99','MANDARINA 0,916 kg 2,65 €/kg 2,43',
 '0,916 2,65 2,43','0,916 kg 2,65 € 2,43',
 'Productos Plasticos 2,99','Precio especial 2,00','LECHE IVA 2,00'])
def test_similar_product_or_conflict_not_excluded(text):assert exclusion(text) is None

def test_weight_native_conflict():
 lines=ReceiptLines(['ARTICULOS','0,916 kg 2,65 €/kg 2,43'],geometry={'observations':[],'line_sources':[[],[]]})
 assert not extract_receipt_items(lines).excluded_lines

def aldi():
 # Measured synthetic observations, not inferred from string order.
 name={'source_index':0,'raw_text':'PAN','x':.1,'y':.5,'width':.2,'height':.02,'tokens':[]}
 price={'source_index':1,'raw_text':'2,99 € 3','x':.6,'y':.5,'width':.2,'height':.02,
 'tokens':[{'text':'2,99','span':[0,4],'x':.6,'y':.5,'width':.08,'height':.02},
           {'text':'3','span':[7,8],'x':.78,'y':.5,'width':.02,'height':.02}]}
 return ReceiptLines(['ALDI','PAN 2,99 € 3','IVA NETO TOTAL IVA BRUTO'],geometry={
  'coordinates':'normalized-bottom-left','observations':[name,price],'line_sources':[[],[0,1],[]],'warnings':[]})

def test_aldi_code_provenance_not_quantity():
 lines=aldi();before=copy.deepcopy(lines.geometry);ref={'source_index':1,'span':[7,8]}
 assert quantity_is_tax_code(lines,[1],ref)
 assert not quantity_is_tax_code(lines,[1],{'source_index':1,'span':[0,4]})
 assert lines.geometry==before
 result=extract_receipt_items(['ARTICULOS','PAN 2,99'],total='2.99');item=result.items[0]
 item.source_lines=[1]
 fake={'purchase_quantity':Decimal(3),'line_total':Decimal('2.99'),'reason':'fixture', 'evidence':{'quantity':ref}}
 with patch('assistant_foundation.geometry_columns.evidence',return_value=fake):
  parsed=verify(item,result,lines)
 assert parsed['verification']['purchase_quantity']['value'] is None
 assert parsed['verification']['purchase_quantity']['reason']=='aldi_iva_code_not_quantity'

@pytest.mark.parametrize('change',['merchant','legend','geometry','column','overlap'])
def test_aldi_requires_native_layout(change):
 lines=aldi()
 if change=='merchant':lines[0]='OTHER'
 if change=='legend':lines[2]='TOTAL'
 if change=='geometry':lines.geometry=None
 if change=='column':lines.geometry['observations'][1]['tokens'][1]['x']=.2
 if change=='overlap':lines.geometry['observations'][1]['tokens'][1]['y']=.9
 assert aldi_tax_codes(lines,1)==[]

def test_numeric_exclusion_does_not_authorize_finance():
 result=extract_receipt_items(['ARTICULOS','PAN 1,00','Acumula al cheque 0,50','TOTAL 1,00'],total=1)
 parsed=verify(result.items[0],result,['ARTICULOS','PAN 1,00','Acumula al cheque 0,50','TOTAL 1,00'])
 assert parsed['verification']['line_total']['status']!='verified'

@pytest.mark.parametrize('service',['Productos Plásticos (Ley 7/2022) 2,00','Acumula al cheque 2,00','Precio unitario 2,00','Estatales (general y especial): 2,00'])
def test_exclusion_alone_never_promotes_neighbor_financials(service):
 lines=['ARTICULOS','PAN 1,00',service,'TOTAL 1,00']
 # The pre-guard extractor counted the detached amount, causing unresolved finance.
 with patch('receipt_items.line_exclusion',return_value=None):
  before=extract_receipt_items(lines,total=1)
 after=extract_receipt_items(lines,total=1)
 b=next(i for i in before.items if i.name=='PAN');a=next(i for i in after.items if i.name=='PAN')
 assert verify(b,before,lines)['verification']['line_total']['status']!='verified'
 assert len(after.excluded_lines)==1 and len(after.items)==1
 result=verify(a,after,lines)['verification']['line_total']
 assert result['status']!='verified' and result['reason']=='unresolved_excluded_monetary_evidence'

@pytest.mark.parametrize('code',['2','3','4'])
def test_all_aldi_iva_codes_have_native_span(code):
 lines=aldi();o=lines.geometry['observations'][1]
 o['raw_text']='2,99 € '+code;o['tokens'][1]['text']=code
 assert aldi_tax_codes(lines,1)[0]['text']==code

def test_analysis_preserves_optional_geometry_without_lookup():
 from receipt_service import analyze_receipt
 from receipt_models import ReceiptResult
 lines=ReceiptLines(['ALDI','TOTAL 2,99'],geometry={'coordinates':'normalized-bottom-left','observations':[],'line_sources':[[],[]]},raw_ocr='original')
 with patch('receipt_service.recognize_receipt',return_value=lines), patch('receipt_service.parse_receipt',return_value=ReceiptResult('ALDI','groceries',2.99,'2026-09-01')), patch('receipt_service.lookup_merchant',side_effect=AssertionError('no network')):
  result=analyze_receipt('/fixture.jpg')
 assert result.item_source['geometry']==lines.geometry
 assert result.item_source['lines']==list(lines) and result.item_source['raw_ocr']=='original'
