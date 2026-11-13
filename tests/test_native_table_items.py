"""Invented unit-table observations; no private OCR/images or live services."""
import copy
import json
import re
import sqlite3
from decimal import Decimal

import pytest

from assistant_foundation import writer
from assistant_foundation.geometry_columns import native_unit_columns, unit_table_header
from assistant_foundation.verification import verify
from mobile_ocr import MobileOCR
from ocr_layout import ReceiptLines
from receipt_items import extract_receipt_items
from tests.test_stage10_1_evidence import evidence_db, reader


def table(rows=None, quantity_label='UNID', description_label='DESCRIPCION', gross_label='IMPORTE', prefix=()):
    rows = rows or [('2', 'PAPEL AZUL', '1,35', '2,70')]
    obs = []

    def observation(text, positions, y):
        i = len(obs)
        words = list(re.finditer(r'\S+', text))
        assert len(words) == len(positions)
        ts = [dict(text=m[0], span=list(m.span()), x=x, y=y, width=w, height=.02)
              for m, (x, w) in zip(words, positions)]
        left = min(t['x'] for t in ts)
        right = max(t['x'] + t['width'] for t in ts)
        obs.append(dict(source_index=i, text=text, raw_text=text, x=left, y=y,
                        width=right-left, height=.02, tokens=ts))
        return i

    headers = [observation(quantity_label, [(.1, .06)], .85),
               observation(description_label, [(.25, .17)], .85),
               observation('PRECIO', [(.6, .08)], .85),
               observation(gross_label, [(.8, .09)] if gross_label != 'TOTAL €' else [(.8, .06), (.87, .02)], .85)]
    sources = [[] for _ in prefix] + [headers]
    lines = list(prefix) + [' '.join(obs[i]['raw_text'] for i in headers)]
    for n, (q, name, price, gross) in enumerate(rows):
        words = name.split()
        label = (q + ' ' if q is not None else '') + name
        positions = ([ (.12, .025) ] if q is not None else []) + [(.26+i*.055, .05) for i in range(len(words))]
        y = .7 - n * .05
        row = [observation(label, positions, y)]
        if price is not None:
            row.append(observation(price, [(.61, .06)], y))
        if gross is not None:
            row.append(observation(gross, [(.82, .06)], y))
        lines.append(' '.join(obs[i]['raw_text'] for i in row))
        sources.append(row)
    return ReceiptLines(lines, geometry=dict(coordinates='normalized-bottom-left', warnings=[],
                                            observations=obs, line_sources=sources))


def process(lines):
    ex = extract_receipt_items(lines, '999.99')
    return ex, [verify(i, ex, lines) for i in ex.items]


def mobile(lines):
    records = [dict(order=i, text=o['raw_text'],
                    bounding_box={k:o[k] for k in ('x', 'y', 'width', 'height')},
                    tokens=[dict(text=t['text'], span=t['span'],
                                 bounding_box={k:t[k] for k in ('x', 'y', 'width', 'height')})
                            for t in o['tokens']]) for i, o in enumerate(lines.geometry['observations'])]
    return MobileOCR.model_validate(dict(engine='ml-kit', platform='android',
        raw_text='\n'.join(r['text'] for r in records), lines=records)).receipt_lines()


@pytest.mark.parametrize('q_label,desc,gross', [('UNID','DESCRIPCION','IMPORTE'),
    ('UNID.','DESCRIPCIÓN','IMPORTE'), ('CANT.','Descripcion','TOTAL €'), ('UNID','UNRECOGNIZED','IMPORTE')])
def test_independent_unit_table_fields(q_label, desc, gross):
    lines = table(quantity_label=q_label, description_label=desc, gross_label=gross)
    original = copy.deepcopy(lines)
    _, (p,) = process(lines)
    for key, value in [('purchase_quantity','2'), ('unit_price','1.35'), ('printed_line_total','2.70')]:
        assert p['verification'][key]['status'] == 'verified'
        assert p['verification'][key]['value'] == Decimal(value)
        assert p['verification'][key]['provenance']['source_lines'] == [0,1]
    assert p['purchase_unit'] == 'pcs' and p['total_quantity'] == 2
    assert p['total_volume'] is None
    assert p['verification']['line_total']['status'] == 'unknown' and not p['eligibility']['spend']
    assert lines == original and lines.geometry == original.geometry
    if desc == 'UNRECOGNIZED':
        assert not p['signals']['native_unit_columns']['description_header_known']
        assert p['verification']['name']['status'] != 'verified'


