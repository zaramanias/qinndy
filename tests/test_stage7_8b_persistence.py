import json
import sqlite3
from unittest.mock import patch
import pytest
from assistant_foundation import migrations as m, writer, identity_integration as integration
from tests.test_stage7_7_integration import source


def fresh():
    c = sqlite3.connect(':memory:')
    c.execute('PRAGMA foreign_keys=ON')
    c.execute('CREATE TABLE expenses(id INTEGER PRIMARY KEY,user_id INTEGER,date TEXT,amount REAL)')
    c.execute("INSERT INTO expenses VALUES(1,3,'2026-09-28',30)")
    c.commit()
    return c


def installed(monkeypatch):
    c=fresh();m.migrate(c)
    monkeypatch.setenv('QINNDY_ASSISTANT_ITEMS_ENABLED','1')
    monkeypatch.setenv('QINNDY_PRODUCT_IDENTITY_ENABLED','1')
    return c


def test_migration_idempotent_activation(monkeypatch):
    monkeypatch.delenv("QINNDY_ASSISTANT_ITEMS_ENABLED", raising=False)
    c=fresh(); assert not writer.enabled(c)
    assert m.migrate(c)['applied']; before=list(c.iterdump())
    assert not m.migrate(c)['applied']; assert before==list(c.iterdump())
    assert m.ready(c) and not writer.enabled(c)
    monkeypatch.setenv('QINNDY_ASSISTANT_ITEMS_ENABLED','1')
    assert writer.enabled(c)
    assert c.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
    assert not c.execute('PRAGMA foreign_key_check').fetchall()


@pytest.mark.parametrize('fault',['partial','checksum','fingerprint','column','fk','midway'])
def test_failed_migration_unchanged(fault):
    c=fresh()
    if fault=='partial':c.execute('CREATE TABLE assistant_receipt_sources(x)')
    if fault in ('checksum','fingerprint','column'):
        m.migrate(c)
        if fault=='column':c.execute('ALTER TABLE assistant_receipt_items ADD COLUMN unexpected TEXT')
        else:c.execute('UPDATE assistant_schema_migrations SET '+('checksum' if fault=='checksum' else 'schema_fingerprint')+"='bad'")
        c.commit()
    if fault=='fk':c.execute('PRAGMA foreign_keys=OFF')
    before=list(c.iterdump())
    with pytest.raises((ValueError,sqlite3.DatabaseError)):
        if fault=='midway':
            with patch.object(m,'expected_fingerprint',return_value='wrong'):m.migrate(c)
        else:m.migrate(c)
    assert before==list(c.iterdump())
    assert not m.ready(c)


def test_persist_reprocess_and_no_sql_concept(monkeypatch):
    c=installed(monkeypatch);s,t=source();writer.save(c,3,1,s,t)
    assert {r[0] for r in c.execute('SELECT concept_id FROM occurrence_concept_identity')}=={'water','eggs'}
    assert not c.execute('SELECT * FROM assistant_receipt_items WHERE product_id IS NOT NULL').fetchall()
    count=c.execute('SELECT count(*) FROM assistant_parse_runs').fetchone()[0]
    writer.save(c,3,1,s,t)
    assert c.execute('SELECT count(*) FROM assistant_parse_runs').fetchone()[0]==count
    # Reprocess with authority unavailable must remove old assertions even if SQLite reuses IDs.
    with patch.object(integration,'authority',return_value=None):writer.reprocess(c,3,1)
    assert not c.execute('SELECT * FROM occurrence_concept_identity').fetchall()
    assert c.execute('SELECT count(*) FROM assistant_receipt_items').fetchone()[0]>0


@pytest.mark.parametrize('fault',['missing','corrupt'])
def test_authority_unavailable_keeps_items(monkeypatch,fault):
    c=installed(monkeypatch);s,t=source();integration.authority.cache_clear()
    try:
        with patch.object(integration,'_load',side_effect=FileNotFoundError() if fault=='missing' else ValueError('hash')):
            writer.save(c,3,1,s,t)
        assert c.execute('SELECT count(*) FROM assistant_receipt_items').fetchone()[0]>0
        assert not c.execute('SELECT * FROM occurrence_concept_identity').fetchall()
    finally:integration.authority.cache_clear()


def test_identity_conflict_rolls_back_whole_receipt(monkeypatch):
    c=installed(monkeypatch);s,t=source();before=list(c.iterdump())
    with patch('assistant_foundation.identity_persistence.persist',side_effect=ValueError('identity_conflict')):
        with pytest.raises(ValueError):writer.save(c,3,1,s,t)
    assert list(c.iterdump())==before


def test_sql_alias_is_not_authority(monkeypatch):
    c=installed(monkeypatch);s,t=source()
    from assistant_foundation.service import alias_key
    c.execute("INSERT INTO assistant_products VALUES(7,'water')")
    c.execute('INSERT INTO assistant_product_aliases VALUES(?,?,?,?)',(alias_key('1 AGUA SIN GAS FRIO'),7,'es','reviewed'))
    writer.save(c,3,1,s,t)
    assert [r[0] for r in c.execute('SELECT concept_id FROM occurrence_concept_identity')]==['eggs']
    with pytest.raises(sqlite3.IntegrityError):
        c.execute("UPDATE assistant_receipt_items SET product_id='registry_concept:stage7a:v1:water'")


