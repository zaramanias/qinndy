import json,sqlite3
from pathlib import Path
from decimal import Decimal
import pytest
from assistant_foundation import migrations
from assistant_foundation.product_query import ConceptRef,product_query,historical_authorities
from assistant_foundation.literal_identity import encode,digest,resolve

REF=ConceptRef('registry_concept:stage7a','stage7a-exact-v2','cucumber')
@pytest.fixture
def database(tmp_path):
 p=tmp_path/'fixture.sqlite';c=sqlite3.connect(p);c.execute('PRAGMA foreign_keys=ON')
 c.execute('CREATE TABLE expenses(id INTEGER PRIMARY KEY,user_id INTEGER,date TEXT,company TEXT,amount REAL)');migrations.migrate(c);c.close();return p


def seed(path,eid=1,user=3,day='2026-10-03',amount='0.99',currency='EUR',qty='1',semantics=True,spend=True,version='stage7a-exact-v2',name='PEPINO HOLANDES'):
 c=sqlite3.connect(path);c.execute('PRAGMA foreign_keys=ON')
 c.execute('INSERT INTO expenses VALUES(?,?,?,?,?)',(eid,user,day,'Fixture',999))
 raw='1 '+name+' '+str(amount)
 source={'lines':[raw],'geometry':{'coordinates':'normalized-bottom-left','warnings':[],'line_sources':[[0]],'observations':[{'source_index':0,'raw_text':raw}]}}
 src=json.dumps(source);sh=digest(src.encode());c.execute('INSERT INTO assistant_receipt_sources(expense_id,source_json,source_hash) VALUES(?,?,?)',(eid,src,sh))
 cur=c.execute("INSERT INTO assistant_receipt_items(expense_id,ordinal,raw_text,original_name,source_lines_json,extractor_version) VALUES(?,0,?,?, '[0]', 'fixture')",(eid,raw,name));iid=cur.lastrowid
 v={'name':{'status':'verified','value':name},'line_total':{'status':'verified' if spend else 'unknown','value':amount},'currency':{'status':'verified','value':currency},'purchase_quantity':{'status':'verified','value':qty}}
 if semantics:v['quantity_semantics']={'status':'verified','value':'purchase_line_units'}
 p={'verification':v,'eligibility':{'spend':spend,'purchased_units':True},'purchase_unit':'pcs'}
 c.execute('INSERT INTO assistant_item_quantities VALUES(?,?,?)',(iid,'fixture',json.dumps(p)))
 auth=next(a for a in historical_authorities().values() if a.version==version)
 evidence={'kind':'product','evidence_kind':'literal_name','literal_name':name,'name_verification':v['name'],'native_text':raw,'span':[2,2+len(name)],'source_index':0,'source_hash':sh,'occurrence_ref':f'expense:{eid}:item:0'}
 match=resolve(evidence,auth);assert match['status']=='MATCH'
 c.execute('''INSERT INTO occurrence_concept_identity(item_id,identity_kind,namespace,registry_version,concept_id,identity_ref,alias_id,normalization_source,status,authority_manifest_hash,registry_hash,review_hash,decision_id,source_hash,evidence_json,verification_hash)
 VALUES(?, 'concept','registry_concept:stage7a',?,?,?,?, 'alias_match','confirmed',?,?,?,?,?,?,?)''',
 (iid,version,match['concept_id'],match['identity'],match['alias_id'],auth.manifest_hash,auth.registry_hash,auth.review_hash,match['authority']['decision_id'],sh,encode(match['occurrence_evidence']).decode(),digest(encode(p))))
 c.execute('INSERT INTO assistant_receipt_coverage VALUES(?,?,?,?)',(eid,'partial',sh,'fixture'));c.commit();c.close();return iid


def query(p,**kw):return product_query(p,user_id=kw.pop('user_id',3),concept_ref=kw.pop('concept_ref',REF),**kw)

def test_occurrence_not_purchase_units_and_money(database):
 seed(database,qty='4');r=query(database)
 assert r['occurrence_count']==1 and r['purchase_units']['known_value']=='4'
 assert r['verified_spend_by_currency']=={'EUR':'0.99'}
 assert all(v['value'] is None for v in r['unsupported_dimensions'].values())