def test_pre_table_cashier_is_skipped_only_before_explicit_header():
    ex, (p,) = process(table(prefix=['Le Atendió: OPERATOR']))
    assert len(ex.items) == 1 and p['verification']['purchase_quantity']['status'] == 'verified'
    assert p['signals']['native_unit_columns']['source_lines'] == [1,2]
    ex = extract_receipt_items(['Le Atendio: OPERATOR', 'FAKE 1,00'])
    assert ex.items == []


@pytest.mark.parametrize('terminal', ['Le Atendio: OPERATOR', 'TOTAL 2,70', 'IVA 0,20',
    'BASE 2,00 IVA 21.00 % 0,42', 'Importe pagado 2,70', 'Efectivo 2,70', 'Tarjeta 2,70', 'Cambio 0,30'])
def test_terminal_sections_do_not_become_items(terminal):
    lines = table()
    lines.extend([terminal, 'FAKE 9,00'])
    lines.geometry['line_sources'].extend([[],[]])
    ex, parsed = process(lines)
    assert len(ex.items) == len(parsed) == 1


@pytest.mark.parametrize('quantity', [None, '1.', '12345678', 'A', 'REF12'])
def test_missing_damaged_or_article_number_is_not_quantity(quantity):
    _, (p,) = process(table(rows=[(quantity, 'PAPEL AZUL', '1,35', '2,70')]))
    assert p['verification']['purchase_quantity']['status'] == 'unknown'
    assert p['purchase_quantity'] is None
    assert p['verification']['unit_price']['value'] == Decimal('1.35')
    assert p['verification']['printed_line_total']['value'] == Decimal('2.70')


@pytest.mark.parametrize('missing', ['price','gross'])
def test_missing_money_not_reconstructed(missing):
    row = ('2', 'PAPEL AZUL', None if missing=='price' else '1,35', None if missing=='gross' else '2,70')
    _, (p,) = process(table(rows=[row]))
    key = 'unit_price' if missing=='price' else 'printed_line_total'
    assert p['verification'][key]['status'] == 'unknown'
    assert p['verification'][key]['value'] is None
    assert not p['eligibility']['spend']
    if missing == 'price':
        assert p['unit_price'] is None  # No generic derived gross/q fallback.


def test_arithmetic_conflict_preserves_only_independent_quantity_and_gross():
    _, (p,) = process(table(rows=[('3','PAPEL AZUL','1,35','4,10')]))
    assert p['verification']['purchase_quantity']['value'] == 3
    assert p['verification']['printed_line_total']['value'] == Decimal('4.10')
    assert p['verification']['unit_price']['status'] == 'unknown'
    assert not p['eligibility']['spend']


@pytest.mark.parametrize('name', ['PRODUCTO 150 GR', 'PRODUCTO 0,25 L', '300 G PRODUCTO', '0 25 L PRODUCTO'])
def test_package_description_does_not_supply_quantity(name):
    _, (p,) = process(table(rows=[(None, name, '1,35','2,70')]))
    assert p['verification']['purchase_quantity']['status'] == 'unknown'
    assert p['purchase_quantity'] is None and p['total_volume'] is None


def test_unit_suffixed_description_number_is_not_purchase_count():
    _, (p,) = process(table(rows=[('300','G PRODUCTO','1,35','2,70')]))
    assert p['purchase_quantity'] is None
    assert p['verification']['purchase_quantity']['status'] == 'unknown'


def test_source_bound_competing_price_tokens_abstain():
    lines = table()
    g = lines.geometry
    extra = copy.deepcopy(g['observations'][5])
    extra.update(source_index=100,x=.69,width=.02)
    extra['tokens'][0].update(x=.69,width=.02)
    g['observations'].append(extra)
    g['line_sources'][1].append(100)
    by_id = {o['source_index']:o for o in g['observations']}
    g['line_sources'][1].sort(key=lambda i:by_id[i]['x'])
    lines[1] = ' '.join(by_id[i]['raw_text'] for i in g['line_sources'][1])
    _, (p,) = process(lines)
    assert p['verification']['purchase_quantity']['status'] == 'unknown'
    assert p['verification']['unit_price']['status'] == 'unknown'
    assert 'native_unit_columns' not in p['signals']


@pytest.mark.parametrize('defect', ['no_geometry','warnings','span','reused','straddle','competing','header_competing','new_header'])
def test_native_proof_abstains_on_ambiguous_ownership(defect):
    lines = table()
    g = lines.geometry
    if defect == 'no_geometry':
        lines.geometry = None
    elif defect == 'warnings':
        g['warnings'] = ['incomplete']
    elif defect == 'span':
        g['observations'][5]['tokens'][0]['span'] = [1,4]
    elif defect == 'reused':
        lines.append(lines[1]);g['line_sources'].append(list(g['line_sources'][1]))
    elif defect == 'straddle':
        o = g['observations'][5]
        o.update(x=.72, width=.06);o['tokens'][0].update(x=.72,width=.06)
    elif defect in ('competing','header_competing'):
        o = copy.deepcopy(g['observations'][5 if defect=='competing' else 1]);o['source_index']=100
        g['observations'].append(o)  # Unowned competing native block on the same row.
    else:
        lines.insert(1,'ARTICULOS');g['line_sources'].insert(1,[])
    ex, parsed = process(lines)
    for i, p in zip(ex.items, parsed):
        header = unit_table_header(lines, i.source_lines[0])
        if header is not None:
            assert native_unit_columns(i,lines,header) is None
        assert 'native_unit_columns' not in p['signals']
        assert p['verification']['purchase_quantity']['status'] != 'verified'



