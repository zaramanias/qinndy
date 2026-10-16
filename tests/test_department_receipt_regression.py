"""Sanitized reconstruction from reported receipt; no OCR-engine claim."""
from decimal import Decimal

import pytest

from receipt_items import extract_receipt_items
from receipt_parser import parse_receipt


def receipt(*totals):
    return ['El Corte Inglés', '01/oct/26', 'DESCRIPCION',
            'LIMPIADOR DE ALFOMBRA 2 x 10,99 21,98', *totals]


def test_reported_purchase_cash_change_and_category():
    lines = receipt('SUBTOTAL 21,98', 'TOTAL COMPRA € 21,98',
                    'EFECTIVO 51,98', 'CAMBIO 30,00')
    result = parse_receipt(lines)
    assert result.merchant == 'El Corte Inglés'
    assert result.date == '2026-10-01'
    # ReceiptResult is a legacy float DTO; no cross-application money refactor.
    assert Decimal(str(result.total)) == Decimal('21.98')
    assert result.total not in (51.98, 30.00)
    assert result.category == 'home'
    extracted = extract_receipt_items(lines, total=Decimal(str(result.total)))
    item, = extracted.items
    assert item.name == 'LIMPIADOR DE ALFOMBRA'
    assert item.quantity == Decimal('2')
    assert item.amount == Decimal('21.98')
    assert 'quantity_price_mismatch' not in item.ambiguities
    assert extracted.reconciled is True
    assert extracted.financials['net_reconciled'] is True
    # Explicit unit price is checked by the existing inline arithmetic parser;
    # ReceiptItem has no generic unit_price field, so do not manufacture one.


@pytest.mark.parametrize('payment', ['EFECTIVO', 'CASH', 'ENTREGADO',
                                   'IMPORTE ENTREGADO', 'CAMBIO', 'CHANGE', 'VISA', 'TARJETA'])
def test_payment_labels_excluded(payment):
    assert parse_receipt(receipt('TOTAL COMPRA 21,98', payment + ' 51,98')).total == 21.98


def test_purchase_anchor_beats_earlier_generic_total():
    assert parse_receipt(receipt('TOTAL 51,98', 'TOTAL COMPRA 21,98', 'CAMBIO 30,00')).total == 21.98


def test_detached_purchase_anchor_preserves_strength():
    assert parse_receipt(receipt('TOTAL 51,98', 'TOTAL COMPRA', '€', '21,98',
                                 'EFECTIVO', '51,98', 'CAMBIO', '30,00')).total == 21.98


@pytest.mark.parametrize('payment', ['EFECTIVO', 'CASH', 'IMPORTE ENTREGADO', 'CHANGE'])
def test_ocr_coalesced_purchase_payment_row(payment):
    assert parse_receipt(receipt('TOTAL COMPRA € 21,98 ' + payment + ' 51,98',
                                 'CAMBIO 30,00')).total == 21.98


def test_duplicate_purchase_totals_card_payment():
    assert parse_receipt(receipt('SUBTOTAL 21,98', 'TOTAL COMPRA 21,98',
                                 'TOTAL COMPRA 21,98', 'TARJETA 21,98')).total == 21.98


@pytest.mark.parametrize('merchant,fallback', [('El Corte Inglés', 'clothing'), ('Carrefour', 'groceries')])
def test_multicategory_evidence_overrides_fallback(merchant, fallback):
    assert parse_receipt([merchant, 'TOTAL 21,98']).category == fallback
    assert parse_receipt([merchant, 'DESCRIPCION', 'LIMPIADOR DE ALFOMBRA 21,98',
                          'TOTAL 21,98']).category == 'home'


def test_ambiguous_mixed_items_keep_merchant_fallback():
    assert parse_receipt(['El Corte Inglés', 'DESCRIPCION', 'CAMISETA 10,00',
                          'PANTALON 10,00', 'LIMPIADOR DE ALFOMBRA 21,98',
                          'TOTAL 41,98']).category == 'clothing'


def test_generic_or_cosmetic_cleaner_not_household_evidence():
    assert parse_receipt(['El Corte Inglés', 'DESCRIPCION', 'LIMPIADOR FACIAL 10,00',
                          'TOTAL 10,00']).category == 'clothing'