def test_decimal_multicurrency_and_latest_history(database):
 seed(database,1,amount='0.10',day='2026-10-01');seed(database,2,amount='0.20',day='2026-10-03');seed(database,3,amount='1.00',currency='USD',day='2026-10-03')
 r=query(database);assert r['verified_spend_by_currency']=={'EUR':'0.30','USD':'1.00'};assert r['latest_purchase']['expense_id']==3
 assert r==query(database)
 r=query(database,date_from='2026-10-01',date_to='2026-10-03');assert r['occurrence_count']==1


def test_cross_user_zero_partial(database):
 seed(database,user=3);r=query(database,user_id=4)
 assert r['occurrence_count']==0 and r['verified_spend_by_currency']=={} and r['latest_purchase'] is None
 assert r['coverage']['identity_coverage_status']=='UNKNOWN'
 r=query(database,concept_ref=ConceptRef(REF.namespace,REF.version,'milk'))
 assert r['occurrence_count']==0 and r['coverage']['identity_coverage_status']=='PARTIAL'
 assert not r['coverage']['product_identification_complete']


def test_no_semantics_no_units_and_partial_spend(database):
 seed(database,1,semantics=False);seed(database,2,spend=False)
 r=query(database);assert r['occurrence_count']==2 and r['purchase_units']['known_value']=='1'
 assert r['purchase_units']['coverage']['status']=='PARTIAL'
 assert r['spend_coverage']['status']=='PARTIAL' and r['verified_spend_by_currency']=={'EUR':'0.99'}


@pytest.mark.parametrize('fault',['parsed','source_missing','decision','sidecar_missing'])
def test_stale_missing_identity_fail_closed(database,fault):
 iid=seed(database);c=sqlite3.connect(database)
 if fault=='parsed':c.execute("UPDATE assistant_item_quantities SET parsed_json='{}'")
 if fault=='source_missing':c.execute('DELETE FROM assistant_receipt_sources')
 if fault=='decision':
  c.execute('DROP TRIGGER identity_no_update');c.execute("UPDATE occurrence_concept_identity SET decision_id='invented'")
 if fault=='sidecar_missing':c.execute('DELETE FROM occurrence_concept_identity')
 c.commit();c.close();assert query(database)['occurrence_count']==0


@pytest.mark.parametrize('amount',[0.99,'NaN','1e9','-1.00',None])
def test_invalid_financial_keeps_identity_occurrence(database,amount):
 seed(database,amount=amount);r=query(database);assert r['occurrence_count']==1 and r['verified_spend_by_currency']=={}
 assert r['spend_coverage']['status']=='UNKNOWN'


def test_old_publication_survives_active_write_upgrade(database,monkeypatch):
 seed(database,version='stage7a-exact-v1',name='1 AGUA SIN GAS FRIO')
 import assistant_foundation.identity_integration as i
 monkeypatch.setattr(i,'EXPECTED_MANIFEST_HASH','future-write-pin')
 r=query(database,concept_ref=ConceptRef(REF.namespace,'stage7a-exact-v1','water'));assert r['occurrence_count']==1
 assert query(database,concept_ref=ConceptRef(REF.namespace,'stage7a-exact-v2','water'))['occurrence_count']==0


def test_no_legacy_name_authority_or_float_sum(database):
 seed(database);c=sqlite3.connect(database);c.execute('DELETE FROM occurrence_concept_identity');c.execute("UPDATE assistant_receipt_items SET normalized_name='cucumber',reliable=1");c.commit();c.close()
 assert query(database)['occurrence_count']==0


def test_validation_and_no_mutation(database):
 seed(database);before=Path(database).read_bytes()
 for kwargs in ({'user_id':0},{'concept_ref':'cucumber'},{'date_from':'2026-11-01','date_to':'2026-10-01'},{'date_to':'2026-02-30'}):
  with pytest.raises((TypeError,ValueError)):query(database,**kwargs)
 with pytest.raises(ValueError):ConceptRef('sql_product','1','cucumber')
 assert query(database)['occurrence_count']==1
 assert before==Path(database).read_bytes()
