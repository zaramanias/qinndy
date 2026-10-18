"""Backend-only currency foundation; synthetic disposable DBs, no providers."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
import sqlite3
import threading
from unittest.mock import patch

from fastapi.testclient import TestClient
import pytest

import api_app
import db
from account_currency import SUPPORTED_CURRENCIES
from api_auth import issue_api_token


EXPECTED_CURRENCIES = (
    'EUR', 'GBP', 'CHF', 'PLN', 'SEK', 'NOK', 'DKK', 'ISK', 'CZK', 'HUF',
    'RON', 'ALL', 'BAM', 'MKD', 'RSD', 'MDL', 'UAH', 'BYN', 'RUB', 'TRY',
    'GEL', 'AMD', 'AZN', 'USD',  # Existing USD support is retained.
)


def test_currency_whitelist_matches_beta_policy():
    assert set(SUPPORTED_CURRENCIES) == set(EXPECTED_CURRENCIES)
    assert len(SUPPORTED_CURRENCIES) == len(EXPECTED_CURRENCIES)


@pytest.fixture
def account_db(tmp_path, monkeypatch):
    path = tmp_path / 'account.sqlite'
    monkeypatch.setattr(db, 'DB_PATH', str(path))
    db.init_db()
    with closing(db.get_connection()) as conn, conn:
        conn.executemany('INSERT INTO users(id,username,email,name,password_hash) VALUES(?,?,?,?,?)', [
            (1, 'synthetic-a', 'a@example.test', 'Synthetic A', 'unused-hash'),
            (2, 'synthetic-b', 'b@example.test', 'Synthetic B', 'unused-hash')])
    return path


@pytest.fixture
def client(account_db):
    # No lifespan/startup workers: all core setup is isolated above.
    client = TestClient(api_app.app)
    yield client
    client.close()


def headers(uid=1):
    return {'Authorization': 'Bearer ' + issue_api_token(uid)['access_token']}


def saved_currency(uid=1):
    with closing(db.get_connection()) as conn:
        return tuple(conn.execute('SELECT primary_currency,currency_selected_at FROM users WHERE id=?', (uid,)).fetchone())


def test_additive_legacy_schema_preserves_rows_and_nulls(tmp_path, monkeypatch):
    path = tmp_path / 'legacy.sqlite'
    monkeypatch.setattr(db, 'DB_PATH', str(path))
    with sqlite3.connect(path) as conn:
        conn.executescript('''
            CREATE TABLE users(id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT UNIQUE NOT NULL,
                name TEXT NOT NULL, email TEXT, password_hash TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE expenses(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
                date TEXT NOT NULL, company TEXT NOT NULL, category TEXT NOT NULL, amount REAL NOT NULL,
                filename TEXT NOT NULL, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(user_id) REFERENCES users(id));
        ''')
        conn.execute("INSERT INTO users VALUES(1,'synthetic','Synthetic','old@example.test','unchanged-hash','2030-01-01')")
        conn.execute("INSERT INTO expenses VALUES(11,1,'2030-01-02','Invented Shop','groceries',12.25,'manual expense','2030-01-02')")
        old_user = conn.execute('SELECT * FROM users').fetchone()
        old_expense = conn.execute('SELECT * FROM expenses').fetchone()
    db.init_db()
    db.init_db()  # Idempotent startup must not select a currency or rewrite records.
    with closing(db.get_connection()) as conn:
        assert tuple(conn.execute('SELECT id,username,name,email,password_hash,created_at FROM users').fetchone()) == old_user
        assert tuple(conn.execute('SELECT id,user_id,date,company,category,amount,filename,created_at FROM expenses').fetchone()) == old_expense
        assert tuple(conn.execute('SELECT primary_currency,currency_selected_at FROM users').fetchone()) == (None, None)
        assert tuple(conn.execute('SELECT currency,currency_source FROM expenses').fetchone()) == (None, None)
        for table, columns in [('users', ('primary_currency', 'currency_selected_at')),
                               ('expenses', ('currency', 'currency_source'))]:
            info = {row['name']: row for row in conn.execute('PRAGMA table_info(' + table + ')')}
            for name in columns:
                assert info[name]['type'] == 'TEXT'
                assert info[name]['notnull'] == 0 and info[name]['dflt_value'] is None
        assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name='assistant_schema_migrations'").fetchone()
    assert db.get_user_by_id(1)['currency_selection_required'] is True
    assert db.get_user_by_id(1)['currency_change_allowed'] is False


@pytest.mark.parametrize('currency', EXPECTED_CURRENCIES)
def test_first_selection_me_and_same_value_retry(client, currency):
    auth = headers()
    before = client.get('/auth/me', headers=auth).json()
    assert before['primary_currency'] is None
    assert before['currency_selection_required'] is True
    assert before['currency_change_allowed'] is True
    response = client.put('/account/currency', json={'currency': currency}, headers=auth)
    assert response.status_code == 200
    result = response.json()
    assert result == {**before, 'primary_currency': currency, 'currency_selection_required': False}
    stored = saved_currency()
    assert stored[0] == currency
    assert datetime.fromisoformat(stored[1]).utcoffset() == timezone.utc.utcoffset(None)
    assert client.put('/account/currency', json={'currency': currency}, headers=auth).json() == result
    assert saved_currency() == stored  # Retry must not move selection time.
    assert client.get('/auth/me', headers=headers()).json() == result  # Another device/token.
    db.init_db()
    assert saved_currency() == stored


@pytest.mark.parametrize('body', [
    {'currency': 'AUD'}, {'currency': 'eur'}, {'currency': ' EUR '}, {'currency': ''},
    {'currency': None}, {'currency': 123}, {}, {'currency': 'EUR', 'user_id': 2},
])
def test_invalid_currency_rejected_without_writes(client, body):
    response = client.put('/account/currency', headers=headers(), json=body)
    assert response.status_code == 422
    assert saved_currency() == (None, None)


@pytest.mark.parametrize('currency', [code.lower() for code in EXPECTED_CURRENCIES] + [
    'BGN', 'BGL', 'DEM', 'FRF', 'BYR', 'TRL', 'ROL', 'ZZZ', 'ABC',
    'EURO', 'Eur', 'EUR\n', 'USD$', 'любая строка',
])
def test_lowercase_obsolete_unknown_and_arbitrary_codes_rejected(client, currency):
    response = client.put('/account/currency', headers=headers(), json={'currency': currency})
    assert response.status_code == 422
    assert saved_currency() == (None, None)


def test_change_allowed_before_expenses(client):
    auth = headers()
    assert client.put('/account/currency', headers=auth, json={'currency': 'EUR'}).status_code == 200
    response = client.put('/account/currency', headers=auth, json={'currency': 'USD'})
    assert response.status_code == 200
    assert response.json()['primary_currency'] == 'USD'
    assert response.json()['currency_change_allowed'] is True


def test_first_selection_with_legacy_expenses_then_conflict_and_retry(client):
    eid = db.add_expense(1, '2030-02-04', 'Synthetic Shop', 'groceries', 3, 'manual expense')
    auth = headers()
    before = client.get('/auth/me', headers=auth).json()
    assert before['currency_selection_required'] is True
    assert before['currency_change_allowed'] is False
    response = client.put('/account/currency', headers=auth, json={'currency': 'PLN'})
    assert response.status_code == 200
    assert response.json()['currency_selection_required'] is False
    assert response.json()['currency_change_allowed'] is False
    stored = saved_currency()
    response = client.put('/account/currency', headers=auth, json={'currency': 'EUR'})
    assert response.status_code == 409
    assert response.json() == {'detail': 'Currency cannot be changed while expenses exist'}
    assert saved_currency() == stored
    assert client.put('/account/currency', headers=auth, json={'currency': 'PLN'}).status_code == 200
    assert saved_currency() == stored
    # Later writes snapshot the account; the legacy row must stay unknown.
    db.add_expense(1, '2030-02-05', 'Another Synthetic Shop', 'home', 7, 'manual new')
    with closing(db.get_connection()) as conn:
        assert [tuple(r) for r in conn.execute('SELECT currency,currency_source FROM expenses ORDER BY id')] == [(None, None), ('PLN', 'ACCOUNT_PRIMARY')]
        assert conn.execute('SELECT amount FROM expenses WHERE id=?', (eid,)).fetchone()[0] == 3


def test_currency_cannot_be_selected_for_another_user(client):
    response = client.put('/account/currency?user_id=1', headers={**headers(2), 'X-User-Id': '1'}, json={'currency': 'GBP'})
    assert response.status_code == 200 and response.json()['id'] == 2
    assert saved_currency(1) == (None, None)
    assert saved_currency(2)[0] == 'GBP'
    for auth in ({}, {'Authorization': 'Bearer invalid'}):
        assert client.put('/account/currency', headers=auth, json={'currency': 'USD'}).status_code == 401
    assert saved_currency(1) == (None, None)


def test_currency_failure_is_safe_and_retryable(client):
    auth = headers()
    with patch.object(db, 'set_account_currency', side_effect=RuntimeError('PRIVATE_SCHEMA_PATH')):
        response = client.put('/account/currency', headers=auth, json={'currency': 'EUR'})
    assert response.status_code == 503
    assert response.json() == {'detail': 'Account settings temporarily unavailable'}
    assert response.headers['Retry-After'] == '5'
    assert 'PRIVATE_SCHEMA_PATH' not in response.text
    assert saved_currency() == (None, None)
    assert client.put('/account/currency', headers=auth, json={'currency': 'EUR'}).status_code == 200


def test_currency_change_serializes_with_expense_insert(account_db):
    assert db.set_account_currency(1, 'EUR')['primary_currency'] == 'EUR'
    connect = db.get_connection
    began = threading.Event()
    def traced_connection():
        conn = connect()
        conn.set_trace_callback(lambda sql: began.set() if sql == 'BEGIN IMMEDIATE' else None)
        return conn
    with ThreadPoolExecutor(max_workers=1) as executor:
        with closing(connect()) as writer, writer:
            writer.execute('BEGIN IMMEDIATE')
            writer.execute("INSERT INTO expenses(user_id,date,company,category,amount,filename) VALUES(1,'2030-02-04','Synthetic','home',3,'manual expense')")
            with patch.object(db, 'get_connection', side_effect=traced_connection):
                future = executor.submit(db.set_account_currency, 1, 'USD')
                assert began.wait(3), 'currency writer did not reach its write lock'
                writer.commit()
                with pytest.raises(db.AccountCurrencyConflictError):
                    future.result(timeout=5)
    assert saved_currency()[0] == 'EUR'


def test_missing_currency_requires_selection_before_money_create(client):
    response = client.post('/expenses', headers=headers(), json={
        'merchant': 'Synthetic', 'category': 'home', 'total': 4, 'date': '2030-02-04'})
    assert response.status_code == 403
    assert response.json()['detail']['code'] == 'CURRENCY_SELECTION_REQUIRED'
    assert saved_currency() == (None, None)
