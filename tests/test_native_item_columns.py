"""Invented native table patterns; no private corpus, images, provider or live DB."""
import copy
import json
import re
import sqlite3
from decimal import Decimal

import pytest

from assistant_foundation import migrations, writer
from assistant_foundation.geometry_columns import evidence
from assistant_foundation.verification import verify
from ocr_layout import ReceiptLines
from receipt_items import extract_receipt_items
from tests.test_stage10_1_evidence import evidence_db, reader


def table(name='CRACKER ZERO 00', quantity=8, price='0,65', amount='5,20'):
    observations = []

    def observation(text, x, y, width, positions=None):
        index = len(observations)
        tokens = []
        for n, match in enumerate(re.finditer(r'\S+', text)):
            tx, tw = positions[n] if positions else (x, width)
            tokens.append(dict(text=match[0], span=list(match.span()), x=tx, y=y,
                               width=tw, height=.02))
        observations.append(dict(source_index=index, text=text, raw_text=text,
                                 x=x, y=y, width=width, height=.02, tokens=tokens))
        return index

    headers = [observation('CANT ARTICULO', .1, .85, .32, [(.1, .05), (.2, .22)]),
               observation('PVP', .65, .85, .07), observation('EUROS', .8, .85, .08)]
    label = f'{quantity} {name}'
    words = label.split()
    positions = [(.12, .02)] + [(.18 + i * .055, .05) for i in range(len(words) - 1)]
    if re.fullmatch(r'\d+(?:[.,]\d+)?(?:kg|g|ml|cl|l|uds?)|\d+[.,]\d', words[-1], re.I):
        # Native description token intrudes into the coarse price band.
        positions[-1] = (.53, .06)
    row = [observation(label, .12, .7, .48, positions)]
    if price is not None:
        row.append(observation(price, .66, .7, .055))
    row.append(observation(amount, .82, .7, .06))
    text = f'{label} ' + (f'{price} ' if price is not None else '') + amount
    return ReceiptLines(['CANT ARTICULO PVP EUROS', text, f'TOTAL {amount} EUR'],
                        geometry=dict(coordinates='normalized-bottom-left', warnings=[],
                                      observations=observations, line_sources=[headers, row, []]))


def process(lines, total=None):
    extraction = extract_receipt_items(lines, total)
    item = extraction.items[0]
    return item, verify(item, extraction, lines)


def test_native_columns_prove_printed_quantity_price_total():
    lines = table()
    before = copy.deepcopy(lines)
    item, parsed = process(lines, '999')  # Receipt-total fitting cannot authorize fields.
    assert item.amount is None  # Existing extraction ambiguity is not rewritten.
    for field, value in [('purchase_quantity', '8'), ('unit_price', '.65'), ('line_total', '5.20')]:
        assert parsed['verification'][field]['status'] == 'verified'
        assert parsed['verification'][field]['value'] == Decimal(value)
    assert parsed['eligibility']['spend']
    assert lines == before and lines.geometry == before.geometry


@pytest.mark.parametrize('size', ['0,50L', '0,5L', '0,7L', '2L', '119G', '250G',
                                  '1,50kg', '0,50ml', '0,50cl', '2,00ud', '2,00uds', '1,5'])
def test_package_is_not_money_or_purchase_count(size):
    lines = table(name='DRINK ' + size, quantity=1, price=None, amount='1,99')
    item, parsed = process(lines, '1.99')
    assert item.amount == Decimal('1.99')
    assert item.quantity == 1
    assert item.name == 'DRINK ' + size
    assert not item.ambiguities
    assert parsed['verification']['purchase_quantity']['value'] == 1
    assert parsed['verification']['line_total']['status'] == 'verified'
    assert parsed['verification']['line_total']['value'] == Decimal('1.99')
    assert parsed['verification']['unit_price']['value'] is None  # No printed PVP.


@pytest.mark.parametrize('name', ['DRINK 0,50', 'DRINK 0,50LX', 'SKU0,50L', 'DRINK 0,50L/kg'])
def test_ambiguous_numbers_are_not_dismissed_as_packages(name):
    # Per-unit suffix needs its own relationship proof, not package masking.
    extraction = extract_receipt_items(['CANT ARTICULO', f'1 {name} 1,99', 'TOTAL 1,99'])
    assert extraction.items[0].amount is None


def test_conflicting_pvp_only_allows_independent_printed_fields():
    lines = table(name='WATER 0,5', quantity=6, price='0,25', amount='1,56')
    item, parsed = process(lines, '1.56')
    assert evidence(item, lines, forbidden_name=lambda _: False) is None  # Default contract unchanged.
    assert parsed['verification']['purchase_quantity']['status'] == 'verified'
    assert parsed['verification']['purchase_quantity']['value'] == 6
    assert parsed['verification']['printed_line_total']['status'] == 'verified'
    assert parsed['verification']['printed_line_total']['value'] == Decimal('1.56')
    assert parsed['verification']['unit_price'] == dict(value=None, status='unknown', reason='quantity_price_mismatch')
    assert parsed['verification']['line_total']['status'] != 'verified'
    assert not parsed['eligibility']['spend']
    assert parsed['unit_price'] is None
    assert parsed['signals']['financial_columns']['arithmetic_conflict'] is True
    assert parsed['signals']['financial_columns']['evidence']['unit_price']['text'] == '0,25'
    assert '0.26' not in json.dumps(parsed, default=str)
    assert lines[1].endswith('0,25 1,56')


@pytest.mark.parametrize('amount', ['79', '0;79', '2, 16'])
def test_missing_or_corrupt_ocr_is_not_reconstructed(amount):
    lines = table(name='SNACK 250G', quantity=1, price=None, amount=amount)
    item, parsed = process(lines, '4.79')
    assert item.amount is None
    assert parsed['verification']['line_total']['status'] != 'verified'
    assert not parsed['eligibility']['spend']
    assert '3.79' not in json.dumps(parsed, default=str)


