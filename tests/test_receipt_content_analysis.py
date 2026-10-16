from dataclasses import asdict
from decimal import Decimal as D
import copy
import pytest

from categories import CANONICAL_CATEGORIES
from item_classifier import classify_item
from receipt_items import extract_receipt_items
from receipt_content_analysis import analyze_item_categories
from receipt_items_diagnose import diagnose


def analyze(lines, total):
    return analyze_item_categories(extract_receipt_items(lines, D(total)))


@pytest.mark.parametrize('name,category', [
    ('JAMÓN SERRANO', 'groceries'), ('STABILO POINT 88 NEG', None),
    ('CAMISETA', 'clothing'), ('CHAMPÚ', 'beauty'), ('DETERGENTE', 'home'),
    ('ARENA PARA GATOS', 'pets'), ('500hojas', None), (None, None),
    ('Mercadona', None), ('El Corte Inglés', None), ('ABCD', None),
    ('PAN CAMISETA', None), ('PANTALLA', None),
])
def test_classifier_uses_product_evidence_not_merchant(name, category):
    result = classify_item(name)
    assert result.category_id == category
    assert result.category_id is None or result.category_id in CANONICAL_CATEGORIES
    assert result.category_id != 'other'


def test_requested_partial_example_end_to_end():
    r = analyze(['ARTICULOS', 'PAN 45,00', 'CAMISETA 15,00', 'XYZ 40,00', 'TOTAL 100,00'], '100')
    assert r.category_totals == {'groceries': D('45'), 'clothing': D('15')}
    assert r.unknown_total == 40
    assert r.proposal.category == 'groceries' and r.proposal.provisional
    assert not r.all_items_reliable
    assert r.items[2].classification.category_id is None


@pytest.mark.parametrize('g,c,unknown,category', [
    ('40','10','50',None), ('48','32','20',None), ('40','20','40',None),
    ('40.01','19.99','40','groceries'),
])
def test_three_conditions_unchanged(g, c, unknown, category):
    # OCR money requires two decimal places; no floats enter the analysis.
    lines = ['ARTICULOS', f'PAN {D(g):.2f}', f'CAMISETA {D(c):.2f}', f'XYZ {D(unknown):.2f}', 'TOTAL 100.00']
    assert analyze(lines, '100').proposal.category == category


def test_full_recognition_is_strict_and_needs_extractor_reliability():
    r = analyze(['ARTICULOS', 'PAN 60,00', 'CAMISETA 40,00', 'TOTAL 100,00'], '100')
    assert r.all_items_reliable and r.proposal.category is None
    r = analyze(['ARTICULOS', 'PAN 60,01', 'CAMISETA 39,99', 'TOTAL 100,00'], '100')
    assert r.proposal.category == 'groceries' and not r.proposal.provisional
    r = analyze(['PAN 100,00', 'TOTAL 100,00'], '100')
    assert not r.all_items_reliable and r.proposal.category is None


def test_wrapped_name_can_have_hint_but_amount_not_counted():
    r = analyze(['ARTICULOS', '3210125 skittles darkside 324g', 'halloween 3,99', 'TOTAL 3,99'], '3.99')
    assert r.items[0].classification.category_id == 'groceries'
    assert not r.items[0].included and r.unknown_total == D('3.99')
    assert r.proposal.category is None


@pytest.mark.parametrize('discount', ['Desc. -5,00', 'Desc. 5,00'])
def test_unallocated_discount_blocks_instead_of_double_counting(discount):
    r = analyze(['ARTICULOS', 'PAN 65,00', 'CAMISETA 40,00', discount, 'TOTAL 100,00'], '100')
    assert r.category_totals == {} and r.unknown_total == 100
    assert r.proposal.category is None
    assert 'unresolved_discount_or_negative_allocation' in r.warnings
    assert r.items[-1].classification.category_id is None


def test_overlapping_sources_never_count_twice_and_input_unchanged():
    extraction = extract_receipt_items(['ARTICULOS', 'PAN 1,00', 'LECHE 1,00', 'TOTAL 2,00'], D('2'))
    extraction.items[1].source_lines = extraction.items[0].source_lines.copy()
    before = copy.deepcopy(asdict(extraction))
    r = analyze_item_categories(extraction)
    assert not r.category_totals and r.unknown_total == 2
    assert asdict(extraction) == before


def test_arithmetic_match_with_unknown_name_is_not_complete():
    r = analyze(['Descripción Cantidad Importe', 'PAN 1 C 70,00', '1 C 30,00', 'TOTAL 100,00'], '100')
    assert r.proposal.category == 'groceries' and r.proposal.provisional
    assert not r.all_items_reliable


def test_excessive_extracted_sum_does_not_allow_proposal():
    r = analyze(['ARTICULOS', 'PAN 100,00', 'XYZ 50,00', 'TOTAL 100,00'], '100')
    assert not r.category_totals and r.proposal.category is None


def test_cli_diagnostic_keeps_original_parser_category_and_exposes_details():
    r = diagnose({'lines': ['CHARTER', 'CANT ARTICULO', '1 NAPOLITANA CHOCO 0,95',
                            '1 V.TINTO EL COTO CZA 6,55', 'TOTAL 7,50']})
    assert r['receipt']['category'] == 'groceries'
    analysis = r['content_analysis']
    assert analysis['proposal']['category'] == 'groceries'
    assert analysis['category_totals'] == {'groceries': D('7.50')}
    assert analysis['items'][0]['item']['raw_text'] == '1 NAPOLITANA CHOCO 0,95'
    assert analysis['explanation']


def test_no_total_and_empty():
    r = analyze_item_categories(extract_receipt_items([], None))
    assert r.proposal is None and r.unknown_total is None and not r.all_items_reliable
    assert analyze([], '100').proposal.category is None