def row_token(lines, text, x, width, *, in_description=False):
    """Add a source-bound native token without inventing its OCR coordinates."""
    g = lines.geometry
    if in_description:
        o = g['observations'][4]
        start = len(o['raw_text']) + 1
        o['raw_text'] += ' ' + text
        o['text'] = o['raw_text']
        o['tokens'].append(dict(text=text, span=[start, start+len(text)],
                                x=x, y=o['y'], width=width, height=o['height']))
        right = max(o['x']+o['width'], x+width)
        o['x'] = min(o['x'], x)
        o['width'] = right-o['x']
    else:
        i = max(o['source_index'] for o in g['observations']) + 1
        g['observations'].append(dict(source_index=i, text=text, raw_text=text,
            x=x, y=.7, width=width, height=.02,
            tokens=[dict(text=text, span=[0,len(text)], x=x, y=.7, width=width, height=.02)]))
        g['line_sources'][1].append(i)
    by_id = {o['source_index']:o for o in g['observations']}
    g['line_sources'][1].sort(key=lambda i:by_id[i]['x'])
    lines[1] = ' '.join(by_id[i]['raw_text'] for i in g['line_sources'][1])
    return lines


@pytest.mark.parametrize('description_label', ['DESCRIPCION','UNRECOGNIZED'])
@pytest.mark.parametrize('in_description', [False,True])
@pytest.mark.parametrize('text,x,width', [
    ('3', .22, .04),      # quantity/description = .2325
    ('1,35', .46, .06),   # description/price = .4875
    ('1,35', .72, .06),   # price/gross = .7425
])
def test_mobile_numeric_straddling_any_semantic_boundary_abstains(
        description_label, in_description, text, x, width):
    lines = mobile(row_token(table(description_label=description_label), text, x, width,
                             in_description=in_description))
    ex, (p,) = process(lines)
    item, = ex.items
    assert native_unit_columns(item, lines, unit_table_header(lines, item.source_lines[0])) is None
    for field in ('purchase_quantity','unit_price','printed_line_total'):
        assert p['verification'][field]['status'] == 'unknown'
    assert 'native_unit_columns' not in p['signals']
    assert not p['eligibility']['spend']


@pytest.mark.parametrize('text,x,width,in_description', [
    ('7', .40, .03, False),  # Isolated AUX numeric token inside the intervening region.
    ('3', .2325, .02, False),  # Exact quantity/description edge contact.
    ('1,35', .4475, .04, False),  # Exact description/price edge contact.
    ('AZUL', .46, .06, True),  # Text crossing description/price is not numeric ambiguity.
])
def test_mobile_non_straddling_aux_or_description_text_preserves_proof(text,x,width,in_description):
    lines = mobile(row_token(table(),text,x,width,in_description=in_description))
    _, (p,) = process(lines)
    for field,value in [('purchase_quantity','2'),('unit_price','1.35'),('printed_line_total','2.70')]:
        assert p['verification'][field]['status'] == 'verified'
        assert p['verification'][field]['value'] == Decimal(value)
    assert 'native_unit_columns' in p['signals']



@pytest.mark.parametrize('field,edge', [('quantity','right'),('price','left'),('price','right'),('gross','left')])
def test_mobile_assigned_numeric_edge_contact_is_not_straddling(field,edge):
    lines = table()
    g = lines.geometry
    # These are the existing header-derived boundaries, not new tolerance values.
    centers = [o['tokens'][0]['x']+o['tokens'][0]['width']/2 for o in g['observations'][:4]]
    qright,left,split = [(a+b)/2 for a,b in zip(centers,centers[1:])]
    i = {'quantity':4,'price':5,'gross':6}[field]
    o = g['observations'][i]
    t = o['tokens'][0]
    boundary = qright if field=='quantity' else left if field=='price' and edge=='left' else split
    if edge=='right':
        t['width'] = boundary-t['x']
    else:
        t['x'] = boundary
    o['x'] = min(t['x'] for t in o['tokens'])
    o['width'] = max(t['x']+t['width'] for t in o['tokens'])-o['x']
    _, (p,) = process(mobile(lines))
    assert all(p['verification'][k]['status']=='verified'
               for k in ('purchase_quantity','unit_price','printed_line_total'))



