from decimal import Decimal
from pathlib import Path
import json
import pytest
from ocr_layout import ReceiptLines
from receipt_items import extract_receipt_items
from receipt_items_diagnose import diagnose


def test_products_metadata_and_decimal_reconciliation():
    lines = ReceiptLines(['SHOP', 'C/ Calle 10', 'CIF B123', 'ARTICULOS',
                          'PAN 1,20', 'LECHE 2,30', 'TOTAL 3,50', 'IVA 0,50',
                          'TARJETA 3,50', 'GRACIAS 99,00'])
    before = list(lines)
    result = extract_receipt_items(lines, '3.50')
    assert [x.name for x in result.items] == ['PAN', 'LECHE']
    assert result.items[0].source_lines == [4]
    assert result.items[0].raw_text == lines[4]
    assert result.items[0].quantity is None
    assert result.known_sum == Decimal('3.50') and result.reconciled
    assert list(lines) == before


def test_discount_and_weight_are_not_invented():
    result = extract_receipt_items(['ARTICULOS', 'POLLO 4,56 B', '0,557 kg x 8,19 EUR/kg',
                                    'Desc. -0,56', 'TOTAL 4,00'], '4.00')
    item, discount = result.items
    assert item.quantity is None and item.quantity_unit is None
    assert item.weighted_relationship is None  # legacy source has no measured layout
    assert item.amount == Decimal('4.56') and item.source_lines == [1]
    assert discount.kind == 'discount' and discount.amount == Decimal('-.56')
    assert not result.reconciled  # unresolved relationship remains diagnostic uncertainty


def test_ambiguous_discount_does_not_assume_sign():
    result = extract_receipt_items(['ARTICULOS', 'PAN 2,00', 'Desc. 0,50', 'TOTAL 1,50'], '1.50')
    assert result.items[1].amount is None
    assert 'discount_sign_unclear' in result.items[1].ambiguities
    assert 'item_sum_mismatch' in result.warnings


def test_inline_quantity_and_department_store_format():
    result = extract_receipt_items(['Descripción Cantidad Importe', 'PAN 2 x 1,50 3,00',
                                    '2 GOMAS BORRAR 1 C 1,95', 'Dpto:0066 Código: 123',
                                    'SUBTOTAL 4,95'], '4.95')
    assert [x.quantity for x in result.items] == [Decimal(2), Decimal(1)]
    assert result.items[1].name == '2 GOMAS BORRAR'
    assert result.reconciled


def test_quantity_first_requires_header():
    r = extract_receipt_items(['CANT ARTICULO', '2 PAN 3,00', 'TOTAL 3,00'], 3)
    assert r.items[0].quantity == 2 and r.items[0].name == 'PAN'


def test_wrapped_description_is_explicitly_ambiguous():
    r = extract_receipt_items(['ARTICULOS', '3210125 skittles darkside 324g', 'halloween 3,99', 'TOTAL 3,99'], '3.99')
    assert len(r.items) == 1
    assert r.items[0].source_lines == [1, 2]
    assert r.items[0].name == 'skittles darkside 324g halloween'
    assert r.items[0].amount == Decimal('3.99')
    assert r.difference == 0 and not r.reconciled


def test_missing_names_prices_and_multiple_amounts():
    r = extract_receipt_items(['ARTICULOS', 'MISSING PRICE', '1 C 7,95',
                               'UNKNOWN 1,00 2,00', 'TOTAL 9,95'], '9.95')
    assert r.items[0].amount is None
    assert r.items[1].name is None and r.items[1].amount == Decimal('7.95')
    assert r.items[2].amount is None
    assert not r.reconciled and 'item_sum_mismatch' in r.warnings


def test_money_thousands_and_negative_totals():
    r = extract_receipt_items(['ARTICULOS', 'RETURN -1.234,56', 'TOTAL -1.234,56'], '-1234.56')
    assert r.items[0].amount == Decimal('-1234.56') and r.reconciled


def test_no_header_marks_inference_and_does_not_claim_complete():
    r = extract_receipt_items(['SHOP', 'PAN 1,00', 'TOTAL 1,00'], 1)
    assert r.items[0].ambiguities == ['inferred_item_section']
    assert not r.reconciled


def test_total_mismatch_is_not_corrected():
    r = extract_receipt_items(['ARTICULOS', 'PAN 1,00', 'TOTAL 2,00'], 2)
    assert r.known_sum == 1 and r.difference == -1
    assert r.items[0].amount == 1 and 'item_sum_mismatch' in r.warnings


def test_no_total_and_empty():
    assert extract_receipt_items([], None).reconciled is None
    r = extract_receipt_items([], 0)
    assert not r.reconciled and 'no_reliable_item_rows' in r.warnings


@pytest.mark.parametrize('total', ['NaN', 'Infinity', '-Infinity'])
def test_nonfinite_total_rejected(total):
    with pytest.raises(ValueError):
        extract_receipt_items([], total)




def test_detached_total_and_customer_number_not_counted_as_product():
    r = extract_receipt_items(['CANT ARTICULO', '1 PAN 7,50',
                               'Soc1o-C11ente 2903500672013', '7,50', 'TOTAL 7,50'], '7.50')
    assert len(r.items) == 1 and r.known_sum == Decimal('7.50')
    assert 'line 3: unassigned_amount' in r.warnings


def test_barcode_with_x_is_not_quantity():
    r = extract_receipt_items(['189K9AYX8', 'ARTICULOS', 'PAN 1,00', 'TOTAL 1,00'], 1)
    assert r.reconciled


@pytest.mark.parametrize('footer', ['VISA 3,00', 'MASTERCARD 3,00', 'TPV 3,00', 'BASE IMPONIBLE 3,00'])
def test_payment_and_tax_footer_terminates_items(footer):
    r = extract_receipt_items(['ARTICULOS', 'PAN 3,00', footer, 'PROMO 1,00'], 3)
    assert len(r.items) == 1 and r.known_sum == 3
