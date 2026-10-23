"""Internal adaptive pagination; invented receipts and disposable SQLite only."""
from dataclasses import asdict, replace
from datetime import date
import json
import sqlite3
from unittest.mock import Mock

import pytest

from assistant_foundation import migrations, writer
from assistant_foundation.evidence_models import FieldEvidence
from assistant_foundation.evidence_reader import EvidenceReader, EvidenceReadError, MAX_OUTPUT_BYTES
from assistant_foundation.expense_assistant import ExpenseAssistant
from assistant_foundation.expense_calculations import ExpenseCalculations

START, END = '2026-10-01', '2026-10-24'
LABEL = 'МОЛОКО ЦЕЛЬНОЕ БЕЗ ЛАКТОЗЫ СЕМЕЙНОЕ'


@pytest.fixture
def build(tmp_path, monkeypatch):
    monkeypatch.setenv('QINNDY_PRODUCT_IDENTITY_ENABLED', '0')
    monkeypatch.delenv('QINNDY_DEFAULT_CURRENCY', raising=False)
    monkeypatch.setattr('assistant_foundation.intent_provider.urlopen',
                        Mock(side_effect=AssertionError('no network')))

    def create(counts, *, expenses=None, verified=True):
        path = tmp_path / 'synthetic.sqlite'
        with sqlite3.connect(path) as c:
            c.execute('PRAGMA foreign_keys=ON')
            c.execute('''CREATE TABLE expenses(id INTEGER PRIMARY KEY,user_id INTEGER,
                date TEXT,company TEXT,category TEXT,amount REAL,filename TEXT)''')
            c.commit()
            migrations.migrate(c)
            for eid, count in enumerate(counts, 1):
                c.execute("INSERT INTO expenses VALUES(?,7,'2026-10-15',"
                          "'SYNTHETIC SHOP','groceries',?,'synthetic.jpg')", (eid, count))
                if not verified:
                    c.executemany('''INSERT INTO assistant_receipt_items
                        (expense_id,ordinal,raw_text,original_name,extractor_version)
                        VALUES(?,?,?,?,?)''',
                        [(eid, i, 'SYNTHETIC', 'SYNTHETIC', writer.VERSION) for i in range(count)])
                    continue
                lines = ['SYNTHETIC SHOP', 'Cant Articulo Importe EUROS']
                lines += [f'1 {LABEL} {chr(1040 + i // 26)}{chr(1040 + i % 26)} 1,00'
                          for i in range(count)] + [f'TOTAL {count},00']
                source = {'source': 'receipt-ocr-v1', 'lines': lines, 'raw_ocr': '\n'.join(lines),
                          'geometry': {'schema': 'vision-observations-v1',
                              'coordinates': 'normalized-bottom-left', 'warnings': [],
                              'line_sources': [[i] for i in range(len(lines))],
                              'observations': [{'source_index': i, 'raw_text': text, 'text': text,
                                  'x': .1, 'y': .5, 'width': .8, 'height': .01, 'confidence': .9}
                                  for i, text in enumerate(lines)]}}
                writer.save(c, 7, eid, source, count)
            for eid in range(len(counts) + 1, (expenses or len(counts)) + 1):
                c.execute("INSERT INTO expenses VALUES(?,7,'2026-10-15',"
                          "'SYNTHETIC MANUAL','other',1,'manual expense')", (eid,))
            c.commit()
        return EvidenceReader._from_authenticated_user(7, path)
    return create


def ids(reader):
    with sqlite3.connect(reader._db_path) as c:
        return [row[0] for row in c.execute(
            'SELECT id FROM assistant_receipt_items ORDER BY expense_id,ordinal,id')]


def test_below_bound_page_needs_no_retry(build, monkeypatch):
    reader = build([36])
    page = reader.list_items(1, limit=50)
    assert len(json.dumps(asdict(page), ensure_ascii=False, allow_nan=False).encode()) <= MAX_OUTPUT_BYTES
    original = reader._items_page
    spy = Mock(wraps=original)
    monkeypatch.setattr(reader, '_items_page', spy)
    pairs, total, persisted = reader.item_calculation_snapshot(START, END)
    assert (len(pairs), total, persisted) == (36, 1, 1)
    assert [(call.args[2], call.args[3]) for call in spy.call_args_list] == [(50, 0)]