@pytest.mark.parametrize('change', ['missing_geometry', 'warning', 'header', 'detached_size', 'straddle'])
def test_native_proof_fail_closed(change):
    lines = table()
    if change == 'missing_geometry':
        lines.geometry = None
    elif change == 'warning':
        lines.geometry['warnings'] = ['incomplete']
    elif change == 'header':
        lines.geometry['observations'][1]['tokens'][0]['text'] = 'UNKNOWN'
    elif change == 'detached_size':
        lines.geometry['observations'][4]['tokens'][0]['text'] = '0,65L'
    else:
        lines.geometry['observations'][4]['tokens'][0].update(x=.75, width=.06)
    _, parsed = process(lines, '5.20')
    assert parsed['verification']['line_total']['status'] != 'verified'
    assert not parsed['eligibility']['spend']


@pytest.mark.parametrize('conflict', [False, True])
def test_discounts_still_block_net_even_with_columns(conflict):
    lines = (table(name='WATER 0,5', quantity=6, price='0,25', amount='1,56') if conflict
             else table(name='DRINK 0,50L', quantity=1, price=None, amount='1,99'))
    lines.insert(2, 'Descuento mensual -0,20')
    lines.geometry['line_sources'].insert(2, [])
    _, parsed = process(lines, '1.79')
    assert parsed['verification']['line_total']['status'] != 'verified'
    assert not parsed['eligibility']['spend']


@pytest.mark.parametrize('change', ['overlap', 'one_money_token'])
def test_unitless_decimal_needs_independent_native_description(change):
    lines = table(name='WATER 0,5', quantity=6, price='0,25', amount='1,56')
    if change == 'overlap':
        lines.geometry['observations'][3]['width'] = .6
    else:
        lines.geometry['observations'][4]['tokens'] = []
    _, parsed = process(lines, '1.56')
    assert parsed['verification']['purchase_quantity']['status'] != 'verified'
    assert parsed['verification']['unit_price']['status'] != 'verified'
    assert 'printed_line_total' not in parsed['verification']
    assert not parsed['eligibility']['spend']


def test_writer_preserves_native_geometry_in_verification():
    lines = table()
    source = dict(source='receipt-ocr-v1', lines=list(lines), geometry=lines.geometry, raw_ocr='\n'.join(lines))
    original = copy.deepcopy(source)
    # Disposable memory DB only. No application/production DB is opened.
    with sqlite3.connect(':memory:') as conn:
        conn.execute('PRAGMA foreign_keys=ON')
        conn.execute('CREATE TABLE expenses(id INTEGER PRIMARY KEY,user_id INTEGER,date TEXT)')
        conn.execute("INSERT INTO expenses VALUES(1,1,'2026-01-01')")
        conn.commit()
        migrations.migrate(conn)
        writer.save(conn, 1, 1, source, '5.20')
        parsed = json.loads(conn.execute('SELECT parsed_json FROM assistant_item_quantities').fetchone()[0])
        assert parsed['verification']['purchase_quantity']['status'] == 'verified'
        assert parsed['verification']['purchase_quantity']['value'] == '8'
        assert parsed['verification']['unit_price']['value'] == '0.65'
        assert parsed['verification']['line_total']['value'] == '5.20'
        assert parsed['signals']['financial_columns']['evidence']['headers']
        assert parsed['signals']['geometry_rejections'] == []
        assert json.loads(conn.execute('SELECT source_json FROM assistant_receipt_sources').fetchone()[0]) == original
    assert source == original


@pytest.mark.parametrize('writer_version,verification_version,bound', [
    ('receipt-items-storage-v4', 'verification-v6-local-frame', True),
    ('receipt-items-storage-v5-native-columns', 'verification-v7-package-columns', True),
    ('receipt-items-storage-v6-native-multiline', 'verification-v7-package-columns', True),
    ('receipt-items-storage-v4', 'verification-v7-package-columns', False),
    ('receipt-items-storage-v5-native-columns', 'verification-v6-local-frame', False),
    ('receipt-items-storage-v6-native-multiline', 'verification-v6-local-frame', False),
])
def test_exact_version_chains_preserve_legacy_and_reject_mixed(
        evidence_db, reader, writer_version, verification_version, bound):
    path, _ = evidence_db  # Disposable existing synthetic fixture only.
    with sqlite3.connect(path) as conn:
        run = json.loads(conn.execute('SELECT result_json FROM assistant_parse_runs WHERE expense_id=1').fetchone()[0])
        for quantity in run['quantities']:
            quantity['parsed']['verification_version'] = verification_version
        conn.execute('UPDATE assistant_parse_runs SET parser_version=?,result_json=? WHERE expense_id=1',
                     (writer_version, json.dumps(run)))
        conn.execute('UPDATE assistant_receipt_items SET extractor_version=? WHERE expense_id=1', (writer_version,))
        conn.execute('UPDATE assistant_receipt_coverage SET extractor_version=? WHERE expense_id=1', (writer_version,))
        for row in conn.execute('SELECT id,ordinal FROM assistant_receipt_items WHERE expense_id=1').fetchall():
            parsed = next(q['parsed'] for q in run['quantities'] if q['ordinal'] == row[1])
            conn.execute('UPDATE assistant_item_quantities SET parsed_json=? WHERE item_id=?',
                         (json.dumps(parsed), row[0]))
    item = reader.list_items(1).rows[0]
    assert (item.provenance.integrity == 'BOUND') is bound
    assert item.monetary.spend_eligible is bound
