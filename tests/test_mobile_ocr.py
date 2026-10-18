import copy,json
from contextlib import closing
import pytest
from pydantic import ValidationError
from fastapi.testclient import TestClient
import db,api_app
from api_auth import issue_api_token
from mobile_ocr import MobileOCR
from ocr_layout import group_observations


def payload():
    texts=['El Corte Inglés','01/oct/26','LIMPIADOR DE ALFOMBR 2 C 21,98','TOTAL COMPRA 21,98','EFECTIVO 51,98','CAMBIO 30,00']
    return dict(engine='apple-vision',platform='ios',raw_text='\n'.join(texts),lines=[
        dict(order=i,text=t,confidence=.95,bounding_box=dict(x=.1,y=.9-i*.1,width=.8,height=.03),tokens=[])
        for i,t in enumerate(texts)])


def test_order_raw_geometry_and_parser_equivalence():
    p=payload();p['lines'][0]['tokens']=[dict(text='El',span=[0,2],bounding_box=dict(x=.1,y=.9,width=.1,height=.03))]
    dto=MobileOCR.model_validate(p);lines=dto.receipt_lines()
    assert lines==p['raw_text'].splitlines()
    assert lines.raw_ocr==p['raw_text']
    assert lines.geometry['line_sources']==[[i] for i in range(6)]
    o=lines.geometry['observations'][0];assert o['tokens'][0]['span']==[0,2] and o['tokens'][0]['x']==.1
    assert MobileOCR.model_validate_json(dto.model_dump_json())==dto
    boxes=copy.deepcopy(lines.geometry['observations']);legacy=group_observations(boxes,p['raw_text'].splitlines())
    assert list(legacy)==list(lines)
    assert legacy.geometry['observations']==lines.geometry['observations']

@pytest.mark.parametrize('mutation',[
    lambda p:p.update(user_id=2),lambda p:p.update(raw_text='wrong'),
    lambda p:p['lines'][0].update(order=3),lambda p:p['lines'][0]['bounding_box'].update(x=1.1),
    lambda p:p['lines'][0]['bounding_box'].update(width=float('nan')),
    lambda p:p['lines'][0]['bounding_box'].update(width=0),
    lambda p:p['lines'][0].update(text='x'*2049),lambda p:p.update(lines=[]),
    lambda p:p.update(lines=p['lines']*200),lambda p:p.update(platform='android'),
    lambda p:p['lines'][0].update(tokens=[dict(text='x',span=[-1,3],bounding_box=p['lines'][0]['bounding_box'])]),
])
def test_malformed_bounds(mutation):
    p=payload();mutation(p)
    with pytest.raises(ValidationError):MobileOCR.model_validate(p)

@pytest.fixture
def client(tmp_path,monkeypatch):
    import api_admission
    from collections import namedtuple
    monkeypatch.setattr(api_admission,'disk_usage',lambda path:namedtuple('usage','total used free')(100*1024**3,20*1024**3,80*1024**3))
    monkeypatch.setattr(db,'DB_PATH',str(tmp_path/'test.db'))
    monkeypatch.setattr(api_app,'_RECEIPT_STORAGE_ROOT',tmp_path/'users')
    db.init_db()
    with closing(db.get_connection()) as c,c:
        c.execute("INSERT INTO users(id,username,name,password_hash) VALUES (1,'test','Test','unused')")
    db.set_account_currency(1, 'EUR')
    headers={'Authorization':'Bearer '+issue_api_token(1)['access_token']}
    return TestClient(api_app.app),headers

def post(client,p=None,headers=True):
    c,h=client
    return c.post('/receipts/prepare-ocr',headers=h if headers else {},data={'ocr':json.dumps(payload() if p is None else p)},files={'file':('receipt.jpg',b'\xff\xd8\xfftest','image/jpeg')})

def test_auth_required(client):assert post(client,headers=False).status_code==401

def test_preparation_never_invokes_server_ocr(client,monkeypatch):
    def forbidden(*a,**k):raise AssertionError('No server OCR/provider')
    monkeypatch.setattr('receipt_service.recognize_receipt',forbidden)
    monkeypatch.setattr('receipt_service.analyze_receipt',forbidden)
    monkeypatch.setattr('receipt_service.lookup_merchant',forbidden)
    r=post(client);assert r.status_code==201,r.text
    receipt=r.json()['analysis']['receipt'];assert receipt['category']=='home' and receipt['total']==21.98
    pid=r.json()['pending_receipt_id'];row=db.get_api_pending_receipt(1,pid)
    assert db.get_api_pending_receipt(2,pid) is None
    source=json.loads(row['analysis_json'])['item_source'];assert source['lines']==payload()['raw_text'].splitlines()
    assert source['geometry']['engine']=='apple-vision'
    assert source['geometry']['line_sources']==[[i] for i in range(6)]
    assert client[0].get('/receipts/pending/'+pid,headers=client[1]).json()['analysis']['receipt']==receipt

