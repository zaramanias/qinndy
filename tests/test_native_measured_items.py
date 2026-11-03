"""Invented native measured tables. No images, private corpus, OCR or provider."""
import copy
import json
import re
import sqlite3
from decimal import Decimal

import pytest

from assistant_foundation import writer
from assistant_foundation.geometry_columns import measured_volume
from assistant_foundation.verification import verify
from mobile_ocr import MobileOCR
from ocr_layout import ReceiptLines
from receipt_item_services import service_kind
from receipt_items import extract_receipt_items, _HEADER, _normal
from tests.test_stage10_1_evidence import evidence_db, reader


def table(q='13,42', rate='1,490', gross='20,00', rate_header='€/L',
          quantity_header='LITROS', name='LIQUIDO', rate_first=True):
    observations = []

    def observation(text, x, y, width):
        i = len(observations)
        words = list(re.finditer(r'\S+', text))
        tokens = [dict(text=m[0], span=list(m.span()), x=x+n*width/len(words), y=y,
                       width=width/len(words), height=.02) for n, m in enumerate(words)]
        observations.append(dict(source_index=i, text=text, raw_text=text, x=x, y=y,
                                 width=width, height=.02, confidence=1, tokens=tokens))
        return i

    qx, rx = (.6, .4) if rate_first else (.4, .6)
    header = [observation('PRODUCTO', .1, .85, .12),
              observation(quantity_header, qx, .85, .08),
              observation('IMPORTE', .82, .85, .09)]
    if rate_header is not None:
        header.append(observation(rate_header, rx, .85, .07))
    row = [observation(name, .1, .7, .18)]
    if q is not None:
        row.append(observation(q, qx, .7, .06))
    if rate is not None:
        row.append(observation(rate, rx, .7, .06))
    if gross is not None:
        row.append(observation(gross, .82, .7, .06))
    for indices in (header, row):
        indices.sort(key=lambda i: observations[i]['x'])
    text = lambda indices: ' '.join(observations[i]['raw_text'] for i in indices)
    return ReceiptLines([text(header), text(row), 'TOTAL 99,99 EUR'],
                        geometry=dict(coordinates='normalized-bottom-left', warnings=[],
                                      observations=observations, line_sources=[header, row, []]))


def process(lines):
    ex = extract_receipt_items(lines, '99.99')  # Never fit fields to receipt total.
    return ex, [verify(i, ex, lines) for i in ex.items]


def test_new_table_header_blocks_previous_measured_header():
    lines = table(rate_first=False)
    g = lines.geometry
    names = {'PRODUCTO': 'ARTICULO', 'LITROS': 'CANTIDAD', '€/L': 'PVP', 'IMPORTE': 'IMPORTE'}
    new_sources = []
    for oid in g['line_sources'][0]:
        o = copy.deepcopy(next(o for o in g['observations'] if o['source_index'] == oid))
        text = names[o['raw_text']]
        o.update(source_index=200 + len(new_sources), y=.78, raw_text=text, text=text)
        for t in o['tokens']:
            t.update(y=.78, text=text, span=[0, len(text)])
        g['observations'].append(o)
        new_sources.append(o['source_index'])
    header = ' '.join(next(o['raw_text'] for o in g['observations'] if o['source_index'] == i)
                      for i in new_sources)
    assert _HEADER.search(_normal(header))
    lines.insert(1, header)
    g['line_sources'].insert(1, new_sources)
    ex, (p,) = process(lines)
    assert ex.items[0].source_lines == [2]
    assert measured_volume(ex.items[0], lines) is None
    assert p['verification']['volume']['status'] == 'unknown'
    assert 'measured_columns' not in p['signals']
    assert 'unit_price_by_volume' not in p['verification']


def test_immediate_measured_header_keeps_exact_provenance():
    _, (p,) = process(table())
    assert p['verification']['volume']['status'] == 'verified'
    assert p['verification']['unit_price_by_volume']['status'] == 'verified'
    assert p['signals']['measured_columns']['source_lines'] == [0, 1]


