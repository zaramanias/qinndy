import json,inspect
from typing import Annotated
from unittest.mock import patch
import pytest
from fastapi import FastAPI,Depends
from fastapi.testclient import TestClient
from assistant_foundation.product_query import ConceptRef
from assistant_foundation.product_query_service import ProductQueryService,MAX_LIMIT
from api_product_query_context import get_product_query_service
from tests.test_stage8_1_product_query import database,seed,REF


def service(path,user=3):return ProductQueryService._from_authenticated_user(user,path)

def test_summary_history_unknown_and_codes(database):
 seed(database,semantics=False)
 s=service(database);r=s.product_summary(REF);assert r.ok
 x=r.to_dict();json.dumps(x);x=x['result']
 assert x['occurrence_count']==x['receipts_count']==1 and x['verified_spend_by_currency']=={'EUR':'0.99'}
 assert x['purchase_units']['known_value'] is None and 'PURCHASE_UNITS_UNKNOWN' in x['warnings']
 assert x['coverage']['identity_coverage_status']=='PARTIAL' and not x['claims']['complete_lifetime_claim_allowed']
 h=s.product_history(REF).result;assert h['occurrences'][0]['original_name']=='PEPINO HOLANDES'
 assert 'provenance' not in h['occurrences'][0]
 assert 'occurrences' not in r.result


def test_currency_dates_pagination_summary_independent(database):
 seed(database,1,amount='0.10',day='2026-10-01');seed(database,2,amount='0.20',day='2026-10-02');seed(database,3,amount='1.00',currency='USD',day='2026-10-03')
 s=service(database);summary=s.product_summary(REF).result
 assert summary['verified_spend_by_currency']=={'EUR':'0.30','USD':'1.00'}
 h=s.product_history(REF,limit=1).result;assert h['occurrences'][0]['expense_id']==3 and h['pagination']['next_offset']==1
 h2=s.product_history(REF,limit=1,offset=1).result;assert h2['occurrences'][0]['expense_id']==2
 assert s.product_summary(REF).result==summary
 assert s.product_history(REF,date_from='2026-10-01',date_to='2026-10-02').result['total_matched_occurrences']==1


@pytest.mark.parametrize('limit,offset',[(0,0),(101,0),(True,0),(1,-1),(1,10001),(1,False),('1',0)])
def test_pagination_bounds(database,limit,offset):
 r=service(database).product_history(REF,limit=limit,offset=offset);assert not r.ok and r.error.code=='invalid_pagination'


def test_auth_dependency_client_cannot_select_user(database,monkeypatch):
 seed(database,user=3)
 import api_auth,db
 monkeypatch.setattr(db,'DB_PATH',str(database))
 monkeypatch.setattr(api_auth,'resolve_api_token',lambda t:{'tokenA':3,'tokenB':4}.get(t))
 app=FastAPI()
 @app.get('/fixture-only')
 def route(s:Annotated[ProductQueryService,Depends(get_product_query_service)]):return s.product_summary(REF).to_dict()
 with TestClient(app) as client:
  assert client.get('/fixture-only').status_code==401
  assert client.get('/fixture-only',headers={'Authorization':'Bearer tokenA'},params={'user_id':4,'db_path':'elsewhere'}).json()['result']['occurrence_count']==1
  assert client.get('/fixture-only',headers={'Authorization':'Bearer tokenB'},params={'user_id':3}).json()['result']['occurrence_count']==0
 assert 'user_id' not in inspect.signature(ProductQueryService.product_summary).parameters
 assert 'db_path' not in inspect.signature(ProductQueryService.product_history).parameters


def test_missing_scope_and_no_payload_scope(database):
 r=ProductQueryService({'user_id':3},database).product_summary(REF)
 assert r.error.code=='unauthorized_scope'
 with pytest.raises(TypeError):service(database).product_summary(REF,user_id=4)


@pytest.mark.parametrize('ref,code',[("огурцы",'invalid_concept'),(ConceptRef(REF.namespace,'future-v99','cucumber'),'unsupported_publication'),(ConceptRef(REF.namespace,REF.version,'made_up'),'invalid_concept')])
def test_invalid_concept(database,ref,code):assert service(database).product_summary(ref).error.code==code


def test_safe_errors_logs(database,caplog):
 s=service(database)
 assert s.product_summary(REF,date_from='2026-02-30').error.code=='invalid_date_range'
 with patch('assistant_foundation.product_query_service.reader.product_query',side_effect=RuntimeError('SQL SECRET /db/path RAW')):
  r=s.product_summary(REF);assert r.error.code=='internal_integrity_failure';assert 'SECRET' not in json.dumps(r.to_dict())+caplog.text
 missing=service(database.parent/'absent.sqlite').product_summary(REF)
 assert missing.error.code=='query_unavailable'
 seed(database)
 import logging
 with caplog.at_level(logging.INFO):s.product_summary(REF)
 assert 'PEPINO' not in caplog.text and str(database) not in caplog.text


def test_zero_history_old_versions_readonly(database,monkeypatch):
 seed(database,version='stage7a-exact-v1',name='1 AGUA SIN GAS FRIO')
 import assistant_foundation.identity_integration as integration
 monkeypatch.setattr(integration,'EXPECTED_MANIFEST_HASH','future-write-pin')
 old=ConceptRef(REF.namespace,'stage7a-exact-v1','water');s=service(database);before=database.read_bytes()
 assert s.product_summary(old).result['occurrence_count']==1
 z=s.product_summary(REF).result
 assert z['occurrence_count']==0 and z['verified_spend_by_currency']=={} and 'ZERO_CONFIRMED_MATCHES' in z['warnings']
 assert s.product_history(REF).result['occurrences']==[]
 assert before==database.read_bytes()
