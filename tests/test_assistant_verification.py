from decimal import Decimal
from receipt_items import extract_receipt_items
from assistant_foundation.verification import verify
from assistant_foundation.quantities import aggregate


def run(row,extra=(),total=4):
    lines=['SHOP','ARTICULOS',row,*extra,f'TOTAL {total:.2f} EUR']
    result=extract_receipt_items(lines,total=total)
    item=next(i for i in result.items if i.kind=='product')
    return verify(item,result,lines),item,result,lines


def test_explicit_fields():
    p,*_=run('LECHE 1L 2 x 2,00 4,00')
    assert p['verification']['name']['status']=='verified'
    assert p['verification']['unit_price']['status']=='verified'
    assert p['total_volume']==2 and p['eligibility']['spend']
    assert p['normalized_unit_price']['per_l']==2
    assert p['verification']['normalized_product']['status']=='verified'
    assert p['verification']['normalized_product']['value']=='milk'


def test_unknown_quantity_independent_spend():
    p,*_=run('LECHE 1L 4,00')
    assert p['eligibility']['spend'] and not p['eligibility']['volume']
    assert p['verification']['purchase_quantity']['status']=='unknown'


def test_arithmetic_mismatch():
    p,*_=run('LECHE 1L 2 x 3,00 4,00')
    assert not p['eligibility']['spend'] and not p['eligibility']['volume']
    assert p['verification']['purchase_quantity']['status']=='ambiguous'


def test_discount_unlinked():
    p,*_=run('LECHE 4,00',['Desc. -1,00'],3)
    assert not p['eligibility']['spend']
    assert p['verification']['name']['status']=='verified'


def test_partial_receipt_not_blocked_by_missing_rows():
    p,*_=run('LECHE 4,00',total=10)
    assert p['eligibility']['spend']
    assert not p['signals']['receipt_reconciled']


def test_accidental_total_match_not_verification():
    p,item,result,lines=run('LECHE 4,00')
    item.ambiguities.append('possible_wrapped_description')
    p=verify(item,result,lines)
    assert not p['eligibility']['spend'] and not p['eligibility']['search']


def test_correction_priority():
    _,item,result,lines=run('LECHE 4,00')
    item.finance_reasons.append('uncertain')
    p=verify(item,result,lines,corrections={'line_total':{'value':Decimal('3.5'),'source':'authenticated-editor:future'}})
    assert p['verification']['line_total']['status']=='user-corrected'
    assert p['line_total']==Decimal('3.5') and p['eligibility']['spend']


def test_coverage():
    a,*_=run('LECHE 1L 2 x 2,00 4,00')
    b,*_=run('LECHE 4,00')
    r=aggregate([(1,a),(2,b)])
    assert r['coverage']['spend']['included_items']==2
    assert r['coverage']['volume']['included_items']==1


def test_explicit_discount_link():
    p,*_=run('123456 LECHE 4,00',['DESCUENTO ARTICULO 123456 -1,00'],3)
    assert p['line_total']==3 and p['eligibility']['spend']


def test_global_discount_not_allocated():
    p,*_=run('LECHE 4,00',['DESCUENTO TOTAL -1,00'],3)
    assert not p['eligibility']['spend']


def test_diagnostic_no_service_or_db(monkeypatch,capsys):
    import sys
    import db
    from assistant_foundation import diagnose
    def forbidden(*args,**kwargs): raise AssertionError('DB access')
    monkeypatch.setattr(db,'get_connection',forbidden)
    monkeypatch.setattr(diagnose,'recognize_receipt',lambda _:['SHOP','ARTICULOS','LECHE 4,00','TOTAL 4,00 EUR'])
    monkeypatch.setattr(sys,'argv',['diagnose','image.jpg'])
    diagnose.main()
    assert 'verification' in capsys.readouterr().out
