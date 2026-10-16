from decimal import Decimal as D
import pytest
from receipt_items import extract_receipt_items
from receipt_content_analysis import analyze_item_categories
from receipt_items_diagnose import diagnose


def analyze(stationery, food, unknown):
    lines = ['ARTICULOS', f'LAPIZ {D(stationery):.2f}', f'POLLO {D(food):.2f}']
    if D(unknown):
        lines.append(f'XYZ {D(unknown):.2f}')
    return analyze_item_categories(extract_receipt_items(lines + ['TOTAL 100.00'], D('100')))


def test_partial_context_has_no_selected_category():
    r = analyze('45', '15', '40')
    q = r.needs_context
    assert q.product_type == 'stationery' and q.provisional
    assert (q.type_total, q.recognized_type_total, q.unknown_type_total) == (45, 60, 40)
    assert q.options == ('school', 'work', 'home', 'other')
    assert q.question == 'Похоже, вы купили канцтовары.\nК какой категории отнести покупку?'
    assert r.proposal.category is None and r.category_totals == {'groceries': D('15')}
    assert r.unknown_total == 85  # Financial residual is NOT the type residual.


@pytest.mark.parametrize('s,f,u,ask', [
    ('40','10','50',False), ('48','32','20',False), ('40','20','40',False),
    ('40.01','19.99','40',True), ('60','40','0',False), ('60.01','39.99','0',True),
])
def test_strict_dominance_boundaries(s, f, u, ask):
    assert (analyze(s, f, u).needs_context is not None) == ask


def test_financial_category_takes_priority():
    r = analyze('20', '80', '0')
    assert r.proposal.category == 'groceries' and r.needs_context is None


def test_action_insufficient_amount():
    r = analyze_item_categories(extract_receipt_items(
        ['ARTICULOS', 'PAPEL IMPRESORA A4 3,49', 'XYZ 5,82', 'TOTAL 9,31'], D('9.31')))
    assert r.needs_context is None


def test_eci_cli_context_and_no_category_assignment():
    r = diagnose({'lines': ['Descripción Cantidad Importe', 'LAPIZ 1 C 28,70',
                            '1 C 12,55', 'TOTAL 41,25']})['content_analysis']
    assert r['needs_context']['type_total'] == D('28.70')
    assert r['needs_context']['unknown_type_total'] == D('12.55')
    assert r['proposal']['category'] is None and r['category_totals'] == {}


@pytest.mark.parametrize('lines', [
    ['ARTICULOS', 'LAPIZ 100,00', 'Desc. -10,00', 'TOTAL 90,00'],
    ['ARTICULOS', '1234567 LAPIZ', 'AZUL 100,00', 'TOTAL 100,00'],
    ['LAPIZ 100,00', 'TOTAL 100,00'],
])
def test_discounts_and_unreliable_amounts_never_prompt(lines):
    total = D('90') if 'Desc. -10,00' in lines else D('100')
    assert analyze_item_categories(extract_receipt_items(lines, total)).needs_context is None


def test_overlapping_sources_and_absent_total():
    e = extract_receipt_items(['ARTICULOS','LAPIZ 50,00','CUADERNO 50,00','TOTAL 100,00'], D('100'))
    e.items[1].source_lines = e.items[0].source_lines.copy()
    assert analyze_item_categories(e).needs_context is None
    assert analyze_item_categories(extract_receipt_items([], None)).needs_context is None