@pytest.mark.parametrize('rate_first,x', [(True, .52), (True, .74), (False, .74)])
def test_source_bound_number_straddling_numeric_columns_abstains(rate_first, x):
    lines = table(rate_first=rate_first)
    g = lines.geometry
    extra = copy.deepcopy(next(o for o in g['observations'] if o['raw_text'] == '13,42'))
    extra.update(source_index=100, raw_text='99,99', text='99,99', x=x, width=.06)
    extra['tokens'][0].update(text='99,99', span=[0, 5], x=x, width=.06)
    g['observations'].append(extra)
    g['line_sources'][1].append(100)
    by_id = {o['source_index']: o for o in g['observations']}
    g['line_sources'][1].sort(key=lambda i: by_id[i]['x'])
    lines[1] = ' '.join(by_id[i]['raw_text'] for i in g['line_sources'][1])
    ex, (p,) = process(lines)
    assert measured_volume(ex.items[0], lines) is None
    assert p['verification']['volume']['status'] == 'unknown'
    assert 'unit_price_by_volume' not in p['verification']
    assert 'measured_columns' not in p['signals']


def test_separate_unknown_numeric_column_does_not_block_volume():
    _, (p,) = process(table(rate_header='AUX', rate='99,99'))
    assert p['total_volume'] == Decimal('13.42')
    assert p['verification']['volume']['status'] == 'verified'
    assert p['verification']['printed_line_total']['status'] == 'verified'
    assert p['verification']['unit_price_by_volume']['status'] == 'unknown'
    assert p['signals']['measured_columns']['source_lines'] == [0, 1]


def mobile_measured_row(raw, spans):
    """One native numeric observation; bbox must never substitute for span identity."""
    g = table().geometry
    boxes = g['observations'][:4] + [g['observations'][4]]  # headers + literal description
    tokens = [dict(text=raw[a:b], span=[a, b], x=x, y=.7, width=.06, height=.02)
              for x, (a, b) in zip((.4, .6, .82), spans)]  # rate, volume, gross
    boxes.append(dict(raw_text=raw, x=.4, y=.7, width=.48, height=.02, tokens=tokens))
    observations = [dict(order=i, text=o['raw_text'],
                         bounding_box={k: o[k] for k in ('x', 'y', 'width', 'height')},
                         tokens=[dict(text=t['text'], span=t['span'],
                                      bounding_box={k: t[k] for k in ('x', 'y', 'width', 'height')})
                                 for t in o['tokens']]) for i, o in enumerate(boxes)]
    dto = MobileOCR.model_validate(dict(engine='ml-kit', platform='android',
        raw_text='\n'.join(o['text'] for o in observations), lines=observations))
    return dto.receipt_lines()


@pytest.mark.parametrize('raw,spans', [
    ('1,50 2,25', [(0, 4), (0, 4), (5, 9)]),  # rate == volume span
    ('1,00 2,25', [(0, 4), (5, 9), (5, 9)]),  # volume == gross span
    ('2,25 1,00', [(0, 4), (5, 9), (0, 4)]),  # rate == gross span
])
def test_duplicate_native_span_via_mobile_model_abstains(raw, spans):
    lines = mobile_measured_row(raw, spans)
    numeric = next(o for o in lines.geometry['observations'] if o['raw_text'] == raw)
    assert len({tuple(t['span']) for t in numeric['tokens']}) == 2
    assert len({t['x'] for t in numeric['tokens']}) == 3  # different boxes, same printed owner
    ex, (p,) = process(lines)
    assert measured_volume(ex.items[0], lines) is None
    assert p['verification']['volume']['status'] == 'unknown'
    assert p['verification']['purchase_quantity']['status'] == 'unknown'
    assert 'unit_price_by_volume' not in p['verification']
    assert 'printed_line_total' not in p['verification']
    assert 'measured_columns' not in p['signals']
    assert p['total_volume'] is None and not p['eligibility']['spend']


