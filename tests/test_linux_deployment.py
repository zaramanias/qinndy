"""Deployment boundary checks; platform simulation is not an actual Linux smoke."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import sqlite3


def test_external_runtime_and_no_native_imports(tmp_path):
    env = dict(os.environ, QINNDY_DATA_DIR=str(tmp_path), QINNDY_OCR_ENGINE='disabled')
    code = '''
import sys
import importlib.abc
class RejectNative(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in ('Vision', 'Cocoa', 'ocr_apple', 'ocr_paddle', 'streamlit'):
            raise AssertionError('Native/UI import attempted')
sys.meta_path.insert(0, RejectNative())
import api_app, db, merchant_search, merchant_memory, receipt_service
from runtime_paths import receipt_storage_root
from api_evidence_context import get_evidence_reader
from pathlib import Path
assert Path(db.DB_PATH).parent == Path(__import__('os').environ['QINNDY_DATA_DIR'])
assert merchant_search.CACHE_PATH.parent == Path(db.DB_PATH).parent
assert merchant_memory.DB_PATH.parent == Path(db.DB_PATH).parent
assert api_app._RECEIPT_STORAGE_ROOT == receipt_storage_root()
db.init_db()
assert get_evidence_reader(1)._storage_root == receipt_storage_root()
assert not any(x in sys.modules for x in ('Vision','Cocoa','ocr_apple','ocr_paddle','streamlit'))
assert '/receipts/prepare-ocr' in api_app.app.openapi()['paths']
assert '/assistant/expenses' in api_app.app.openapi()['paths']
print('ok')
'''
    result = subprocess.run([sys.executable, '-c', code], env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == 'ok'


def test_linux_legacy_ocr_explicitly_unavailable(tmp_path, monkeypatch):
    import db, api_app
    from api_auth import issue_api_token
    from fastapi.testclient import TestClient
    monkeypatch.setattr(db, 'DB_PATH', str(tmp_path/'test.db'))
    monkeypatch.setenv('QINNDY_OCR_ENGINE','disabled')
    db.init_db()
    with db.get_connection() as c:
        c.execute("INSERT INTO users(id,username,name,password_hash) VALUES(1,'test','Test','unused')")
    headers={'Authorization':'Bearer '+issue_api_token(1)['access_token']}
    with TestClient(api_app.app) as client:
        assert client.get('/health').json() == {'status':'ok'}
        for endpoint in ('/receipts/analyze','/receipts/prepare'):
            assert client.post(endpoint, files={'file':('r.jpg',b'image','image/jpeg')}).status_code == 401
            r=client.post(endpoint,headers=headers,files={'file':('r.jpg',b'image','image/jpeg')})
            assert r.status_code == 503
            assert '/receipts/prepare-ocr' in r.json()['detail']


def test_backup_restores_databases_and_images(tmp_path):
    from deployment.linux.backup import backup
    runtime=tmp_path/'runtime';runtime.mkdir()
    for name in ('database.db','merchant_memory.db','merchant_search.db'):
        with sqlite3.connect(runtime/name) as c:
            c.execute('CREATE TABLE sample(value TEXT)')
            c.execute("INSERT INTO sample VALUES('preserved')")
    images=runtime/'storage'/'users'/'1';images.mkdir(parents=True)
    (images/'receipt.jpg').write_bytes(b'image')
    archive=backup(runtime,tmp_path/'backups')
    assert archive.stat().st_mode & 0o777 == 0o600
    with tarfile.open(archive) as f:
        f.extractall(tmp_path/'restore',filter='data')
    with sqlite3.connect(tmp_path/'restore'/'database.db') as c:
        assert c.execute('SELECT value FROM sample').fetchone()[0]=='preserved'
    assert (tmp_path/'restore'/'storage'/'users'/'1'/'receipt.jpg').read_bytes()==b'image'