def test_assertion_duplicate_conflict_and_immutable(monkeypatch):
    c=installed(monkeypatch);s,t=source();writer.save(c,3,1,s,t)
    from assistant_foundation.identity_persistence import persist
    from assistant_foundation.literal_identity import digest,encode
    row=c.execute('SELECT item_id,evidence_json FROM occurrence_concept_identity LIMIT 1').fetchone()
    ev=json.loads(row[1]);p=json.loads(c.execute('SELECT parsed_json FROM assistant_item_quantities WHERE item_id=?',(row[0],)).fetchone()[0])
    obs=next(o for o in s['geometry']['observations'] if o['source_index']==ev['source_index'])
    occ={**ev,'kind':'product','evidence_kind':'literal_name','name_verification':p['verification']['name'],'native_text':obs['raw_text']}
    assert persist(c,3,row[0],occ,integration.authority()) is False
    with pytest.raises(ValueError):persist(c,9,row[0],occ,integration.authority())
    occ['occurrence_ref']='different'
    with pytest.raises(ValueError,match='identity_conflict'):persist(c,3,row[0],occ,integration.authority())
    with pytest.raises(sqlite3.IntegrityError):c.execute("UPDATE occurrence_concept_identity SET concept_id='milk'")


def test_production_bundle_not_diagnostics():
    assert integration._load().entries
    import inspect
    assert 'diagnostics/' not in inspect.getsource(integration._load)


def test_reprocessing_failure_restores_prior_assertions(monkeypatch):
    c=installed(monkeypatch);s,t=source();writer.save(c,3,1,s,t);c.commit()
    before=list(c.iterdump())
    with patch('assistant_foundation.identity_persistence.persist',side_effect=ValueError('identity_conflict')):
        with pytest.raises(ValueError):writer.reprocess(c,3,1)
    assert before==list(c.iterdump())


def test_expense_transaction_rollback(tmp_path,monkeypatch):
    import db
    monkeypatch.setattr(db,'DB_PATH',str(tmp_path/'copy.sqlite'))
    monkeypatch.setenv('QINNDY_ASSISTANT_ITEMS_ENABLED','1')
    monkeypatch.setenv('QINNDY_PRODUCT_IDENTITY_ENABLED','1')
    db.init_db()
    with db.get_connection() as c:
        c.execute("INSERT INTO users(id,username,name,password_hash) VALUES(3,'fixture','Fixture','x')")
        c.commit();m.migrate(c)
    s,t=source()
    with patch('assistant_foundation.identity_persistence.persist',side_effect=ValueError('identity_conflict')):
        with pytest.raises(ValueError):db.add_expense(3,'2026-09-28','Fixture','groceries',t,'fixture.jpg',item_source=s)
    with db.get_connection() as c:
        for table in ('expenses','assistant_receipt_items','assistant_receipt_sources','assistant_parse_runs','occurrence_concept_identity'):
            assert c.execute('SELECT count(*) FROM '+table).fetchone()[0]==0


def test_identity_opt_in_independent(monkeypatch):
    c=installed(monkeypatch);monkeypatch.delenv('QINNDY_PRODUCT_IDENTITY_ENABLED')
    s,t=source();writer.save(c,3,1,s,t)
    assert c.execute('SELECT count(*) FROM assistant_receipt_items').fetchone()[0]>0
    assert not c.execute('SELECT * FROM occurrence_concept_identity').fetchall()


def test_bare_schema_does_not_enable_writer(monkeypatch):
    c=fresh();c.executescript((m.ROOT/'schema.sql').read_text())
    monkeypatch.setenv('QINNDY_ASSISTANT_ITEMS_ENABLED','1')
    assert not writer.enabled(c)


def test_private_bundle_real_missing_corrupt(tmp_path,monkeypatch):
    root=tmp_path/'identity_authority'/integration.EXPECTED_MANIFEST_HASH
    root.mkdir(parents=True)
    monkeypatch.setattr('assistant_foundation.semantic_publication.ROOT',tmp_path/'public-authority')
    integration.authority.cache_clear()
    assert integration.authority() is None
    (root/'manifest.json').write_text('{}')
    integration.authority.cache_clear()
    assert integration.authority() is None
    integration.authority.cache_clear()


@pytest.fixture(autouse=True)
def historical_publication_pin(monkeypatch):
    # These regressions describe the accepted two-alias Stage7-7/8B baseline.
    monkeypatch.setattr(integration, 'EXPECTED_MANIFEST_HASH', '6d520da7e36317fd0ba2badca807ca261dda492641720983e0bcc5d65f0d6333')
    integration.authority.cache_clear()
    yield
    integration.authority.cache_clear()