@pytest.mark.parametrize('raw,spans', [
    ('11,50 17,25', [(0, 5), (1, 5), (6, 11)]),  # exact review case: volume inside rate
    ('11,505 17,31', [(0, 5), (1, 6), (7, 12)]),  # partial overlap
    ('11,505 17,26', [(1, 5), (0, 6), (7, 12)]),  # rate inside volume
    ('12,50 5,00', [(6, 10), (1, 5), (0, 5)]),  # volume inside gross
    ('12,50 5,00', [(1, 5), (6, 10), (0, 5)]),  # rate inside gross
])
def test_overlapping_native_spans_via_mobile_model_abstain(raw, spans):
    lines = mobile_measured_row(raw, spans)
    assert len(set(spans)) == 3  # Distinct endpoints must not disguise shared printed text.
    ex, (p,) = process(lines)
    assert measured_volume(ex.items[0], lines) is None
    assert p['verification']['volume']['status'] == 'unknown'
    assert p['verification']['purchase_quantity']['status'] == 'unknown'
    assert 'unit_price_by_volume' not in p['verification']
    assert 'printed_line_total' not in p['verification']
    assert 'measured_columns' not in p['signals']
    assert p['total_volume'] is None and not p['eligibility']['spend']


def test_adjacent_half_open_native_spans_remain_independent():
    # [0,5) and [5,10) share an endpoint, not any source characters.
    lines = mobile_measured_row('01,5001,50 02,25', [(0, 5), (5, 10), (11, 16)])
    _, (p,) = process(lines)
    assert p['verification']['volume']['status'] == 'verified'
    assert p['verification']['unit_price_by_volume']['status'] == 'verified'
    assert p['verification']['printed_line_total']['status'] == 'verified'
    proof = p['signals']['measured_columns']
    assert proof['rate']['span'] == [0, 5] and proof['quantity']['span'] == [5, 10]
    assert proof['rate']['source_index'] == proof['quantity']['source_index']
    assert proof['source_lines'] == [0, 1]


def test_same_native_offsets_from_different_observations_remain_independent():
    _, (p,) = process(table())
    proof = p['signals']['measured_columns']
    fields = [proof[k] for k in ('quantity', 'rate', 'total')]
    assert {tuple(t['span']) for t in fields} == {(0, 5)}
    assert len({t['source_index'] for t in fields}) == 3
    assert p['verification']['volume']['status'] == 'verified'
    assert p['verification']['unit_price_by_volume']['status'] == 'verified'


@pytest.mark.parametrize('invalid_span', [(-1, 4), (4, 0), (0, 999)])
def test_mobile_model_still_rejects_malformed_native_spans(invalid_span):
    # Invalid slices may also produce an empty token, rejected before the span validator.
    with pytest.raises(ValueError):
        mobile_measured_row('1,50 1,50 2,25', [invalid_span, (5, 9), (10, 14)])


def test_unique_native_spans_in_one_mobile_observation_remain_valid():
    lines = mobile_measured_row('1,50 1,50 2,25', [(0, 4), (5, 9), (10, 14)])
    _, (p,) = process(lines)
    assert p['verification']['volume']['status'] == 'verified'
    assert p['total_volume'] == Decimal('1.50') and p['purchase_unit'] == 'l'
    assert p['verification']['unit_price_by_volume']['status'] == 'verified'
    assert p['verification']['printed_line_total']['status'] == 'verified'
    proof = p['signals']['measured_columns']
    owners = [(proof[k]['source_index'], tuple(proof[k]['span'])) for k in ('quantity', 'rate', 'total')]
    assert len(set(owners)) == 3 and len({owner[0] for owner in owners}) == 1
    assert proof['source_lines'] == [0, 1]
    assert p['total_quantity'] is None and not p['eligibility']['spend']


@pytest.mark.parametrize('rate_first', [True, False])
def test_measured_columns_separate_volume_gross_rate_and_net(rate_first):
    lines = table(rate_first=rate_first)
    before = copy.deepcopy(lines)
    ex, (p,) = process(lines)
    assert ex.items[0].quantity is None  # Independent verification, raw extraction retained.
    assert p['purchase_quantity'] == p['total_volume'] == Decimal('13.42')
    assert p['purchase_unit'] == 'l'
    assert p['total_quantity'] is None and not p['eligibility']['purchased_units']
    assert p['verification']['quantity_semantics']['value'] == 'measured_volume'
    assert p['verification']['volume']['status'] == 'verified'
    assert p['verification']['printed_line_total']['value'] == Decimal('20.00')
    assert p['verification']['printed_line_total']['status'] == 'verified'
    rate = p['verification']['unit_price_by_volume']
    assert rate['status'] == 'verified' and rate['value'] == Decimal('1.490')
    assert rate['unit'] == 'EUR/l'
    assert p['verification']['unit_price']['value'] is None
    assert p['verification']['line_total']['status'] == 'unknown'
    assert not p['eligibility']['spend']
    assert p['normalized_unit_price']['per_l'] is None
    assert lines == before and lines.geometry == before.geometry


