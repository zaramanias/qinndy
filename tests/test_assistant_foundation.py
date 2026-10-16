import sqlite3
from decimal import Decimal
from pathlib import Path

import pytest
from assistant_foundation.service import AssistantReader, alias_key


@pytest.fixture
def sample(tmp_path):
    path = tmp_path / 'test.db'
    with sqlite3.connect(path) as c:
        c.executescript('''CREATE TABLE expenses(id INTEGER PRIMARY KEY,user_id INTEGER,date TEXT,
            company TEXT,category TEXT,amount REAL);
            INSERT INTO expenses VALUES(1,1,'2026-09-01','Mercadona','groceries',10.1),
            (2,1,'2026-09-02','Mercadona','groceries',-0.1),
            (3,2,'2026-09-01','Private','groceries',999),
            (4,1,'2026-10-01','Shop','home',5);''')
    return path


def migrate(path):
    with sqlite3.connect(path) as c:
        c.executescript(Path('assistant_foundation/schema.sql').read_text())


def test_legacy_read_only_without_migration(sample):
    before = sample.read_bytes()
    r = AssistantReader(sample, 1)
    s = r.statistics('2026-09-01','2026-10-01')
    assert s['total'] == Decimal('10.0') and s['count'] == 2
    assert s['average'] == 5
    assert r.products('milk','2026-09-01','2026-10-01')['status'] == 'not_available'
    assert sample.read_bytes() == before


def test_filters_and_boundaries(sample):
    r = AssistantReader(sample, 1)
    assert len(r.expenses('2026-09-01','2026-10-01',merchant='MERCADONA')) == 2
    assert not r.expenses('2026-09-01','2026-10-01',search="' OR 1=1 --")
    assert not r.expenses('2026-09-01','2026-10-01',category='home')
    assert r.compare_periods(('2026-08-01','2026-09-01'),('2026-09-01','2026-10-01'))['percent'] is None
    with pytest.raises(ValueError):
        r.statistics('2026-10-01','2026-09-01')


def test_schema_repeatable_and_items_scoped(sample):
    migrate(sample)
    migrate(sample)
    with sqlite3.connect(sample) as c:
        c.execute("INSERT INTO assistant_products VALUES(1,'milk')")
        for alias in ('leche','llet','milk','молоко'):
            c.execute('INSERT INTO assistant_product_aliases VALUES(?,1,NULL,?)',(alias,'human'))
        for expense, amount in ((1,'2.50'),(3,'999')):
            c.execute('''INSERT INTO assistant_receipt_items
                (expense_id,ordinal,raw_text,product_id,quantity,quantity_unit,net_amount,currency,
                 reliable,extractor_version) VALUES(?,0,'LECHE SEMIDESNATADA 1L',1,'1','piece',?,'EUR',1,'test')''',
                (expense,amount))
    r = AssistantReader(sample,1)
    s = r.product_summary('молоко','2026-09-01','2026-10-01')
    assert s['status'] == 'partial'
    assert len(s['items']) == 1
    assert s['groups'][(1,'EUR','piece')]['quantity'] == 1
    assert s['groups'][(1,'EUR','piece')]['net_amount'] == Decimal('2.50')
    assert s['items'][0]['raw_text'] == 'LECHE SEMIDESNATADA 1L'
    assert not r.price_history('milk','2026-09-01','2026-10-01')['items']
    assert r.receipts_containing('milk','2026-09-01','2026-10-01')['expense_ids'] == [1]
    with pytest.raises(sqlite3.OperationalError):
        r._read('DELETE FROM expenses')


def test_invalid_identity():
    for value in (None,0,-1,True,'1'):
        with pytest.raises(ValueError):
            AssistantReader('unused',value)
    assert alias_key('  MILK  ') == 'milk'
