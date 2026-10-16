import copy
from dataclasses import FrozenInstanceError
import pytest
from assistant_foundation.normalization_contract import Field, AliasReference, Normalization

def alias(status='reviewed'):
 return AliasReference('milk-whole','stage7a','v1',status,('review:1',))
def field(name='normalized_name',value='Молоко',source='alias_match',unit=None):
 return Field(name,value,source,'v1',('native:1:0-5',),'confirmed',unit)
def test_raw_immutable_and_roundtrip():
 n=Normalization('receipt:1:0','LECHE ENTERA', 'existing:milk',(field(),),(alias(),))
 with pytest.raises(FrozenInstanceError):n.raw_name='milk'
 d=n.to_dict();d['raw_name']='modified';assert n.raw_name=='LECHE ENTERA'
 assert Normalization.from_dict(n.to_dict())==n

def test_optional_old_record():
 n=Normalization.from_dict({'occurrence_ref':'old:1','raw_name':'Unknown'})
 assert n.product_id is None and not n.fields and n.raw_name=='Unknown'

def test_occurrences_keep_financial_evidence_separate():
 receipts=[{'quantity':'2','total':'3.00','unit_price':'1.50'},{'quantity':None,'total':'9.00'}];before=copy.deepcopy(receipts)
 overlays=[Normalization(str(i),'LECHE', 'existing:milk',aliases=(alias(),)) for i in range(2)]
 assert overlays[0].product_id==overlays[1].product_id and overlays[0].occurrence_ref!=overlays[1].occurrence_ref
 assert receipts==before

@pytest.mark.parametrize('name,value,unit',[('package_size','1.5','l'),('pack_count','500',None)])
def test_contents_cannot_be_purchase_quantity(name,value,unit):
 n=Normalization('r:1','PAPER',fields=(field(name,value,'receipt_explicit',unit),))
 assert 'purchase_quantity' not in n.to_dict() and n.fields[0].value==value

@pytest.mark.parametrize('status',['candidate','rejected'])
def test_aliases_do_not_merge(status):
 a=alias(status);assert Normalization('r:1','LECH',aliases=(a,)).product_id is None
 with pytest.raises(ValueError):Normalization('r:1','LECH','milk',aliases=(a,))

@pytest.mark.parametrize('source',['external_identity','alias_match','deterministic_normalization'])
def test_external_identity_not_numeric_evidence(source):
 with pytest.raises(ValueError):field('package_size','1','%s'%source,'l')

def test_no_receipt_financial_fields_and_unknown_version():
 with pytest.raises(ValueError):field('line_total','3.84')
 with pytest.raises(ValueError):Normalization.from_dict({'occurrence_ref':'x','raw_name':'X','quantity':1})
 with pytest.raises(ValueError):Normalization('x','X',version='future')

def test_provenance_and_field_status_independent():
 n=Normalization('x','X',fields=(field(),Field('brand','Possible','external_identity','catalog-v1',('catalog:1',),'probable')))
 assert Normalization.from_dict(n.to_dict()).fields[1].status=='probable'
 assert n.fields[0].evidence_refs==('native:1:0-5',)
 with pytest.raises(ValueError):Field('brand','X','external_identity','v1',(),'confirmed')