@pytest.mark.parametrize('header', ['BROKEN', 'precio'])
def test_unknown_rate_heading_never_reconstructed(header):
    _, (p,) = process(table(rate_header=header))
    assert p['verification']['volume']['status'] == 'verified'
    assert p['verification']['unit_price_by_volume']['status'] == 'unknown'
    assert p['verification']['unit_price_by_volume']['value'] is None
    assert p['unit_price'] is None and p['normalized_unit_price']['per_l'] is None


@pytest.mark.parametrize('q,rate,gross,valid', [
    ('7,321', '1,637', '11,98', True),
    ('13,42', '1,490', '20,00', True),
    ('13,42', '1,490', '20,01', False),
])
def test_printed_rate_cent_rounding_only(q, rate, gross, valid):
    _, (p,) = process(table(q=q, rate=rate, gross=gross))
    assert p['verification']['volume']['status'] == 'verified'
    assert (p['verification']['unit_price_by_volume']['status'] == 'verified') is valid
    if not valid:
        assert p['verification']['unit_price_by_volume']['value'] is None
    assert not p['eligibility']['spend']


def test_missing_rate_never_divides_total_by_quantity():
    _, (p,) = process(table(rate=None))
    assert p['total_volume'] == Decimal('13.42')
    assert p['verification']['unit_price_by_volume']['value'] is None
    assert p['normalized_unit_price']['per_l'] is None


def test_three_column_table_without_rate():
    _, (p,) = process(table(rate=None, rate_header=None))
    assert p['total_volume'] == Decimal('13.42')
    assert p['verification']['printed_line_total']['value'] == Decimal('20.00')
    assert p['verification']['unit_price_by_volume']['value'] is None


def test_unheaded_extra_number_is_ambiguous_not_a_rate():
    _, (p,) = process(table(rate_header=None))
    assert p['verification']['volume']['status'] == 'unknown'
    assert 'unit_price_by_volume' not in p['verification']


@pytest.mark.parametrize('missing', ['q', 'gross'])
def test_missing_printed_value_never_reconstructed(missing):
    lines = table(**{missing: None})
    ex, parsed = process(lines)
    assert all(measured_volume(i, lines) is None for i in ex.items)
    assert all(not p['eligibility']['volume'] for p in parsed)


@pytest.mark.parametrize('defect', ['no_geometry', 'warnings', 'span', 'duplicate_id',
                                  'reused_source', 'missing_source', 'competing_row',
                                  'competing_header', 'overlap', 'wrong_row', 'unlabeled', 'tax_header'])
def test_native_and_dimensional_proof_fail_closed(defect):
    lines = table()
    g = lines.geometry
    qobs = next(o for o in g['observations'] if o['raw_text'] == '13,42')
    if defect == 'no_geometry':
        lines.geometry = None
    elif defect == 'warnings':
        g['warnings'] = ['incomplete']
    elif defect == 'span':
        qobs['tokens'][0]['span'] = [1, 5]
    elif defect == 'duplicate_id':
        g['observations'].append(copy.deepcopy(qobs))
    elif defect == 'reused_source':
        g['line_sources'][2] = [qobs['source_index']]
    elif defect == 'missing_source':
        g['line_sources'][1].remove(qobs['source_index'])
    elif defect in ('competing_row', 'competing_header'):
        original = (qobs if defect == 'competing_row' else
                    next(o for o in g['observations'] if o['raw_text'] == 'LITROS'))
        other = copy.deepcopy(original)
        other['source_index'] = 500
        g['observations'].append(other)
    elif defect == 'overlap':
        qobs['tokens'][0]['width'] = .3
    elif defect == 'wrong_row':
        qobs['y'] = qobs['tokens'][0]['y'] = .5
    elif defect == 'unlabeled':
        lines = table(quantity_header='CANTIDAD')
    else:
        lines[0] = 'IVA ' + lines[0]
    ex, parsed = process(lines)
    assert all(measured_volume(i, lines) is None for i in ex.items)
    assert all(not p['eligibility']['volume'] for p in parsed)