def test_bad_payload_rejected(client):assert post(client,{'sql':'SELECT 1'}).status_code==422

def test_field_size_rejected(client):
    c,h=client
    r=c.post('/receipts/prepare-ocr',headers=h,data={'ocr':'x'*(512*1024+1)},files={'file':('receipt.jpg',b'image','image/jpeg')})
    assert r.status_code in (400,413)

def test_geometry_warning_preserved_without_native_engine():
    import sys
    p=payload();p['warnings']=[{'order':2,'reason':'native_range_box_unavailable'}]
    lines=MobileOCR.model_validate(p).receipt_lines()
    assert lines.geometry['warnings']==[{'source_index':2,'reason':'native_range_box_unavailable'}]
    assert 'Vision' not in sys.modules and 'Cocoa' not in sys.modules

def test_android_contract_can_omit_unavailable_confidence():
    p=payload();p.update(engine='ml-kit',platform='android')
    for line in p['lines']:line.pop('confidence')
    result=MobileOCR.model_validate(p).receipt_lines()
    assert result==p['raw_text'].splitlines()
    assert 'confidence' not in result.geometry['observations'][0]

@pytest.mark.parametrize('image_size',[20*1024*1024+1,21*1024*1024+1])
def test_image_and_actual_multipart_byte_bounds(client,image_size):
    c,h=client
    response=c.post('/receipts/prepare-ocr',headers=h,data={'ocr':json.dumps(payload())},
                    files={'file':('receipt.jpg',b'x'*image_size,'image/jpeg')})
    assert response.status_code==413


@pytest.mark.parametrize('address',['AVDA. DE FRANCIA - VALENCIA','Avda de Madrid','AVD. DEL PUERTO',
                                    'AVDA DEL MAR','Avenida Valencia','Av. de Madrid'])
def test_address_abbreviations_never_become_logo_or_merchant(address):
    from merchant_parser import infer_merchant
    from ocr_layout import find_logo_candidates
    assert infer_merchant([address])[0]=='Не найдено'
    box=dict(text=address,x=.1,y=.9,width=.8,height=.06,confidence=.99)
    assert find_logo_candidates([box])==[]
    assert infer_merchant([address,'Ordinary Shop'])[0]=='Ordinary Shop'


def test_address_abbreviation_boundary_preserves_trade_name():
    from merchant_parser import infer_merchant
    assert infer_merchant(['Avdalux Store'])[0]=='Avdalux Store'


def test_typed_identity_prepare_confirm_exact_distinct_and_override(client, monkeypatch):
    def forbidden(*a, **k):
        raise AssertionError('No server OCR/provider/item writer')
    monkeypatch.setattr('receipt_service.recognize_receipt', forbidden)
    monkeypatch.setattr('receipt_service.lookup_merchant', forbidden)
    monkeypatch.setattr('assistant_foundation.writer.enabled', lambda conn: False)
    monkeypatch.setattr('assistant_foundation.writer.save', forbidden)
    c, headers = client
    def prepare(number, time, seed):
        p = payload()
        p['lines'][1]['text'] = '01/oct/26 ' + time
        p['lines'].append(dict(order=6, text='TICKET Nº: ' + number, confidence=.99,
            bounding_box=dict(x=.1, y=.2, width=.8, height=.03), tokens=[]))
        p['raw_text'] = '\n'.join(line['text'] for line in p['lines'])
        response = c.post('/receipts/prepare-ocr', headers=headers, data={'ocr': json.dumps(p)},
            files={'file': ('receipt.jpg', b'\xff\xd8\xffphoto' + seed.encode(), 'image/jpeg')})
        assert response.status_code == 201, response.text
        result = response.json()
        pid = result['pending_receipt_id']
        row = db.get_api_pending_receipt(1, pid)
        typed = json.loads(row['analysis_json'])['receipt_identity']
        assert typed['receipt_number']['value'] == number
        assert typed['transaction_time']['value'] == time
        return pid, result['analysis']['receipt']
    first, fields = prepare('00123', '10:30:01', '1')
    url = lambda pid: '/receipts/pending/' + pid + '/confirm'
    saved = c.post(url(first), json=fields, headers=headers)
    assert saved.status_code == 200 and saved.json()['status'] == 'ok'
    with closing(db.get_connection()) as conn:
        row = conn.execute('SELECT * FROM expenses').fetchone()
        assert row['receipt_number'] == '00123' and row['transaction_time'] == '10:30:01'
        assert json.loads(row['receipt_identity_json'])['receipt_number']['confidence'] == .99
    second, fields = prepare('00123', '10:30:01', '2')
    for override in (False, True, True):
        response = c.post(url(second), json={**fields, 'confirm_duplicate': override}, headers=headers)
        assert response.status_code == 200, response.text
        assert response.json()['status'] == 'exact_duplicate'
        assert response.json()['duplicate_reason'] == 'same_receipt_number'
        assert 'raw_ocr' not in response.text and '00123' not in response.text
        assert db.get_api_pending_receipt(1, second)['state'] == 'pending'
    assert len(db.get_user_expenses(1)) == 1
    assert c.post(url(second), json={**fields, 'receipt_number': 'fake'}, headers=headers).status_code == 422
    third, fields = prepare('00456', '11:30:01', '3')
    distinct = c.post(url(third), json=fields, headers=headers)
    assert distinct.status_code == 200 and distinct.json()['status'] == 'ok'
    assert distinct.json()['duplicate_purchase'] is False
    assert len(db.get_user_expenses(1)) == 2