@pytest.mark.parametrize('fragments', [
    [('150', .26, .04), ('GR', .32, .03)],
    [('0', .26, .02), ('25', .29, .02), ('L', .33, .02)],
    [('150', .2325, .04), ('GR', .29, .03)],  # Description-side edge contact.
])
def test_mobile_contained_description_fragment_preserves_row_without_quantity_authority(fragments):
    lines = table()
    for text,x,width in fragments:
        row_token(lines,text,x,width,in_description=True)
    original = copy.deepcopy(lines)
    validated = mobile(lines)
    _, (p,) = process(validated)
    assert ' '.join(text for text,_,_ in fragments) in validated[1]
    assert lines == original and lines.geometry == original.geometry
    assert p['verification']['purchase_quantity']['value'] == Decimal('2')
    assert p['purchase_unit'] == 'pcs'
    assert p['total_weight'] is None and p['total_volume'] is None
    assert all(p['verification'][k]['status']=='verified'
               for k in ('purchase_quantity','unit_price','printed_line_total'))
    assert p['signals']['native_unit_columns']['quantity']['text'] == '2'


@pytest.mark.parametrize('x,width', [(.18,.06),(.22,.04),(.2325-.02,.04)])
def test_mobile_straddling_package_numeric_never_excepted_by_unit(x,width):
    lines = row_token(table(),'150',x,width,in_description=True)
    row_token(lines,'GR',.29,.03,in_description=True)
    ex, (p,) = process(mobile(lines))
    assert len(ex.items)==1
    for field in ('purchase_quantity','unit_price','printed_line_total'):
        assert p['verification'][field]['status']=='unknown'
    assert 'native_unit_columns' not in p['signals']
    assert not p['eligibility']['spend']


def test_mobile_quantity_owned_numeric_remains_competing_despite_description_unit():
    lines = row_token(table(),'150',.18,.03,in_description=True)
    row_token(lines,'GR',.29,.03,in_description=True)
    validated = mobile(lines)
    ex, (p,) = process(validated)
    item, = ex.items
    assert native_unit_columns(item,validated,0) is None
    assert p['verification']['purchase_quantity']['status']=='unknown'
    assert 'native_unit_columns' not in p['signals']


@pytest.mark.parametrize('text', ['150','123456'])
def test_mobile_contained_description_number_without_unit_has_no_package_authority(text):
    lines = row_token(table(),text,.40,.03,in_description=True)
    _, (p,) = process(mobile(lines))
    assert p['verification']['purchase_quantity']['value']==Decimal('2')
    assert p['total_weight'] is None and p['total_volume'] is None
    assert p['signals']['native_unit_columns']['quantity']['text']=='2'


@pytest.mark.parametrize('unit,unit_x,missing_unit_span', [
    ('SKU', .29, False), ('G/', .29, False), ('G', .50, False), ('G', .29, True),
])
def test_mobile_straddling_numeric_not_rescued_by_unit_text_or_missing_span(unit,unit_x,missing_unit_span):
    lines = row_token(table(),'150',.22,.04,in_description=True)
    row_token(lines,unit,unit_x,.03,in_description=True)
    if missing_unit_span:
        lines.geometry['observations'][4]['tokens'].pop()
    _, (p,) = process(mobile(lines))
    assert p['verification']['purchase_quantity']['status']=='unknown'
    assert 'native_unit_columns' not in p['signals']



def test_reversed_price_gross_headers_remain_unsupported():
    lines = table()
    g = lines.geometry
    for i,text in [(2,'IMPORTE'),(3,'PRECIO')]:
        o = g['observations'][i]
        o.update(text=text,raw_text=text)
        o['tokens'][0].update(text=text,span=[0,len(text)])
    lines[0] = ' '.join(o['raw_text'] for o in g['observations'][:4])
    ex, (p,) = process(mobile(lines))
    assert 'native_unit_columns' not in p['signals']
    assert p['verification']['purchase_quantity']['status'] != 'verified'


def mobile_numeric(raw, spans):
    lines = table()
    g = lines.geometry
    anchor = g['observations'][4]
    anchor.update(raw_text='PAPEL', text='PAPEL', x=.26, width=.1,
                  tokens=[dict(text='PAPEL',span=[0,5],x=.26,y=.7,width=.1,height=.02)])
    g['observations'] = g['observations'][:5]
    g['observations'].append(dict(source_index=5,raw_text=raw,text=raw,x=.12,y=.7,width=.76,height=.02,
        tokens=[dict(text=raw[a:b],span=[a,b],x=x,y=.7,width=.025 if n==0 else .06,height=.02)
                for n,(x,(a,b)) in enumerate(zip((.12,.61,.82),spans))]))
    return mobile(lines)