def test_measured_package_description_requires_its_own_column_value():
    _, (p,) = process(table(name='BEBIDA 0,5L'))
    assert p['unit_size'] == Decimal('.5')  # package remains independently parsed
    assert p['total_volume'] == Decimal('13.42')  # never package * measurement
    assert p['total_quantity'] is None


@pytest.mark.parametrize('size', ['0,50L', '0,5L', '1,5L', '0,7L', '2L'])
def test_package_size_is_not_purchased_measurement(size):
    _, (p,) = process(ReceiptLines(['ARTICULOS', f'BEBIDA {size} 1,25', 'TOTAL 1,25 EUR']))
    assert p['unit_size'] == Decimal(size[:-1].replace(',', '.'))
    assert p['purchase_quantity'] is None and p['total_volume'] is None
    assert not p['eligibility']['volume']


def test_unlabeled_arithmetic_and_service_number_do_not_create_measurement():
    lines = ReceiptLines(['SU PRODUCTO IMPORTE', '4 LIQUIDO 11,98', '7,321 * 1,637', 'TOTAL 11,98 EUR'])
    ex, (p,) = process(lines)
    assert 'line 2: unassigned_numeric_line' in ex.warnings
    assert p['purchase_quantity'] is None and p['total_volume'] is None
    assert 'unit_price_by_volume' not in p['verification']


@pytest.mark.parametrize('label', ['BASE 12.34 IVA 21.00 % 2.59',
                                 'Importe pagado 14.93 Efectivo', 'Le atendio : OPERADOR'])
def test_service_rows_are_not_products(label):
    assert service_kind(label) in ('tax', 'payment', 'footer')
    ex = extract_receipt_items(['ARTICULOS', 'PAPEL 1,25', label, 'FAKE 9,00'])
    assert [i.name for i in ex.items] == ['PAPEL']


def test_ordinary_integer_purchase_stays_pcs():
    _, (p,) = process(ReceiptLines(['ARTICULOS', 'PAPEL 3 x 2,00 6,00', 'TOTAL 6,00 EUR']))
    assert p['purchase_quantity'] == 3 and p['purchase_unit'] == 'pcs'
    assert p['total_quantity'] == 3 and p['total_volume'] is None


def test_writer_reader_bound_measured_quantity_without_monetary_authority(evidence_db, reader):
    path, _ = evidence_db
    lines = table(rate_header='BROKEN')
    source = dict(source='receipt-ocr-v1', lines=list(lines), geometry=lines.geometry,
                  raw_ocr='\n'.join(lines))
    with sqlite3.connect(path) as c:
        c.execute("INSERT INTO expenses VALUES(6,10,'2026-10-05','Invented','other',20,'x.jpg')")
        writer.save(c, 10, 6, source, '20.00')
        stored = json.loads(c.execute('SELECT parsed_json FROM assistant_item_quantities q JOIN assistant_receipt_items i ON i.id=q.item_id WHERE i.expense_id=6').fetchone()[0])
        assert stored['verification']['volume']['status'] == 'verified'
        assert stored['verification']['unit_price_by_volume']['status'] == 'unknown'
    item, = reader.list_items(6).rows
    assert item.provenance.integrity == 'BOUND'
    assert item.purchase_quantity.status == 'VERIFIED'
    assert item.purchase_quantity.value == '13.42' and item.purchase_quantity.unit == 'l'
    assert item.quantity_semantics.value == 'measured_volume'
    assert not item.monetary.spend_eligible
    assert item.monetary.unit_price.status == 'UNKNOWN'
    assert item.monetary.line_total.status == 'UNKNOWN'


