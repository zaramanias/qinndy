import pytest
from receipt_parser import parse_receipt


@pytest.mark.parametrize('amount', ['29.75', '42,18', '123.45'])
def test_purchase_amount_label(amount):
    lines = ['SHOP', 'Item 9.00', 'SUBTOTAL 50.00',
             'Importe de compra: ' + amount, 'EFECTIVO 200.00',
             'Cambio: 76.55', 'IVA 21% 100.00 21.00 121.00']
    assert parse_receipt(lines).total == float(amount.replace(',', '.'))


@pytest.mark.parametrize('line', ['(C) IMP 21,00% Total',
    'TOTAL 21,00 %', 'TOTAL descuento 21,00%',
    'IVA INCLUIDO TOTAL 21,00%', 'TOTAL IVA 21,00% 139,09'])
def test_percentage_is_never_money(line):
    assert parse_receipt(['SHOP', line]).total == 0
    assert parse_receipt(['SHOP', line, 'TOTAL 42,18']).total == 42.18


def test_tax_table_detached_total_cannot_borrow_subtotal():
    lines = ['SHOP', 'SUBTOTAL', '168.30', 'IVA INCLUIDO',
             'Detalle desglose tipo impuesto:', 'Base Cuota',
             '(C) IMP 21,00% Total', '139,09 2921']
    assert parse_receipt(lines).total == 0


@pytest.mark.parametrize('label', ['SUBTOTAL', 'IVA', 'BASE', 'CUOTA',
    'TARJETA', 'EFECTIVO', 'CAMBIO', 'Item'])
def test_competing_amount_is_not_purchase_total(label):
    assert parse_receipt(['SHOP', label + ' 42.18']).total == 0
    assert parse_receipt(['SHOP', label + ' 99.00',
                          'Importe de compra: 42.18']).total == 42.18


@pytest.mark.parametrize('amount', ['45-16', '6б, 11', '12.345',
    '12.34.56', '1.2.34', 'abc12.34', '--12.34', '12.34%', '12, 34'])
def test_malformed_amount_is_rejected(amount):
    assert parse_receipt(['SHOP', 'Importe de compra: ' + amount]).total == 0
    assert parse_receipt(['SHOP', 'TOTAL € ' + amount]).total == 0


def test_damaged_total_does_not_use_payment_or_tax():
    assert parse_receipt(['SHOP', 'TOTAL EUR 6б, 11',
                          'METALICO 66,11 EUR', 'VUELTA 4 €',
                          'IVA 21% 54,64 11,47']).total == 0
    assert parse_receipt(['SHOP', 'SUBTOTAL 45.15', 'Base Cuota Total',
                          '(C) IMP 21,00% 37,31 7,84 45,15',
                          'TOTAL COMPRA € 45-16',
                          'MASTE CARGO EN CUENTA 45,15']).total == 0