@pytest.mark.parametrize('raw,spans', [
    ('1 1,00', [(0,1),(2,6),(2,6)]),  # duplicate printed price/gross
    ('11,00 11,00', [(0,2),(0,5),(6,11)]),  # quantity substring of price
    ('11 11,00', [(0,2),(4,8),(3,8)]),  # price substring of gross
])
def test_mobile_model_overlapping_independent_fields_abstain(raw, spans):
    ex, (p,) = process(mobile_numeric(raw, spans))
    assert p['verification']['purchase_quantity']['status'] == 'unknown'
    assert p['verification']['unit_price']['status'] == 'unknown'
    assert p['verification']['printed_line_total']['status'] == 'unknown'
    assert 'native_unit_columns' not in p['signals']


def test_mobile_model_disjoint_spans_in_one_observation_are_valid():
    _, (p,) = process(mobile_numeric('2 1,35 2,70', [(0,1),(2,6),(7,11)]))
    assert p['verification']['purchase_quantity']['status'] == 'verified'
    assert p['verification']['unit_price']['status'] == 'verified'
    assert p['verification']['printed_line_total']['status'] == 'verified'


def test_missing_currency_never_becomes_eligible_spend(evidence_db, reader):
    path,_ = evidence_db
    lines = table(description_label='UNRECOGNIZED')
    source = dict(source='receipt-ocr-v1',lines=list(lines),geometry=lines.geometry,raw_ocr='\n'.join(lines))
    with sqlite3.connect(path) as c:
        c.execute("INSERT INTO expenses VALUES(6,10,'2026-10-05','Invented','other',2.7,'x.jpg')")
        writer.save(c,10,6,source,'2.70')
        parsed = json.loads(c.execute('SELECT parsed_json FROM assistant_item_quantities q JOIN assistant_receipt_items i ON i.id=q.item_id WHERE i.expense_id=6').fetchone()[0])
        assert parsed['verification']['printed_line_total']['status'] == 'verified'
    item, = reader.list_items(6).rows
    assert item.provenance.integrity == 'BOUND'
    assert item.purchase_quantity.status == 'VERIFIED' and item.purchase_quantity.unit == 'pcs'
    assert item.monetary.unit_price.status == 'VERIFIED'
    assert item.monetary.currency.status == 'UNKNOWN'
    assert not item.monetary.spend_eligible and item.monetary.line_total.status == 'UNKNOWN'


def test_close_format_keeps_quantity_net_but_not_missing_printed_price():
    lines = table(rows=[('1','PAPEL AZUL',None,'2,70'),('1','PAPEL ROJO',None,'3,80')],
                  quantity_label='Cant.',gross_label='TOTAL €')
    _, parsed = process(lines)
    assert len(parsed) == 2
    for p in parsed:
        assert p['verification']['purchase_quantity']['status'] == 'verified'
        assert p['verification']['line_total']['status'] == 'verified'
        assert p['eligibility']['spend']
        assert p['verification']['unit_price']['status'] == 'unknown' and p['unit_price'] is None


def shared_financial_row(*, price=True, gross=True, amount='2,70'):
    lines = table(rows=[('2','PAPEL AZUL','1,35',amount)], quantity_label='CANT',
                  description_label='ARTICULO', gross_label='TOTAL €')
    g = lines.geometry
    selected = [4] + ([5] if price else []) + ([6] if gross else [])
    raw, tokens = '', []
    for i in selected:
        o = g['observations'][i]
        start = len(raw) + bool(raw)
        raw += (' ' if raw else '') + o['raw_text']
        for t in o['tokens']:
            t = copy.deepcopy(t)
            t['span'] = [v+start for v in t['span']]
            tokens.append(t)
    left = min(t['x'] for t in tokens)
    anchor = dict(source_index=4, raw_text=raw, text=raw, x=left, y=.7,
                  width=max(t['x']+t['width'] for t in tokens)-left, height=.02, tokens=tokens)
    g['observations'] = g['observations'][:4] + [anchor] + [
        g['observations'][i] for i in (5,6) if i not in selected]
    return mobile(lines)


