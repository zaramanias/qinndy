import json,copy
from unittest.mock import patch
import pytest
from assistant_foundation import identity_integration as integration
from assistant_foundation.verification import verify
from tests.synthetic_receipts import R,run

def source():
 from tests.synthetic_receipts import identity_receipt
 return identity_receipt()
def overlays(out):return [i['parsed']['product_identity_overlay'] for i in out['items'] if 'product_identity_overlay' in i['parsed']]
def test_real_writer_water_eggs_and_storage_unchanged():
 s,t=source();before,db1=run(s,t,False);after,db2=run(s,t)
 assert db1==db2 and {x['alias_id'] for x in overlays(after)}=={'water-still','eggs-large'}
 for b,a in zip(before['items'],after['items']):
  p=dict(a['parsed']);p.pop('product_identity_overlay',None);assert p==b['parsed']
@pytest.mark.parametrize('fault',['missing','corrupt','resolver','adapter','geometry'])
def test_failures_do_not_abort_writer(fault):
 s,t=source();before,db1=run(s,t,False)
 integration.authority.cache_clear()
 try:
  if fault in ['missing','corrupt']:
   with patch.object(integration,'_load',side_effect=FileNotFoundError() if fault=='missing' else ValueError('bad hash')):after,db2=run(s,t)
  elif fault=='resolver':
   with patch.object(integration,'post_verification_overlay',side_effect=RuntimeError('no sensitive output')):after,db2=run(s,t)
  elif fault=='adapter':
   with patch.object(integration,'occurrence',side_effect=RuntimeError('bad structure')):after,db2=run(s,t)
  else:
   s.pop('geometry');before,db1=run(s,t,False);after,db2=run(s,t)
  assert not overlays(after) and db1==db2 and before==after
 finally:integration.authority.cache_clear()
def test_unverified_exact_strings_stay_unmatched():
 s,t=source()
 def unverified(*a,**kw):
  p=verify(*a,**kw);p['verification']['name']['status']='extracted';return p
 with patch('assistant_foundation.verification.verify',side_effect=unverified):out,_=run(s,t)
 assert not overlays(out)
@pytest.mark.parametrize('old,new',[('1 AGUA SIN GAS FRIO','AGUA BEZOYA 8L.'),('1 AGUA SIN GAS FRIO','LECHE ENTERA'),('1 AGUA SIN GAS FRIO','1 AGUA SIN GAS FRIO.'),('1 12 HUEVOS GRANDES-L','12 HUEVOS GRANDES-L')])
def test_writer_name_negative(old,new):
 s,t=source();s=json.loads(json.dumps(s,ensure_ascii=False).replace(old,new));out,_=run(s,t)
 assert all(x['occurrence_evidence']['literal_name']!=new for x in overlays(out))
def test_structural_detail_not_sent_to_adapter():
 s,t=source();seen=[];original=integration.after_verification
 def spy(item,*a,**kw):seen.append(item.kind);return original(item,*a,**kw)
 with patch.object(integration,'after_verification',side_effect=spy):run(s,t)
 assert seen and set(seen)=={'product'}

def test_db_add_expense_reaches_real_writer_overlay(tmp_path,monkeypatch):
 import db
 monkeypatch.setenv("QINNDY_ASSISTANT_ITEMS_ENABLED", "1")
 monkeypatch.setattr(db,'DB_PATH',str(tmp_path/'fixture.sqlite'))
 db.init_db()
 with db.get_connection() as c:
  c.execute("INSERT INTO users(id,username,name,password_hash) VALUES(3,'fixture','Fixture','x')")
  c.commit()
  from assistant_foundation.migrations import migrate
  migrate(c)
 observed=[];original=integration.after_verification
 def spy(*a,**kw):
  out=original(*a,**kw)
  if 'product_identity_overlay' in out:observed.append(out['product_identity_overlay']['alias_id'])
  return out
 s,t=source()
 with patch.object(integration,'after_verification',side_effect=spy):eid=db.add_expense(3,'2026-09-28','Fixture','groceries',t,'fixture.jpg',item_source=s)
 assert set(observed)=={'water-still','eggs-large'}
 with db.get_connection() as c:
  assert c.execute('SELECT COUNT(*) FROM expenses WHERE id=?',(eid,)).fetchone()[0]==1
  assert c.execute('SELECT COUNT(*) FROM assistant_receipt_items WHERE product_id IS NOT NULL').fetchone()[0]==0
  assert 'product_identity_overlay' not in c.execute('SELECT result_json FROM assistant_parse_runs').fetchone()[0]


@pytest.fixture(autouse=True)
def historical_publication_pin(monkeypatch):
    # These regressions describe the accepted two-alias Stage7-7/8B baseline.
    monkeypatch.setattr(integration, 'EXPECTED_MANIFEST_HASH', '6d520da7e36317fd0ba2badca807ca261dda492641720983e0bcc5d65f0d6333')
    integration.authority.cache_clear()
    yield
    integration.authority.cache_clear()
