from decimal import Decimal as D
import pytest
from assistant_foundation.quantities import parse, aggregate


@pytest.mark.parametrize('text,size,unit,pack',[
 ('1L','1','l',None),('1 L','1','l',None),('500ML','500','ml',None),
 ('500 ml','500','ml',None),('1KG','1','kg',None),('250G','250','g',None),
 ('6X1L','1','l','6'),('6 x 1 L','1','l','6'),('2X500ML','500','ml','2')])
def test_package(text,size,unit,pack):
    p=parse('LECHE '+text)
    assert p['unit_size']==D(size) and p['unit_size_unit']==unit
    assert p['pack_count']==(D(pack) if pack else None)
    assert p['purchase_quantity'] is None and p['total_volume'] is None
    assert not p['eligibility']['volume']


def confirmed(name,**kwargs):
    return parse(name,trusted_fields=('purchase_quantity','package','line_total','currency'),**kwargs)


def test_pack_is_not_occurrences():
    p=confirmed('LECHE 6x1L',purchase_quantity=1,purchase_unit='pcs',line_total='9',currency='EUR')
    assert p['total_quantity']==1 and p['contained_units']==6
    assert p['package_quantity']==1 and p['total_volume']==6
    assert p['normalized_unit_price']['per_l']==D('1.5')
    assert aggregate([(1,p)])['occurrence_count']==1


def test_weight_and_volume_without_price():
    for text,field,expected in [('2x500ml','total_volume','1'),('250g','total_weight','.25'),('1kg','total_weight','1')]:
        p=confirmed(text,purchase_quantity=1,purchase_unit='pcs')
        assert p[field]==D(expected)
        assert p['normalized_unit_price']=={'per_l':None,'per_kg':None}
    p=confirmed('POLLO',purchase_quantity='500',purchase_unit='g')
    assert p['total_weight']==D('.5')


@pytest.mark.parametrize('name',['12345','LECHE 1L 500ml','LECHE 2x6x1L','LECHE 0L'])
def test_ambiguous(name):
    p=confirmed(name,purchase_quantity=1,purchase_unit='pcs')
    assert p['total_volume'] is None


def test_partial_coverage_and_paired_rates():
    a=confirmed('LECHE 1L',purchase_quantity=2,purchase_unit='pcs',line_total=4,currency='EUR')
    b=confirmed('LECHE',line_total=9,currency='EUR')
    c=confirmed('LECHE 500ml',purchase_quantity=1,purchase_unit='pcs')
    r=aggregate([(1,a),(2,b),(3,c)])
    assert r['known_totals']['spend']['EUR']==13
    assert r['known_totals']['volume']['volume']==D('2.5')
    assert r['rates']['price_per_l']['EUR']==2  # 4/2, not 13/2.5
    assert r['coverage']['price_per_l']['included_items']==1
    assert r['coverage']['volume']['missing_items']==1
    assert not r['rates']['price_per_kg']


def test_no_trust_no_aggregate():
    p=parse('LECHE 1L',purchase_quantity=1,purchase_unit='pcs',line_total=2,currency='EUR')
    r=aggregate([(1,p)])
    assert r['occurrence_count']==1
    assert r['known_totals']['spend']=={} and r['known_totals']['volume']=={}


def test_nonfinite():
    with pytest.raises(ValueError): parse('milk',purchase_quantity='NaN')
