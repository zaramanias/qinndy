from unittest.mock import patch
from pathlib import Path
import runpy

import pytest
from fastapi.testclient import TestClient



@pytest.fixture
def client(monkeypatch, request, tmp_path):
    monkeypatch.setenv('QINNDY_DEV_CORS_ORIGINS', getattr(request, 'param', ''))
    app = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'api_app.py'))['app']
    # Lifespan starts the mail worker too; isolate every DB operation.
    import db
    monkeypatch.setattr(db, 'DB_PATH', str(tmp_path / 'test.db'))
    with TestClient(app) as client:
        yield client


@pytest.mark.parametrize('origin', [
    'http://localhost', 'http://localhost:54321',
    'http://127.0.0.1', 'http://127.0.0.1:12345',
])
def test_local_origin_allowed(client, origin):
    response = client.get('/health', headers={'Origin': origin})
    assert response.status_code == 200
    assert response.headers['access-control-allow-origin'] == origin
    assert response.headers['access-control-allow-credentials'] == 'true'
    for method in ['GET', 'POST', 'PATCH', 'DELETE']:
        preflight = client.options('/expenses', headers={
            'Origin': origin,
            'Access-Control-Request-Method': method,
            'Access-Control-Request-Headers': 'Authorization, Content-Type',
        })
        assert preflight.status_code == 200
        assert preflight.headers['access-control-allow-origin'] == origin
        assert 'authorization' in preflight.headers['access-control-allow-headers'].lower()


@pytest.mark.parametrize('origin', [
    'https://example.com', 'http://localhost.evil.test:3000',
    'http://127.0.0.1.evil.test', 'http://localhost:3000@evil.test',
])
def test_external_origin_not_allowed(client, origin):
    response = client.get('/health', headers={'Origin': origin})
    assert 'access-control-allow-origin' not in response.headers
    preflight = client.options('/expenses', headers={
        'Origin': origin, 'Access-Control-Request-Method': 'POST',
    })
    assert preflight.status_code == 400
    assert 'access-control-allow-origin' not in preflight.headers


@pytest.mark.parametrize('client', [
    ' http://192.168.1.154:5173, http://192.168.1.155:5173, ',
], indirect=True)
def test_explicit_dev_origins_preserve_localhost_and_auth(client):
    for origin in ('http://192.168.1.154:5173', 'http://192.168.1.155:5173',
                   'http://localhost:5173', 'http://127.0.0.1:8001'):
        test_local_origin_allowed(client, origin)
    for origin in ('http://192.168.1.154:5174', 'http://192.168.1.156:5173',
                   'http://192.168.1.154.evil.test:5173', 'https://example.com'):
        test_external_origin_not_allowed(client, origin)
    response = client.get('/auth/me', headers={'Origin': 'http://192.168.1.154:5173'})
    assert response.status_code == 401
    assert response.headers['access-control-allow-origin'] == 'http://192.168.1.154:5173'


def test_lan_not_allowed_by_default(client):
    test_external_origin_not_allowed(client, 'http://192.168.1.154:5173')


@pytest.mark.parametrize('origin', ['*', 'http://*.example.com',
    'http://192.168.1.154:5173/path', 'http://user:password@localhost:5173',
    'http://localhost:99999'])
def test_unsafe_configuration_rejected(monkeypatch, origin):
    monkeypatch.setenv('QINNDY_DEV_CORS_ORIGINS', origin)
    with pytest.raises(ValueError, match='QINNDY_DEV_CORS_ORIGINS'):
        runpy.run_path(str(Path(__file__).resolve().parents[1] / 'api_app.py'))
