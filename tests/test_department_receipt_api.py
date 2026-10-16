"""Real saved mobile OCR excerpt, with personal/header identifiers omitted."""
import json
from decimal import Decimal
from contextlib import closing

from fastapi.testclient import TestClient

import api_app
import db
from api_auth import issue_api_token
from receipt_items import extract_receipt_items


# Preserve the actual product spelling, department-store quantity grammar,
# damaged table heading/subtotal and tax/payment context absent in unit fixture.
REAL_OCR = [
    'EeCorlejnglés', 'EL CORTE INGLES', '01/oct/26 16:30',
    'Uescripción Cant i dad Importe',
    'LIMPIADOR DE ALFOMBR 2 C 21,98',
    'Dpto:0161 Codigo: 4039784712669', 'Precio unitario 10,99',
    'SUBTOTAL 21,88', 'IVA INCLUIDO', 'Detalle desglose tipo impuesto:',
    'Base Cuota Total', '(C) IMP 21,00% 18.17 3.81 21,98',
    'TOTAL COMPRA E 21.98', 'EFECTIVO 51,98', 'CAMBIO EFECTIVO 30,00',
    'C N. TOTAL DE ARTICULOS: 2 )',
]


def test_real_mobile_ocr_preparation_response_and_persisted_snapshot(tmp_path, monkeypatch):
    monkeypatch.setattr(db, 'DB_PATH', str(tmp_path / 'test.db'))
    monkeypatch.setattr(api_app, '_RECEIPT_STORAGE_ROOT', tmp_path / 'users')
    import api_admission
    from collections import namedtuple
    monkeypatch.setattr(api_admission,'disk_usage',lambda path:namedtuple('usage','total used free')(100*1024**3,20*1024**3,80*1024**3))
    db.init_db()
    with closing(db.get_connection()) as conn, conn:
        conn.execute("INSERT INTO users(id,username,name,password_hash) VALUES (1,'test','Test','unused')")
    # Only replace the OCR engine: parser, preparation, merchant memory,
    # persistence and API serialization all execute their real implementations.
    monkeypatch.setattr('ocr.server_ocr_available', lambda: True)
    monkeypatch.setattr('receipt_service.recognize_receipt', lambda _: list(REAL_OCR))
    def no_online_lookup(*args, **kwargs):
        raise AssertionError('Known merchant must not need external categorization')
    monkeypatch.setattr('receipt_service.lookup_merchant', no_online_lookup)
    headers = {'Authorization': 'Bearer ' + issue_api_token(1)['access_token']}
    client = TestClient(api_app.app)
    response = client.post('/receipts/prepare', headers=headers,
                           files={'file': ('receipt.jpg', b'\xff\xd8\xfffixture', 'image/jpeg')})
    assert response.status_code == 201, response.text
    data = response.json()
    receipt = data['analysis']['receipt']
    assert receipt['merchant'] == 'El Corte Inglés'
    assert receipt['date'] == '2026-10-01'
    assert Decimal(str(receipt['total'])) == Decimal('21.98')
    assert receipt['category'] == 'home'
    pending_id = data['pending_receipt_id']
    stored = db.get_api_pending_receipt(1, pending_id)
    analysis = json.loads(stored['analysis_json'])
    assert analysis['receipt']['category'] == 'home'
    assert json.loads(stored['prediction_json'])['category'] == 'home'
    assert analysis['item_source']['lines'] == REAL_OCR
    items = extract_receipt_items(analysis['item_source']['lines']).items
    item = next(i for i in items if i.name == 'LIMPIADOR DE ALFOMBR')
    assert item.quantity == Decimal('2') and item.amount == Decimal('21.98')
    # Restore path is also used by Flutter for an already prepared receipt.
    restored = client.get('/receipts/pending/' + pending_id, headers=headers)
    assert restored.status_code == 200
    assert restored.json()['analysis']['receipt']['category'] == 'home'
