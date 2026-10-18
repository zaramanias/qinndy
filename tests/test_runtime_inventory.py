"""Validate only allowlisted release files, not full repository/import fallback."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
MANIFEST=ROOT/'deployment/linux/runtime_manifest.txt'


def test_manifest_is_safe_and_complete():
    entries=MANIFEST.read_text().splitlines()
    assert entries==sorted(set(entries))
    for name in entries:
        p=Path(name)
        assert not p.is_absolute() and '..' not in p.parts
        assert (ROOT/p).is_file() and not (ROOT/p).is_symlink()
        assert not any(x in p.parts for x in ('mobile','tests','diagnostics','.venv','old','backups','storage','__pycache__'))
        assert p.name!='.env' and p.suffix not in ('.db','.log')
    assert 'web/src/styles/tokens.css' in entries
    assert 'assistant_foundation/schema.sql' in entries
    assert 'assistant_foundation/identity_schema.sql' in entries
    assert 'ocr_apple.py' not in entries and 'ocr_paddle.py' not in entries
    assert 'EnvironmentFile=/etc/qinndy/.env' in (ROOT/'deployment/linux/qinndy-api.service').read_text()
    assert 'httpx' not in (ROOT/'deployment/linux/requirements-runtime.txt').read_text()


def test_allowlisted_package_eager_lazy_resources_and_mobile_flow(tmp_path):
    package=tmp_path/'release';package.mkdir()
    for name in MANIFEST.read_text().splitlines():
        dst=package/name;dst.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(ROOT/name,dst)
    # Fresh interpreter cwd is package, no repository PYTHONPATH/.env/secrets.
    env={k:os.environ[k] for k in ('PATH','SYSTEMROOT') if k in os.environ}
    env.update(QINNDY_DATA_DIR=str(tmp_path/'data'),QINNDY_OCR_ENGINE='disabled',PYTHONDONTWRITEBYTECODE='1',QINNDY_ASSISTANT_ITEMS_ENABLED='1',QINNDY_PRODUCT_IDENTITY_ENABLED='1')
    (tmp_path/'data').mkdir()
    code=r'''
import importlib.abc,json,sys,sqlite3
class Reject(importlib.abc.MetaPathFinder):
    def find_spec(self,fullname,path=None,target=None):
        if fullname.split('.')[0] in ('streamlit','Vision','Cocoa','ocr_apple','ocr_paddle','paddleocr'):
            raise AssertionError('UI/native module attempted')
sys.meta_path.insert(0,Reject())
import api_app,db,api_admission
from assistant_foundation import migrations,identity_integration,product_query,query_vocabulary,semantic_publication
from reset_web_page import render_reset_page
from collections import namedtuple
from fastapi.testclient import TestClient
from api_auth import issue_api_token
with sqlite3.connect(':memory:') as c:
    c.execute('CREATE TABLE expenses(id INTEGER PRIMARY KEY,user_id INTEGER,date TEXT)')
    c.execute('PRAGMA foreign_keys=ON')
    migrations.migrate(c)
    assert migrations.ready(c)
assert identity_integration.authority() is not None
assert len(product_query.historical_authorities())==len(product_query.READ_PUBLICATIONS)
assert query_vocabulary._load(query_vocabulary.ROOT/query_vocabulary.EXPECTED_MANIFEST_HASH,query_vocabulary.EXPECTED_MANIFEST_HASH)
assert semantic_publication.read()
assert '__TOKENS__' not in render_reset_page('nonce')
api_admission.disk_usage=lambda p:namedtuple('usage','total used free')(100*1024**3,20*1024**3,80*1024**3)
import receipt_service
receipt_service.lookup_merchant=lambda *a,**k:(_ for _ in ()).throw(AssertionError('no provider'))
texts=['El Corte Inglés','01/oct/26','LIMPIADOR DE ALFOMBR 2 C 21,98','TOTAL COMPRA 21,98','EFECTIVO 51,98','CAMBIO 30,00']
ocr=dict(engine='apple-vision',platform='ios',raw_text=chr(10).join(texts),lines=[dict(order=i,text=t,confidence=.95,bounding_box=dict(x=.1,y=.9-i*.1,width=.8,height=.03),tokens=[]) for i,t in enumerate(texts)])
with TestClient(api_app.app) as client:
    with db.get_connection() as c:
        migrations.migrate(c)
        c.execute("INSERT INTO users(id,username,name,email,password_hash) VALUES(1,'test','Test','test@example.test',?)",(db.hash_password('password'),))
    db.set_account_currency(1, 'EUR')
    response=client.post('/auth/login',json={'email':'test@example.test','password':'password'})
    assert response.status_code==200
    headers={'Authorization':'Bearer '+response.json()['access_token']}
    assert client.get('/health').status_code==200
    assert client.get('/categories').status_code==200
    assert client.get('/auth/email/reset').status_code==200
    assert client.get('/auth/email/assets/qinndy-logo-primary.png').status_code==200
    assert client.get('/auth/email/assets/qinndy-logo-light.png').status_code==200
    prepared=client.post('/receipts/prepare-ocr',headers=headers,data={'ocr':json.dumps(ocr)},files={'file':('r.jpg',b'fake-jpeg','image/jpeg')})
    assert prepared.status_code==201,prepared.status_code
    body=prepared.json();pid=body['pending_receipt_id']
    assert body['analysis']['receipt']['category']=='home'
    confirmed=client.post('/receipts/pending/'+pid+'/confirm',headers=headers,json=body['analysis']['receipt'])
    assert confirmed.status_code==200
    expenses=client.get('/expenses',headers=headers).json();assert len(expenses)==1
    assert client.get('/expenses/'+str(expenses[0]['id'])+'/receipt',headers=headers).status_code==200
    from api_evidence_context import get_evidence_reader
    assert get_evidence_reader(1).get_receipt(expenses[0]['id']) is not None
    with db.get_connection() as c:
        assert c.execute('SELECT count(*) FROM assistant_receipt_sources').fetchone()[0]==1
    from assistant_foundation.intent_provider import ProviderFailure
    import api_expense_assistant,api_product_assistant
    def fake():raise ProviderFailure('no network')
    api_expense_assistant.create_provider=api_product_assistant.create_provider=fake
    assert client.post('/assistant/expenses',headers=headers,json={'message':'Сколько потратил за сентябрь 2026?'}).status_code==503
    assert client.post('/assistant/product',headers=headers,json={'message':'Сколько огурцов я купила?'}).status_code==503
    assert client.post('/auth/logout',headers=headers).status_code==200
    assert client.get('/auth/me',headers=headers).status_code==401
assert not any(x in sys.modules for x in ('streamlit','Vision','Cocoa','ocr_apple','ocr_paddle','paddleocr'))
print('allowlisted runtime smoke passed')
'''
    result=subprocess.run([sys.executable,'-c',code],cwd=package,env=env,capture_output=True,text=True,timeout=30)
    # Avoid revealing synthetic session/password/response bodies in failure output.
    assert result.returncode==0,result.stderr[-2000:]
    assert 'allowlisted runtime smoke passed' in result.stdout