@pytest.mark.parametrize('price,gross', [(True,True),(True,False),(False,True)])
def test_shared_observation_composes_only_matching_legacy_fields(price,gross):
    lines = shared_financial_row(price=price,gross=gross)
    ex, (p,) = process(lines)
    item, = ex.items
    proof = native_unit_columns(item,lines,0)
    assert proof is not None and proof['quantity']==2
    assert (proof['unit_price'] is None) is price
    assert (proof['gross'] is None) is gross
    if price and gross:
        assert lines[1]=='2 PAPEL AZUL 1,35 2,70'
        assert len(lines.geometry['line_sources'][1])==1
        assert [t['span'] for t in lines.geometry['observations'][4]['tokens']] == [
            [0,1],[2,7],[8,12],[13,17],[18,22]]
    for field,value in [('purchase_quantity','2'),('unit_price','1.35'),
                        ('printed_line_total','2.70'),('line_total','2.70')]:
        assert p['verification'][field]['status']=='verified'
        assert p['verification'][field]['value']==Decimal(value)
        assert p['verification'][field]['provenance']
    assert p['verification']['purchase_quantity']['reason']=='native_unit_table'
    assert p['verification']['unit_price']['reason']==('vision_geometry_columns' if price else 'native_unit_table')
    assert p['verification']['printed_line_total']['reason']==('legacy_native_printed_gross' if gross else 'native_unit_table')
    assert p['verification']['line_total']['reason']=='vision_geometry_columns'
    assert p['verification']['currency']['status']=='verified' and p['currency']=='EUR'
    assert p['eligibility']['spend'] and p['unit_price']==Decimal('1.35')
    assert p['signals']['financial_columns']['evidence']['unit_price']
    assert (p['signals']['native_unit_columns']['unit_price'] is None) is price
    for field, shared_key, reference in [('unit_price','unit_price','unit_price'),
                                         ('printed_line_total','gross','total')]:
        if shared_key in proof['shared_financial_fields']:
            canonical = proof['shared_financial_fields'][shared_key]['evidence']
            published = p['verification'][field]['provenance'][reference]
            assert published['bbox']=={k:canonical[k] for k in ('x','y','width','height')}
            assert published['source_index']==canonical['source_index']
            assert published['span']==canonical['span']
    canonical_gross = proof['shared_financial_fields'].get('gross',{}).get('evidence',proof['provenance']['total'])
    assert p['verification']['line_total']['provenance']['total']['bbox']=={
        k:canonical_gross[k] for k in ('x','y','width','height')}


@pytest.mark.parametrize('where', ['before','after'])
@pytest.mark.parametrize('span', [
    [0,1], [13,17], [13,15], [15,17], [11,15], [15,19],
    [12,18], [0,7], [18,22], [17,22],
])
def test_selected_span_conflicts_with_any_other_native_record(span,where,monkeypatch):
    from unittest.mock import Mock
    lines = shared_financial_row()
    o = lines.geometry['observations'][4]
    extra = dict(text=o['raw_text'][span[0]:span[1]],span=span,
                 x=.40,y=.7,width=.03,height=.02)
    o['tokens'].insert(0 if where=='before' else len(o['tokens']),extra)
    lines = mobile(lines)  # These records are accepted by the actual DTO.
    ex = extract_receipt_items(lines,'999.99')
    assert native_unit_columns(ex.items[0],lines,0) is None
    legacy = Mock(side_effect=AssertionError('ambiguous native record reached legacy'))
    monkeypatch.setattr('assistant_foundation.geometry_columns.evidence',legacy)
    _, (p,) = process(lines)
    legacy.assert_not_called()
    assert all(p['verification'][k]['status']=='unknown'
               for k in ('purchase_quantity','unit_price','printed_line_total','line_total'))
    assert 'native_unit_columns' not in p['signals'] and not p['eligibility']['spend']


def test_selected_substring_reverse_containment_is_unsafe():
    lines = shared_financial_row()
    o = lines.geometry['observations'][4]
    o['tokens'][0].update(x=.38)
    o['tokens'][-2].update(x=.40)  # The original [13,17) token is description-owned.
    o['tokens'].append(dict(text='35',span=[15,17],x=.12,y=.7,width=.025,height=.02))
    lines = mobile(lines)
    ex, (p,) = process(lines)
    assert native_unit_columns(ex.items[0],lines,0) is None
    assert p['verification']['purchase_quantity']['status']=='unknown'
    assert not p['eligibility']['spend']


@pytest.mark.parametrize('where', ['before','after'])
def test_legacy_reference_lookup_does_not_choose_first_duplicate(where):
    from assistant_foundation.geometry_columns import evidence
    lines = shared_financial_row()
    o = lines.geometry['observations'][4]
    extra = copy.deepcopy(o['tokens'][-2]);extra.update(x=.40,width=.03)
    o['tokens'].insert(0 if where=='before' else len(o['tokens']),extra)
    lines = mobile(lines)
    ex = extract_receipt_items(lines,'999.99')
    diagnostics = []
    assert evidence(ex.items[0],lines,forbidden_name=lambda _:False,
                    diagnostics=diagnostics,validated_unit_table=True) is None
    assert 'ambiguous_native_reference' in diagnostics