def test_reprocess_preserves_raw_and_old_run_and_requires_exact_new_chain(evidence_db, reader):
    path, _ = evidence_db
    with sqlite3.connect(path) as c:
        source_before = c.execute('SELECT source_json,source_hash FROM assistant_receipt_sources WHERE expense_id=1').fetchone()
        old_run_id, old_run = c.execute('SELECT id,result_json FROM assistant_parse_runs WHERE expense_id=1').fetchone()
        # Represent a previously persisted exact old chain, without re-running verification.
        legacy = json.loads(old_run)
        for q in legacy['quantities']:
            q['parsed']['verification_version'] = 'verification-v7-package-columns'
            c.execute('UPDATE assistant_item_quantities SET parsed_json=? WHERE item_id=(SELECT id FROM assistant_receipt_items WHERE expense_id=1 AND ordinal=?)',
                      (json.dumps(q['parsed']), q['ordinal']))
        legacy_json = json.dumps(legacy)
        c.execute('UPDATE assistant_parse_runs SET parser_version=?,result_json=? WHERE id=?',
                  ('receipt-items-storage-v6-native-multiline', legacy_json, old_run_id))
        c.execute("UPDATE assistant_receipt_items SET extractor_version='receipt-items-storage-v6-native-multiline' WHERE expense_id=1")
        c.execute("UPDATE assistant_receipt_coverage SET extractor_version='receipt-items-storage-v6-native-multiline' WHERE expense_id=1")
    assert reader.list_items(1).rows[0].provenance.integrity == 'BOUND'
    with sqlite3.connect(path) as c:
        # Normal save is a no-op for existing RAW, not an authority upgrade.
        writer.save(c, 10, 1, json.loads(source_before[0]), '2.93')
        assert c.execute('SELECT count(*) FROM assistant_parse_runs WHERE expense_id=1').fetchone()[0] == 1
        writer.reprocess(c, 10, 1)
        assert c.execute('SELECT result_json FROM assistant_parse_runs WHERE id=?', (old_run_id,)).fetchone()[0] == legacy_json
        assert c.execute('SELECT source_json,source_hash FROM assistant_receipt_sources WHERE expense_id=1').fetchone() == source_before
    item = reader.list_items(1).rows[0]
    assert item.provenance.integrity == 'BOUND'
    assert item.provenance.parse_run_id != old_run_id
    assert item.provenance.parser_version == writer.VERSION
    # A new writer with old verification is not an accepted compatibility combination.
    with sqlite3.connect(path) as c:
        run_id, raw = c.execute('SELECT id,result_json FROM assistant_parse_runs WHERE expense_id=1 ORDER BY id DESC LIMIT 1').fetchone()
        run = json.loads(raw)
        for q in run['quantities']:
            q['parsed']['verification_version'] = 'verification-v7-package-columns'
            c.execute('UPDATE assistant_item_quantities SET parsed_json=? WHERE item_id=(SELECT id FROM assistant_receipt_items WHERE expense_id=1 AND ordinal=?)',
                      (json.dumps(q['parsed']), q['ordinal']))
        c.execute('UPDATE assistant_parse_runs SET result_json=? WHERE id=?', (json.dumps(run), run_id))
    assert reader.list_items(1).rows[0].provenance.integrity == 'UNBOUND'


@pytest.mark.parametrize('legacy_writer', ['receipt-items-storage-v4',
                                         'receipt-items-storage-v5-native-columns',
                                         'receipt-items-storage-v6-native-multiline'])
def test_new_verification_with_old_writer_is_unbound(evidence_db, reader, legacy_writer):
    path, _ = evidence_db
    with sqlite3.connect(path) as c:
        c.execute('UPDATE assistant_parse_runs SET parser_version=? WHERE expense_id=1', (legacy_writer,))
        c.execute('UPDATE assistant_receipt_items SET extractor_version=? WHERE expense_id=1', (legacy_writer,))
        c.execute('UPDATE assistant_receipt_coverage SET extractor_version=? WHERE expense_id=1', (legacy_writer,))
    assert reader.list_items(1).rows[0].provenance.integrity == 'UNBOUND'

