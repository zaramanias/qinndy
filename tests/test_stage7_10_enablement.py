import sqlite3
from unittest.mock import patch
from assistant_foundation import migrations,identity_integration as integration,writer
from assistant_foundation.operational import status
from tests.test_stage7_7_integration import source
from assistant_foundation.semantic_publication import PIN as NEW

def database():
 c=sqlite3.connect(':memory:');c.execute('PRAGMA foreign_keys=ON')
 c.execute('CREATE TABLE expenses(id INTEGER PRIMARY KEY,user_id INTEGER,date TEXT,amount REAL)');migrations.migrate(c)
 return c

def test_flags_readiness_no_startup_backfill(monkeypatch):
 c=database();integration.authority.cache_clear()
 monkeypatch.delenv('QINNDY_ASSISTANT_ITEMS_ENABLED',raising=False);monkeypatch.delenv('QINNDY_PRODUCT_IDENTITY_ENABLED',raising=False)
 assert status(c)['loaded_authority_hash']==NEW
 assert not status(c)['writer_enabled']
 monkeypatch.setenv('QINNDY_ASSISTANT_ITEMS_ENABLED','1');assert status(c)['writer_enabled'] and not status(c)['identity_persistence_enabled']
 monkeypatch.setenv('QINNDY_PRODUCT_IDENTITY_ENABLED','1');assert status(c)['identity_persistence_enabled']
 for t in ['assistant_receipt_sources','assistant_receipt_items','occurrence_concept_identity']:assert c.execute('SELECT count(*) FROM '+t).fetchone()[0]==0

def test_new_receipt_real_evidence_new_pin_concept_only(monkeypatch):
 c=database();monkeypatch.setenv('QINNDY_ASSISTANT_ITEMS_ENABLED','1');monkeypatch.setenv('QINNDY_PRODUCT_IDENTITY_ENABLED','1')
 c.execute("INSERT INTO expenses VALUES(1,3,'2026-09-28',82.17)");s,t=source();writer.save(c,3,1,s,t)
 identities=c.execute('SELECT concept_id,registry_version FROM occurrence_concept_identity').fetchall()
 assert {'water','eggs'} <= {x[0] for x in identities}
 assert all(x[1]=='stage7a-exact-v2' for x in identities)
 assert c.execute('SELECT count(*) FROM assistant_receipt_items').fetchone()[0]>=len(identities)
 assert not c.execute('SELECT 1 FROM assistant_receipt_items WHERE product_id IS NOT NULL').fetchall()


def test_unavailable_authority_and_safe_failure_log(monkeypatch,caplog):
 c=database();monkeypatch.setenv('QINNDY_ASSISTANT_ITEMS_ENABLED','1');monkeypatch.setenv('QINNDY_PRODUCT_IDENTITY_ENABLED','1');s,t=source()
 c.execute("INSERT INTO expenses VALUES(1,3,'2026-09-28',82.17)")
 with patch.object(integration,'authority',return_value=None):
  assert not status(c)['identity_persistence_enabled'];writer.save(c,3,1,s,t)
 assert not c.execute('SELECT * FROM occurrence_concept_identity').fetchall()
 import pytest
 with patch('assistant_foundation.identity_persistence.persist',side_effect=ValueError('sensitive text must not log')):
  with pytest.raises(ValueError):writer.reprocess(c,3,1)
 assert 'persistence_failed' in caplog.text and 'sensitive text' not in caplog.text
