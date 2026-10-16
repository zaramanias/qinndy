from decimal import Decimal as D
import pytest
from item_classifier import classify_item
from receipt_items import extract_receipt_items
from receipt_content_analysis import analyze_item_categories
from receipt_items_diagnose import diagnose


@pytest.mark.parametrize('text,kind,category', [
    ('POLLO', 'food', 'groceries'), ('CAMISETA', 'clothing', 'clothing'),
    ('STABILO POINT 88 NEG', 'stationery', None), ('STABILO', 'stationery', None),
    ('LÁPIZ', 'stationery', None), ('CUADERNO', 'stationery', None),
    ('PAPEL IMPRESORA A4', 'stationery', None), ('COLA BLANCA', 'stationery', None),
    ('JUGUETE', 'toy', None), ('PELUCHE', 'toy', None),
    ('BOLSA REGALO', 'gift_packaging', None), ('XYZ', None, None),
    ('POLLO CAMISETA', None, None),
])
def test_type_does_not_imply_purpose(text, kind, category):
    c = classify_item(text)
    assert (c.product_type, c.category_id) == (kind, category)
    if kind and category is None:
        assert c.reason == 'ambiguous_purchase_purpose'


def test_stationery_dominance_is_not_financial_dominance():
    r = analyze_item_categories(extract_receipt_items(
        ['ARTICULOS', 'STABILO 70,00', 'POLLO 30,00', 'TOTAL 100,00'], D('100')))
    assert r.items[0].classification.product_type == 'stationery'
    assert r.items[0].classification.category_id is None and not r.items[0].included
    assert r.category_totals == {'groceries': D('30')}
    assert r.unknown_total == 70 and r.proposal.category is None
    assert not r.all_items_reliable


def test_food_partial_majority_remains_provisional_with_unknown_purpose():
    r = analyze_item_categories(extract_receipt_items(
        ['ARTICULOS', 'POLLO 70,00', 'PAPEL IMPRESORA 30,00', 'TOTAL 100,00'], D('100')))
    assert r.category_totals == {'groceries': D('70')}
    assert r.proposal.category == 'groceries' and r.proposal.provisional
    assert r.unknown_total == 30


def test_cli_exposes_separate_fields_and_charter_unchanged():
    r = diagnose({'lines': ['Charter', 'CANT ARTICULO', '1 NAPOLITANA 0,95',
                            '1 V.TINTO EL COTO 6,55', 'TOTAL 7,50']})
    a = r['content_analysis']
    assert a['items'][0]['classification']['product_type'] == 'food'
    assert a['items'][0]['classification']['category_id'] == 'groceries'
    assert a['category_totals'] == {'groceries': D('7.50')}
    assert a['proposal']['category'] == 'groceries'