def test_equal_offsets_in_different_sources_do_not_conflict():
    lines = shared_financial_row()
    other = copy.deepcopy(lines.geometry['observations'][4])
    other.update(source_index=5,y=.6)
    for t in other['tokens']:t['y']=.6
    lines.geometry['observations'].append(other)
    _, parsed = process(mobile(lines))
    assert len(parsed)==2
    refs = []
    for p in parsed:
        assert p['verification']['unit_price']['status']=='verified' and p['eligibility']['spend']
        refs.append(p['verification']['unit_price']['provenance']['unit_price'])
    assert [r['span'] for r in refs]==[[13,17],[13,17]]
    assert [r['source_index'] for r in refs]==[4,5]


def test_extra_disjoint_description_token_does_not_block_composition():
    lines = shared_financial_row()
    o = lines.geometry['observations'][4]
    o.update(text='2 PAPEL AZUL EXTRA 1,35 2,70',raw_text='2 PAPEL AZUL EXTRA 1,35 2,70')
    for t in o['tokens'][-2:]:t['span']=[v+6 for v in t['span']]
    o['tokens'].insert(3,dict(text='EXTRA',span=[13,18],x=.40,y=.7,width=.05,height=.02))
    _, (p,) = process(mobile(lines))
    assert p['verification']['unit_price']['status']=='verified'
    assert p['verification']['unit_price']['provenance']['unit_price']['span']==[19,23]
    assert p['eligibility']['spend']


@pytest.mark.parametrize('field,axis', [('unit_price','x'),('unit_price','y'),
    ('unit_price','width'),('unit_price','height'),('quantity','x'),('total','x'),('header','x')])
def test_composition_requires_exact_canonical_geometry(field,axis,monkeypatch):
    from assistant_foundation.geometry_columns import evidence
    def wrong_geometry(*args,**kwargs):
        result = evidence(*args,**kwargs)
        ref = result['evidence']['headers'][0] if field=='header' else result['evidence'][field]
        ref['bbox'][axis] += .001
        return result
    monkeypatch.setattr('assistant_foundation.geometry_columns.evidence',wrong_geometry)
    _, (p,) = process(shared_financial_row())
    assert p['verification']['purchase_quantity']['status']=='verified'
    assert all(p['verification'][k]['status']=='unknown'
               for k in ('unit_price','printed_line_total','line_total'))
    assert not p['eligibility']['spend']


@pytest.mark.parametrize('defect', ['q_description','description_price','price_gross',
                                  'duplicate_span','partial_overlap','competing_price',
                                  'no_geometry','bad_span','warnings'])
def test_unsafe_shared_observation_blocks_legacy_call(defect,monkeypatch):
    from unittest.mock import Mock
    lines = shared_financial_row()
    g = lines.geometry
    if defect in ('q_description','description_price','price_gross','competing_price'):
        text,x,width = {'q_description':('3',.22,.04),
            'description_price':('1,35',.46,.06), 'price_gross':('1,35',.72,.06),
            'competing_price':('1,35',.69,.02)}[defect]
        row_token(lines,text,x,width,in_description=True)
        lines = mobile(lines)
    elif defect=='duplicate_span':
        o = g['observations'][4]
        o['tokens'][-1].update(text='1,35',span=[13,17])
        lines = mobile(lines)
    elif defect=='partial_overlap':
        o = g['observations'][4]
        o.update(text='2 PAPEL AZUL 11,00 22,00',raw_text='2 PAPEL AZUL 11,00 22,00')
        o['tokens'][-2].update(text='11,00',span=[13,18])
        o['tokens'][-1].update(text='1,00',span=[14,18])
        lines = mobile(lines)
    elif defect=='no_geometry':
        lines.geometry = None
    elif defect=='bad_span':
        g['observations'][4]['tokens'][-1]['span'] = [0,4]
    else:
        g['warnings'] = ['incomplete']
    if defect in ('q_description','description_price'):
        from assistant_foundation.geometry_columns import evidence
        ex = extract_receipt_items(lines,'999.99')
        otherwise = evidence(ex.items[0],lines,forbidden_name=lambda _:False,
                             allow_partial=True,validated_unit_table=True)
        assert otherwise and otherwise['unit_price']==Decimal('1.35')
    legacy = Mock(side_effect=AssertionError('unsafe evidence must not reach legacy'))
    monkeypatch.setattr('assistant_foundation.geometry_columns.evidence',legacy)
    _, (p,) = process(lines)
    legacy.assert_not_called()
    assert all(p['verification'][k]['status']=='unknown'
               for k in ('purchase_quantity','unit_price','printed_line_total','line_total'))
    assert 'native_unit_columns' not in p['signals']
    assert not p['eligibility']['spend']