def test_prepare_exact_hint_cleanup_soft_distinct_and_user_scope(client, monkeypatch):
    def forbidden(*a, **k):
        raise AssertionError('No provider/server OCR')
    monkeypatch.setattr('receipt_service.recognize_receipt', forbidden)
    monkeypatch.setattr('receipt_service.lookup_merchant', forbidden)
    c, headers = client
    def prepare(seed, clock='21:41', score=.8772786259651184):
        p = payload()
        p['lines'][1]['text'] = '01/oct/26' + (' ' + clock if clock else '')
        p['lines'][1]['confidence'] = score
        p['raw_text'] = '\n'.join(line['text'] for line in p['lines'])
        response = c.post('/receipts/prepare-ocr', headers=headers, data={'ocr': json.dumps(p)},
            files={'file': ('receipt.jpg', b'\xff\xd8\xffprecheck' + seed.encode(), 'image/jpeg')})
        assert response.status_code == 201, response.text
        return response.json()
    first = prepare('1')
    assert first['duplicate_status'] is None
    fields = first['analysis']['receipt']
    confirm = lambda pid, body=fields: c.post('/receipts/pending/' + pid + '/confirm', json=body, headers=headers)
    assert confirm(first['pending_receipt_id']).json()['status'] == 'ok'
    second = prepare('2', score=.80859375)
    assert second['duplicate_status'] == 'exact_duplicate'
    assert second['duplicate_reason'] == 'corroborated_same_transaction_time'
    assert 'receipt_identity' not in second and 'raw_ocr' not in second
    pid = second['pending_receipt_id']
    row = db.get_api_pending_receipt(1, pid)
    from pathlib import Path
    import api_app
    image = api_app._RECEIPT_STORAGE_ROOT / '1' / row['relative_path']
    assert image.exists()
    assert len(db.get_user_expenses(1)) == 1
    assert c.get('/receipts/pending/' + pid, headers=headers).json()['duplicate_status'] == 'exact_duplicate'
    assert confirm(pid, {**fields, 'confirm_duplicate': True}).json()['status'] == 'exact_duplicate'
    assert c.delete('/receipts/pending/' + pid, headers=headers).status_code == 200
    assert not image.exists() and db.get_api_pending_receipt(1, pid) is None
    assert len(db.get_user_expenses(1)) == 1
    soft = prepare('3', clock=None)
    assert soft['duplicate_status'] is None
    assert confirm(soft['pending_receipt_id']).json()['status'] == 'duplicate_candidate'
    # Same scoped predicate but distinct reliable printed times.
    strong = prepare('4', clock='22:00', score=.99)
    assert strong['duplicate_status'] is None
    assert confirm(strong['pending_receipt_id']).json()['status'] == 'duplicate_candidate'  # old time isn't standalone reliable
    assert confirm(strong['pending_receipt_id'], {**fields, 'confirm_duplicate': True}).json()['status'] == 'ok'
    distinct = prepare('5', clock='22:01', score=.99)
    assert distinct['duplicate_status'] is None
    with closing(db.get_connection()) as conn:
        conn.execute("INSERT INTO users(id,username,name,password_hash) VALUES (2,'other','Other','unused')")
        conn.commit()
    other = {'Authorization': 'Bearer ' + issue_api_token(2)['access_token']}
    p = payload(); p['lines'][1]['text'] = '01/oct/26 21:41'; p['raw_text'] = '\n'.join(line['text'] for line in p['lines'])
    response = c.post('/receipts/prepare-ocr', headers=other, data={'ocr': json.dumps(p)}, files={'file':('r.jpg', b'\xff\xd8\xffother','image/jpeg')})
    assert response.status_code == 201 and response.json()['duplicate_status'] is None
