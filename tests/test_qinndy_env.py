"""Env rename/no legacy fallback; no real secrets/provider/native OCR."""
from pathlib import Path
import runpy
from unittest.mock import patch
import pytest
import api_app,ocr
from assistant_foundation import writer

ROOT=Path(__file__).resolve().parents[1]


def test_current_runtime_sources_have_no_old_prefix():
    files=list(ROOT.glob('*.py'))+list((ROOT/'assistant_foundation').glob('*.py'))
    assert all('DOCAGENT_' not in p.read_text() for p in files)
    assert 'EnvironmentFile=/etc/qinndy/.env' in (ROOT/'deployment/linux/qinndy-api.service').read_text()
    assert 'DOCAGENT_' not in (ROOT/'deployment/linux/api.env.example').read_text()


def test_ocr_old_name_is_ignored(monkeypatch):
    monkeypatch.delenv('QINNDY_OCR_ENGINE',raising=False)
    monkeypatch.setenv('DOCAGENT_OCR_ENGINE','apple')
    with patch('ocr.sys.platform','linux'):
        assert not ocr.server_ocr_available()
        with pytest.raises(ValueError,match='QINNDY_OCR_ENGINE'):ocr.recognize_receipt('unused')
    monkeypatch.setenv('QINNDY_OCR_ENGINE','disabled')
    monkeypatch.setenv('DOCAGENT_OCR_ENGINE','paddle')
    assert not ocr.server_ocr_available()


def test_cors_old_name_is_ignored(monkeypatch):
    monkeypatch.delenv('QINNDY_DEV_CORS_ORIGINS',raising=False)
    monkeypatch.setenv('DOCAGENT_DEV_CORS_ORIGINS','*')
    assert api_app._dev_cors_origins()==[]
    monkeypatch.setenv('QINNDY_DEV_CORS_ORIGINS','https://qinndy.com')
    assert api_app._dev_cors_origins()==['https://qinndy.com']


def test_writer_old_name_is_ignored(monkeypatch):
    monkeypatch.setattr('assistant_foundation.migrations.ready',lambda conn:True)
    monkeypatch.delenv('QINNDY_ASSISTANT_ITEMS_ENABLED',raising=False)
    monkeypatch.setenv('DOCAGENT_ASSISTANT_ITEMS_ENABLED','1')
    assert not writer.enabled(None)
    monkeypatch.setenv('QINNDY_ASSISTANT_ITEMS_ENABLED','1')
    monkeypatch.setenv('DOCAGENT_ASSISTANT_ITEMS_ENABLED','0')
    assert writer.enabled(None)


def test_smtp_new_names_only(monkeypatch):
    names={'HOST':'smtp.example.test','PORT':'587','USER':'fake-user','PASSWORD':'fake-password','FROM':'from@example.test'}
    for suffix,value in names.items():
        monkeypatch.setenv('QINNDY_SMTP_'+suffix,value)
        monkeypatch.setenv('DOCAGENT_SMTP_'+suffix,'legacy-ignored')
    # Don't read repository secrets during this test; use only synthetic env.
    with patch('dotenv.load_dotenv'):
        module=runpy.run_path(str(ROOT/'mailer.py'))
    for suffix,value in names.items():assert module['SMTP_'+suffix]==value
    for suffix in names:monkeypatch.delenv('QINNDY_SMTP_'+suffix)
    with patch('dotenv.load_dotenv'):
        module=runpy.run_path(str(ROOT/'mailer.py'))
    assert module['SMTP_HOST']=='smtp.gmail.com' and module['SMTP_PORT']=='465'
    assert module['SMTP_USER'] is None and module['SMTP_PASSWORD'] is None and module['SMTP_FROM'] is None


def test_identity_old_name_is_ignored(monkeypatch):
    from assistant_foundation import operational
    monkeypatch.setattr('assistant_foundation.migrations.ready',lambda conn:True)
    monkeypatch.setattr(operational.identity_integration,'authority',lambda:None)
    monkeypatch.setenv('QINNDY_ASSISTANT_ITEMS_ENABLED','1')
    monkeypatch.delenv('QINNDY_PRODUCT_IDENTITY_ENABLED',raising=False)
    monkeypatch.setenv('DOCAGENT_PRODUCT_IDENTITY_ENABLED','1')
    assert not operational.status(None)['identity_flag_enabled']
    monkeypatch.setenv('QINNDY_PRODUCT_IDENTITY_ENABLED','1')
    monkeypatch.setenv('DOCAGENT_PRODUCT_IDENTITY_ENABLED','0')
    assert operational.status(None)['identity_flag_enabled']


def test_paddle_old_mode_is_ignored(monkeypatch):
    import ocr_paddle
    from tests.test_ocr_engines import result
    from types import SimpleNamespace
    monkeypatch.setattr(ocr_paddle,'_engine',lambda mode:SimpleNamespace(predict=lambda **kw:[result()]))
    monkeypatch.delenv('QINNDY_PADDLE_MODE',raising=False)
    monkeypatch.setenv('DOCAGENT_PADDLE_MODE','invalid-old-mode')
    assert ocr_paddle.paddle_ocr('unused').coordinate_space=='original'
    monkeypatch.setenv('QINNDY_PADDLE_MODE','invalid-new-mode')
    with pytest.raises(ValueError,match='QINNDY_PADDLE_MODE'):ocr_paddle.paddle_ocr('unused')
