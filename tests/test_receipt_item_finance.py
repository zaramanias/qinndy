from decimal import Decimal as D
import json
from pathlib import Path

import pytest
from receipt_items import extract_receipt_items
from receipt_content_analysis import analyze_item_categories


def test_no_discount_and_legacy_fields():
    r=extract_receipt_items(['ARTICULOS','1234567 PAN 2,00','TOTAL 2,00'], '2.00')
    p=r.items[0]
    assert (p.amount,p.gross_amount,p.discount_amount,p.net_amount)==(D('2'),D('2'),D('0'),D('2'))
    assert r.known_sum==2 and r.financials['net_reconciled']


def test_explicit_article_reference_and_no_double_subtraction():
    r=extract_receipt_items(['ARTICULOS','1234567 PAN 2,00','Descuento articulo 1234567 -0,50','TOTAL 1,50'], '1.50')
    p=r.items[0]
    assert p.amount==2 and p.gross_amount==2 and p.discount_amount==D('-.50') and p.net_amount==D('1.50')
    assert p.discount_source_lines==[2]
    assert r.known_sum==D('1.50')
    assert r.financials['accounted_payable_total']==D('1.50')
    assert r.financials['unallocated_amount']==0 and r.financials['net_reconciled']
    # Conservative legacy category consumer is not silently switched to net values.
    assert analyze_item_categories(r).category_totals=={}


def test_adjacency_does_not_confirm_link():
    r=extract_receipt_items(['ARTICULOS','PAN 1,09','Desc. -0,10','TOTAL 0,99'],'0.99')
    assert r.items[0].gross_amount==D('1.09') and r.items[0].net_amount is None
    assert r.financials['records'][0]['kind']=='unallocated_discount'
    assert not r.financials['net_reconciled']
    assert r.financials['unallocated_amount']==D('.99')


def test_multiple_explicit_discounts_count_once_each():
    r=extract_receipt_items(['ARTICULOS','1234567 PAN 2,00','DTO art. 1234567 -0,10','Descuento articulo 1234567 -0,20','TOTAL 1,70'],'1.70')
    assert r.items[0].discount_amount==D('-.30') and r.items[0].net_amount==D('1.70')
    assert r.financials['net_reconciled']


@pytest.mark.parametrize('label,kind',[('DESCUENTO TOTAL','receipt_discount'),('SALDO DESCONTADO','balance_redemption')])
def test_global_adjustment_not_item_discount(label,kind):
    r=extract_receipt_items(['ARTICULOS','PAN 108,88','TOT 108,88',f'{label} 1,37-','TOT 107,51','EFECTIVO 110,00','CAMBIO 2,49',f'{label} 1,37-'],'107.51')
    assert len(r.items)==1 and r.items[0].net_amount==D('108.88')
    assert r.items[0].discount_amount==0
    records=r.financials['records']
    assert [x['kind'] for x in records]==[kind,'payment','change']
    assert r.financials['receipt_adjustments_total']==D('-1.37')
    assert r.financials['accounted_payable_total']==D('107.51')
    assert r.financials['unallocated_amount']==0
    # Separate net view reconciles; legacy gross warning stays unchanged.
    assert r.financials['net_reconciled']
    assert 'item_sum_mismatch' in r.warnings


def test_weight_quantity_is_not_second_price():
    r=extract_receipt_items(['ARTICULOS','1234567 POLLO 4,56','0,557 kg x 8,19 EUR/kg','Descuento articulo 1234567 -0,56','TOTAL 4,00'],'4')
    p=r.items[0]
    # Plain text does not establish native PREVIOUS/NEXT ownership.
    assert p.quantity is None and p.weighted_relationship is None
    assert p.gross_amount==D('4.56') and p.net_amount==4
    assert 'line 2: weighted_relationship_unproven' in r.warnings
    assert not r.financials['net_reconciled']


def test_corrupted_lidl_price_is_not_repaired():
    r=extract_receipt_items(['ARTICULOS','PANEC. BLANCO -0,10','Desc. o 2m sorA 1,89 B','TOTAL 1,79'],'1.79')
    assert r.items[0].amount==D('-.10')
    assert r.items[0].gross_amount is None and r.items[0].net_amount is None
    assert r.financials['unallocated_amount']==D('1.79')
    assert 'missing_or_nonnegative_adjustment' in r.financials['reasons']


def test_negative_return_is_not_discount():
    r=extract_receipt_items(['ARTICULOS','RETURN -2,00','TOTAL -2,00'],'-2')
    assert r.items[0].kind=='product'
    assert r.items[0].gross_amount is None
    assert not r.financials['records']
    assert not r.financials['net_reconciled']


@pytest.mark.parametrize('discount',['Descuento articulo 9999999 -0,10','Descuento articulo 1234567 0,10','Desc. -0,10','Desc. 37-'])
def test_unconfirmed_or_malformed_discount_blocks_net(discount):
    r=extract_receipt_items(['ARTICULOS','1234567 PAN 1,00',discount,'TOTAL 0,90'],'0.90')
    assert r.items[0].net_amount is None and not r.financials['net_reconciled']


def test_duplicate_article_reference_is_ambiguous():
    r=extract_receipt_items(['ARTICULOS','1234567 PAN 1,00','1234567 PAN 1,00','Descuento articulo 1234567 -0,10','TOTAL 1,90'],'1.90')
    assert all(p.net_amount is None for p in r.items if p.kind=='product')


def test_excessive_discount_never_produces_negative_net():
    r=extract_receipt_items(['ARTICULOS','1234567 PAN 1,00','Descuento articulo 1234567 -2,00','TOTAL -1,00'],'-1')
    assert r.items[0].net_amount is None
    assert 'discounts_exceed_gross' in r.items[0].finance_reasons




def test_repeated_global_deduction_not_silently_subtracted_twice():
    r=extract_receipt_items(['ARTICULOS','PAN 2,00','TOTAL 2,00','SALDO DESCONTADO -0,10','SALDO DESCONTADO -0,10','TOTAL 1,90'],'1.90')
    assert r.financials['receipt_adjustments_total']==0
    assert not r.financials['net_reconciled']
    assert 'repeated_receipt_adjustment_unverified' in r.financials['reasons']


def test_unbound_weight_price_does_not_override_printed_net():
    r=extract_receipt_items(['ARTICULOS','POLLO 4,56','0,500 kg x 8,00 EUR/kg','TOTAL 4,56'],'4.56')
    assert r.items[0].amount==D('4.56') and r.items[0].net_amount==D('4.56')
    assert r.items[0].weighted_relationship is None
    assert 'line 2: weighted_relationship_unproven' in r.warnings
    assert not r.financials['net_reconciled']


def test_cash_and_change_not_promotions_in_loyalty_footer():
    r=extract_receipt_items(['ARTICULOS','PAN 9,31','TOTAL 9,31','Contado 10,31','Dinero de cambio -1,00','tarjeta club Alcampo','SALDO DESCONTADO -1,37'],'9.31')
    records=r.financials['records']
    assert [(x['kind'],x['amount']) for x in records]==[('payment',D('10.31')),('change',D('-1.00'))]
    assert r.financials['accounted_payable_total']==D('9.31')