def test_verbose_page_retries_same_offset_without_loss(build, monkeypatch):
    reader = build([37])
    # Public pagination retains the real 96 KiB failure.
    with pytest.raises(EvidenceReadError, match='^output_limit_exceeded$'):
        reader.list_items(1, limit=50)
    spy = Mock(wraps=reader._items_page)
    monkeypatch.setattr(reader, '_items_page', spy)
    pairs, total, persisted = reader.item_calculation_snapshot(START, END)
    actual = [item.item_id for _, item in pairs]
    assert (len(pairs), total, persisted) == (37, 1, 1)
    assert actual == ids(reader)
    assert len(set(actual)) == 37
    assert [(call.args[2], call.args[3]) for call in spy.call_args_list] == [
        (50, 0), (25, 0), (25, 25)]
    # Successful internal calculation must not alter public page behavior.
    with pytest.raises(EvidenceReadError, match='^output_limit_exceeded$'):
        reader.list_items(1, limit=50)


def test_realistic_snapshot_and_deterministic_milk_spend(build):
    reader = build([37, 37, 37, 23], expenses=47)
    pairs, total, persisted = reader.item_calculation_snapshot(START, END)
    actual = [item.item_id for _, item in pairs]
    assert (len(pairs), total, persisted) == (134, 47, 4)
    assert actual == ids(reader)
    assert len(set(actual)) == 134
    provider = Mock()
    provider.interpret.side_effect = AssertionError('deterministic milk needs no provider')
    answer = ExpenseAssistant(ExpenseCalculations(reader), provider,
                              today=date(2026, 10, 23)).ask('сколько я потратил на молоко?')
    assert answer['status'] == 'ANSWERED'
    assert answer['tool'] == 'receipt_items'
    assert answer['data']['matched_items'] == 134
    assert answer['data']['totals'] == [dict(currency='EUR', currency_state='VERIFIED',
        currency_source='verified_evidence', value='134.00', count=134)]
    provider.interpret.assert_not_called()


def test_single_oversized_item_still_fails_at_one(build, monkeypatch):
    reader = build([1])
    original = reader._item
    def oversized(*args):
        return replace(original(*args), literal_name=FieldEvidence('X' * MAX_OUTPUT_BYTES))
    monkeypatch.setattr(reader, '_item', oversized)
    spy = Mock(wraps=reader._items_page)
    monkeypatch.setattr(reader, '_items_page', spy)
    with pytest.raises(EvidenceReadError, match='^output_limit_exceeded$'):
        reader.item_calculation_snapshot(START, END)
    assert [(call.args[2], call.args[3]) for call in spy.call_args_list] == [
        (50, 0), (25, 0), (12, 0), (6, 0), (3, 0), (1, 0)]


def test_later_offset_retry_preserves_already_collected_items(build, monkeypatch):
    reader = build([60], verified=False)
    original = reader._items_page
    calls = []
    def read(c, expense_id, limit, offset):
        calls.append((limit, offset))
        if offset == 25 and limit == 25:
            raise EvidenceReadError('output_limit_exceeded')
        return original(c, expense_id, limit, offset)
    monkeypatch.setattr(reader, '_items_page', read)
    pairs, _, _ = reader.item_calculation_snapshot(START, END)
    actual = [item.item_id for _, item in pairs]
    assert actual == ids(reader)
    assert len(actual) == len(set(actual)) == 60
    assert calls == [(50, 0), (25, 0), (25, 25), (12, 25), (12, 37), (12, 49)]


@pytest.mark.parametrize('code', ['evidence_unavailable', 'evidence_too_large_or_invalid',
                                 'output_limit_exceeded_extra'])
def test_other_errors_propagate_without_retry(build, monkeypatch, code):
    reader = build([1], verified=False)
    spy = Mock(side_effect=EvidenceReadError(code))
    monkeypatch.setattr(reader, '_items_page', spy)
    with pytest.raises(EvidenceReadError) as caught:
        reader.item_calculation_snapshot(START, END)
    assert str(caught.value) == code
    assert spy.call_count == 1


@pytest.mark.parametrize('counts', [[201], [200] * 10 + [1]])
def test_item_record_caps_still_fail_closed(build, counts):
    reader = build(counts, verified=False)
    with pytest.raises(EvidenceReadError, match='^calculation_record_limit_exceeded$'):
        reader.item_calculation_snapshot(START, END)