def test_shared_arithmetic_conflict_keeps_printed_gross_without_net_or_repaired_price():
    _, (p,) = process(shared_financial_row(amount='2,71'))
    assert p['verification']['purchase_quantity']['status']=='verified'
    assert p['verification']['printed_line_total']['status']=='verified'
    assert p['verification']['printed_line_total']['value']==Decimal('2.71')
    assert p['verification']['printed_line_total']['reason']=='legacy_native_printed_gross'
    assert p['verification']['unit_price']['status']=='unknown'
    assert p['unit_price'] is None and p['verification']['line_total']['status']=='unknown'
    assert not p['eligibility']['spend']


def test_composed_net_without_currency_still_cannot_enable_spend():
    lines = shared_financial_row()
    header = lines.geometry['observations'][3]
    header.update(text='TOTAL',raw_text='TOTAL',width=.06)
    header['tokens'] = header['tokens'][:1]
    _, (p,) = process(mobile(lines))
    assert all(p['verification'][k]['status']=='verified'
               for k in ('purchase_quantity','unit_price','printed_line_total','line_total'))
    assert p['verification']['currency']['status']=='unknown'
    assert not p['eligibility']['spend']


def test_genuinely_missing_field_does_not_trigger_legacy_fallback(monkeypatch):
    from unittest.mock import Mock
    legacy = Mock(side_effect=AssertionError('missing field is not shared-observation evidence'))
    monkeypatch.setattr('assistant_foundation.geometry_columns.evidence',legacy)
    _, (p,) = process(mobile(table(rows=[('2','PAPEL AZUL',None,'2,70')])))
    legacy.assert_not_called()
    assert p['verification']['unit_price']['status']=='unknown'
    assert p['unit_price'] is None


@pytest.mark.parametrize('mismatch', ['quantity','price','gross','header','span'])
def test_composition_rejects_conflicting_legacy_values_or_provenance(mismatch,monkeypatch):
    from assistant_foundation.geometry_columns import evidence
    def conflicting(*args,**kwargs):
        result = evidence(*args,**kwargs)
        assert result is not None
        if mismatch=='quantity':result['purchase_quantity'] = Decimal('9')
        elif mismatch=='price':result['unit_price'] = Decimal('9')
        elif mismatch=='gross':result['line_total'] = Decimal('9')
        elif mismatch=='header':result['evidence']['headers'][0]['source_index'] = 999
        else:result['evidence']['unit_price']['span'] = [0,1]
        return result
    monkeypatch.setattr('assistant_foundation.geometry_columns.evidence',conflicting)
    _, (p,) = process(shared_financial_row())
    assert p['verification']['purchase_quantity']['status']=='verified'
    assert all(p['verification'][k]['status']=='unknown'
               for k in ('unit_price','printed_line_total','line_total'))
    assert not p['eligibility']['spend']


@pytest.mark.parametrize('storage,verification,bound', [
    ('receipt-items-storage-v4','verification-v6-local-frame',True),
    ('receipt-items-storage-v5-native-columns','verification-v7-package-columns',True),
    ('receipt-items-storage-v6-native-multiline','verification-v7-package-columns',True),
    ('receipt-items-storage-v7-measured-volume','verification-v8-measured-volume',True),
    ('receipt-items-storage-v8-native-unit-table','verification-v9-native-unit-table',True),
    ('receipt-items-storage-v7-measured-volume','verification-v9-native-unit-table',False),
    ('receipt-items-storage-v8-native-unit-table','verification-v8-measured-volume',False),
])
def test_exact_native_table_version_compatibility(evidence_db, reader, storage, verification, bound):
    path,_ = evidence_db
    with sqlite3.connect(path) as c:
        run_id,raw = c.execute('SELECT id,result_json FROM assistant_parse_runs WHERE expense_id=1').fetchone()
        run = json.loads(raw)
        for q in run['quantities']:
            q['parsed']['verification_version'] = verification
            c.execute('UPDATE assistant_item_quantities SET parsed_json=? WHERE item_id=(SELECT id FROM assistant_receipt_items WHERE expense_id=1 AND ordinal=?)',
                      (json.dumps(q['parsed']),q['ordinal']))
        c.execute('UPDATE assistant_parse_runs SET parser_version=?,result_json=? WHERE id=?',(storage,json.dumps(run),run_id))
        c.execute('UPDATE assistant_receipt_items SET extractor_version=? WHERE expense_id=1',(storage,))
        c.execute('UPDATE assistant_receipt_coverage SET extractor_version=? WHERE expense_id=1',(storage,))
    assert (reader.list_items(1).rows[0].provenance.integrity == 'BOUND') is bound
