"""Exact output canonicalization and fail-closed owner/location evidence."""
from dataclasses import asdict
from unittest.mock import patch
import pytest
from merchant_parser import canonicalize_merchant, infer_merchant
from receipt_parser import parse_receipt


@pytest.mark.parametrize('name,header,expected', [
    ('C&A Modas SLU', [], 'C&A'),
    ('c&a modas S. L. U.', [], 'C&A'),
    ('C&A Modas S.A.', [], 'C&A'),
    ('GAME STORES IBERIA S.L.', [], 'GAME'),
    ('game stores iberia S L U', [], 'GAME'),
    ('GAME STORES IBERIA S.A.U.', [], 'GAME'),
    ('c&a', [], 'C&A'), ('game', [], 'GAME'), ('nike', [], 'NIKE'),
    ('Leroy Merlin', [], 'LEROY MERLIN'),
    ('Nike Unite Store Valencla', ['NIKE RETAIL SUCURSAL EN ESPAÑA'], 'NIKE'),
    ('Nike Unite Store Madrid', ['nike retail sucursal en espana'], 'NIKE'),
    ('Nike Unite Store Las Palmas', ['NIKE RETAIL SUCURSAL EN ESPAÑA'], 'NIKE'),
    ('LEROY MERLIN MASSANASSA', ['46470 Massanassa'], 'LEROY MERLIN'),
    ('Leroy Merlin Málaga', ['29001 MALAGA'], 'LEROY MERLIN'),
    ('Leroy Merlin Rivas-Vaciamadrid', ['28521 Rivas-Vaciamadrid'], 'LEROY MERLIN'),
])
def test_exact_owner_or_supported_branch(name, header, expected):
    assert canonicalize_merchant(name, header) == expected


@pytest.mark.parametrize('name,header', [
    ('C&A Modas', []), ('C&A Modas SLUM', []), ('C&A Modas SLU Outlet', []),
    ('CSA Modas SLU', []), ('C&Amazing Modas SLU', []), ('C&A Moda SLU', []),
    ('C&A Modas XSLU', []), ('OTHER C&A Modas SLU', []),
    ('GAME STORES IBERIAN S.L.', []), ('GAME STORES IBERIA S.L. Outlet', []),
    ('GAMER STORES IBERIA S.L.', []), ('GAME CAFE S.L.', []),
    ('GAME OF THRONES', []), ('C&A CAFÉ', []),
    ('Nike Unite Store Madrid', []),
    ('Nike Unite Store Madrid', ['NIKE RETAIL SUCURSAL EN ESPAÑA OUTLET']),
    ('Nike Unite Store Madrid', ['Factura NIKE RETAIL SUCURSAL EN ESPAÑA']),
    ('Nike Unite Store Madrid 7', ['NIKE RETAIL SUCURSAL EN ESPAÑA']),
    ('Nike Shoes Store Madrid', ['NIKE RETAIL SUCURSAL EN ESPAÑA']),
    ('Nike Unite Store Madrid', ['TOTAL 12,50', 'NIKE RETAIL SUCURSAL EN ESPAÑA']),
    ('Nike Unite Store Madrid', ['DESCRIPCION', 'NIKE RETAIL SUCURSAL EN ESPAÑA']),
    ('LEROY MERLIN MASSANASSA', []),
    ('LEROY MERLIN MASSANASSA', ['46470 Valencia']),
    ('LEROY MERLIN MASSANASSA', ['46470 Massanassa OUTLET']),
    ('LEROY MERLIN MASSANASSA', ['4647 Massanassa']),
    ('LEROY MERLIN MASSANASSA', ['TOTAL 12,50', '46470 Massanassa']),
    ('LEROY MERLIN MASSANASSA', ['DESCRIPCION', '46470 Massanassa']),
    ('LEROY MERLIN MASSANASSA 2', ['46470 Massanassa']),
    ('OTRA TIENDA', ['NIKE RETAIL SUCURSAL EN ESPAÑA', '46470 Massanassa']),
    ('LUNA AZUL SLU', []), ('RJYSK', []), ('EeCorlefngeés', []),
    ('Не найдено', []), ('PAND', ['PANDORA EL SALER']),
])
def test_no_false_substitution(name, header):
    assert canonicalize_merchant(name, header) == name


@pytest.mark.parametrize('header,expected', [
    (['CA', 'C&A Modas SLU'], 'C&A'),
    (['GAME STORES IBERIA S.L.', 'CIF:B81209751'], 'GAME'),
    (['Nike Unite Store Valencla', 'NIKE RETAIL SUCURSAL EN ESPAÑA'], 'NIKE'),
    (['LEROY MERLIN MASSANASSA', '46470 Massanassa', 'CIF:B84818442'], 'LEROY MERLIN'),
])
def test_only_output_merchant_changes(header, expected):
    lines = header + ['Calle Mayor 10', 'MODA Y COMPLEMENTOS', '24/ju1/25 18:58', 'Importe de compra: 29.75']
    with patch('receipt_parser.canonicalize_merchant', side_effect=lambda name, rows: name):
        before = asdict(parse_receipt(lines))
    after = asdict(parse_receipt(lines))
    assert after['merchant'] == expected
    assert after['merchant'] != before['merchant']
    assert {k:v for k,v in after.items() if k != 'merchant'} == {
        k:v for k,v in before.items() if k != 'merchant'}
    assert after['date'] == '2025-07-24'
    assert after['total'] == 29.75
    # Candidate inference stays literal, including when logo preprocessing uses it.
    assert infer_merchant(header)[0] == before['merchant']


@pytest.mark.parametrize('name', ['Mercadona', 'Charter', 'Lidl', 'Primor',
    'El Corte Inglés', 'Sephora', 'CAFÉ VALENCIA', 'LUNA AZUL'])
def test_existing_merchants_preserved(name):
    lines = [name, '24/ju1/25', 'TOTAL 12,50']
    with patch('receipt_parser.canonicalize_merchant', side_effect=lambda name, rows: name):
        before = asdict(parse_receipt(lines))
    assert asdict(parse_receipt(lines)) == before


def test_category_lookup_receives_original_selected_name():
    seen = []
    result = parse_receipt(['GAME STORES IBERIA S.L.', 'TOTAL 12,50'],
        merchant_lookup=lambda name: seen.append(name) or 'entertainment')
    assert seen == ['GAME STORES IBERIA S.L.']
    assert result.merchant == 'GAME'
    assert result.category == 'entertainment'
