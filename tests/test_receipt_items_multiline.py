from decimal import Decimal
import json
from pathlib import Path

import pytest
from receipt_items import extract_receipt_items


def extract(*rows):
    return extract_receipt_items(['ARTICULOS', *rows, 'TOTAL 9,31'], '9.31')




def test_next_product_after_suffix_stays_separate():
    r=extract('3014741 papel impresora a4 3,49','500hojas','3210125 PAN 1,00')
    assert [i.name for i in r.items]==['papel impresora a4 500hojas','PAN']


def test_next_article_does_not_supply_missing_previous_price():
    r=extract('3014741 PAPEL','3210125 PAN 1,00')
    assert len(r.items)==2 and r.items[0].amount is None
    assert r.items[1].name=='PAN'


def test_discount_after_product_or_unpriced_name_never_joins():
    for product in ['3014741 PAPEL 3,49','3014741 PAPEL']:
        r=extract(product,'Desc. -0,50')
        assert len(r.items)==2
        assert r.items[1].kind=='discount' and r.items[1].source_lines==[2]


def test_weight_line_keeps_quantity_semantics():
    r=extract('3014741 POLLO 4,56','0,557 kg x 8,19 EUR/kg')
    assert len(r.items)==1 and r.items[0].name=='POLLO'
    assert r.items[0].quantity is None and r.items[0].weighted_relationship is None
    assert r.items[0].amount==Decimal('4.56')


@pytest.mark.parametrize('boundary',['GRACIAS POR SU COMPRA','TOTAL 3,49','IVA 0,50'])
def test_service_and_total_do_not_join(boundary):
    r=extract('3014741 PAPEL 3,49',boundary)
    assert len(r.items)==1 and r.items[0].name=='PAPEL'


@pytest.mark.parametrize('text',['AZUL','OTRO PRODUCTO','500hojas 1,00','Descuento especial'])
def test_ambiguous_or_priced_text_not_appended(text):
    r=extract('3014741 PAPEL 3,49',text)
    assert r.items[0].name=='PAPEL'
    assert len(r.items)==2


@pytest.mark.parametrize('gap',['','Dpto:0066 Codigo: 123','Desc. -0,10'])
def test_suffix_cannot_cross_boundary(gap):
    r=extract('3014741 PAPEL 3,49',gap,'500hojas')
    assert r.items[0].name=='PAPEL'
    assert r.items[-1].amount is None


def test_uncoded_product_is_insufficient_evidence():
    r=extract('PAPEL 3,49','500hojas')
    assert len(r.items)==2 and r.items[-1].amount is None
