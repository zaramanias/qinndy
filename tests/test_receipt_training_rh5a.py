import copy
import hashlib
import json
import socket
import sqlite3
import stat
import subprocess
import sys
import urllib.request
from zipfile import ZipFile, ZipInfo

import pytest
from tools.receipt_training.bundle import import_mobile_ocr_bundle
from tools.receipt_training import store

STAMP = '2026-10-07T10:00:00Z'


def make_bundle(tmp_path, *, text='TOTAL 2,00', mutate=None, extra=None, missing=None, name='bundle.zip'):
    source, processed = b'synthetic HEIC', b'different JPEG bytes'
    ocr = dict(engine='apple-vision', platform='ios', raw_text=text,
        lines=[dict(order=0, text=text, confidence=.9, tokens=[],
                    bounding_box=dict(x=.1, y=.1, width=.8, height=.1))], warnings=[])
    blobs = {'items/capture_one/source.heic': source, 'items/capture_one/processed.bin': processed,
             'items/capture_one/ocr.json': json.dumps(ocr).encode()}
    item = dict(capture_id='capture_one', captured_at=STAMP, original_filename='IMG_1.HEIC')
    for kind, path in zip(('source', 'processed', 'ocr'), blobs):
        item[kind + '_file'] = path
        item[('ocr_payload' if kind == 'ocr' else kind) + '_sha256'] = hashlib.sha256(blobs[path]).hexdigest()
    manifest = dict(schema_version=1, bundle_type='qinndy_receipt_ocr_export', bundle_id='bundle_one',
                    created_at=STAMP, engine='apple-vision', platform='ios', items=[item])
    if mutate: mutate(manifest, blobs)
    blobs['manifest.json'] = json.dumps(manifest).encode()
    path = tmp_path / name
    with ZipFile(path, 'w') as archive:
        for key, data in blobs.items():
            if key != missing: archive.writestr(key, data)
        if extra: archive.writestr(*extra)
    return path, manifest, blobs


@pytest.fixture
def dataset(tmp_path):
    root = tmp_path / 'dataset'
    store.init_dataset(root)
    return root


def test_valid_exact_bytes_and_reimport(dataset, tmp_path):
    path, manifest, blobs = make_bundle(tmp_path)
    result = import_mobile_ocr_bundle(dataset, path)
    assert result['new_receipts'] == result['new_ocr_snapshots'] == 1
    row = result['items'][0]
    assert row['receipt_id'] == 'r_000001'
    receipt = dataset / 'receipts/r_000001'
    assert (receipt / 'source/image.heic').read_bytes() == blobs['items/capture_one/source.heic']
    digest = manifest['items'][0]['processed_sha256']
    assert (receipt / f'processed/{digest}.bin').read_bytes() == blobs['items/capture_one/processed.bin']
    snap = store.load_ocr_snapshot(dataset, row['receipt_id'], 'apple-vision', row['snapshot_id'])
    assert snap.created_at.isoformat() == '2026-10-07T10:00:00+00:00'
    assert snap.ocr.raw_text == 'TOTAL 2,00'
    before = {str(p): (p.read_bytes(), p.stat().st_mtime_ns) for p in dataset.rglob('*') if p.is_file()}
    result = import_mobile_ocr_bundle(dataset, path)
    assert result['existing_receipts'] == result['existing_snapshots'] == 1
    assert result['new_receipts'] == result['new_ocr_snapshots'] == 0
    assert before == {str(p): (p.read_bytes(), p.stat().st_mtime_ns) for p in dataset.rglob('*') if p.is_file()}
    assert store.validate_dataset(dataset).valid


@pytest.mark.parametrize('field', ['source_sha256', 'processed_sha256', 'ocr_payload_sha256'])
def test_hash_mismatch_preflight(dataset, tmp_path, field):
    path, _, _ = make_bundle(tmp_path, mutate=lambda m, _: m['items'][0].update({field:'a'*64}))
    with pytest.raises(ValueError, match='capture_one'): import_mobile_ocr_bundle(dataset, path)
    assert not list((dataset / 'receipts').iterdir())


@pytest.mark.parametrize('field,value', [('schema_version', True), ('schema_version', 2),
    ('bundle_type', 'other'), ('engine', 'ml-kit'), ('platform', 'android'), ('gold', {})])
def test_bad_manifest(dataset, tmp_path, field, value):
    path, _, _ = make_bundle(tmp_path, mutate=lambda m, _: m.update({field:value}))
    with pytest.raises(ValueError): import_mobile_ocr_bundle(dataset, path)
    assert not list((dataset / 'receipts').iterdir())


@pytest.mark.parametrize('change', ['invalid', 'engine', 'platform', 'duplicate_key'])
def test_bad_dto(dataset, tmp_path, change):
    def mutate(m, blobs):
        path = m['items'][0]['ocr_file']
        payload = json.loads(blobs[path])
        if change == 'invalid': payload['lines'][0]['order'] = 4
        elif change == 'engine': payload.update(engine='ml-kit', platform='android')
        elif change == 'platform': payload['platform'] = 'android'
        data = json.dumps(payload).encode()
        if change == 'duplicate_key': data = data.replace(b'"engine":', b'"engine":"apple-vision","engine":', 1)
        blobs[path] = data
        m['items'][0]['ocr_payload_sha256'] = hashlib.sha256(data).hexdigest()
    path, _, _ = make_bundle(tmp_path, mutate=mutate)
    with pytest.raises(ValueError, match='capture_one'): import_mobile_ocr_bundle(dataset, path)
    assert not list((dataset / 'receipts').iterdir())


@pytest.mark.parametrize('missing', ['manifest.json', 'items/capture_one/source.heic',
    'items/capture_one/processed.bin', 'items/capture_one/ocr.json'])
def test_missing(dataset, tmp_path, missing):
    path, _, _ = make_bundle(tmp_path, missing=missing)
    with pytest.raises(ValueError): import_mobile_ocr_bundle(dataset, path)


@pytest.mark.parametrize('unsafe', ['../escape', '/absolute', 'items/../escape',
    'items//capture_one/ocr.json', 'items\\capture_one\\ocr.json', 'manifest.json',
    'items/capture_one/ocr.json', './manifest.json'])
def test_zip_paths(dataset, tmp_path, unsafe):
    with pytest.warns(UserWarning) if unsafe in ('manifest.json', 'items/capture_one/ocr.json') else __import__('contextlib').nullcontext():
        path, _, _ = make_bundle(tmp_path, extra=(unsafe, b'conflict'))
    with pytest.raises(ValueError): import_mobile_ocr_bundle(dataset, path)
    assert not list((dataset / 'receipts').iterdir())


def test_symlink(dataset, tmp_path):
    info = ZipInfo('link')
    info.create_system = 3
    info.external_attr = (stat.S_IFLNK | 0o777) << 16
    path, _, _ = make_bundle(tmp_path, extra=(info, b'target'))
    with pytest.raises(ValueError): import_mobile_ocr_bundle(dataset, path)


@pytest.mark.parametrize('field,value', [('capture_id','../bad'), ('source_file','/source.heic'),
    ('original_filename','../IMG.heic'), ('captured_at','2026-10-07T10:00:00'), ('processed_file','items/capture_one/../processed.bin')])
def test_item_contract(dataset, tmp_path, field, value):
    path, _, _ = make_bundle(tmp_path, mutate=lambda m, _: m['items'][0].update({field:value}))
    with pytest.raises(ValueError): import_mobile_ocr_bundle(dataset, path)


def test_new_ocr_same_source(dataset, tmp_path):
    path, _, _ = make_bundle(tmp_path)
    import_mobile_ocr_bundle(dataset, path)
    path, _, _ = make_bundle(tmp_path, text='TOTAL 3,00', name='new.zip')
    result = import_mobile_ocr_bundle(dataset, path)
    assert result['existing_receipts'] == result['new_ocr_snapshots'] == 1
    assert len(store.list_ocr_snapshots(dataset, 'r_000001')) == 2
    assert store.validate_dataset(dataset).valid


def test_corrupt_dataset(dataset, tmp_path):
    path, _, _ = make_bundle(tmp_path)
    import_mobile_ocr_bundle(dataset, path)
    (dataset / 'receipts/r_000001/source/image.heic').write_bytes(b'corrupt')
    with pytest.raises(ValueError, match='capture_one'): import_mobile_ocr_bundle(dataset, path)


def test_full_preflight_before_first_mutation(dataset, tmp_path):
    def mutate(m, blobs):
        second = copy.deepcopy(m['items'][0]); second['capture_id'] = 'capture_two'
        for field in ('source_file','processed_file','ocr_file'):
            old = second[field]; second[field] = old.replace('capture_one','capture_two')
            blobs[second[field]] = blobs[old]
        second['processed_sha256'] = 'a'*64
        m['items'].append(second)
    path, _, _ = make_bundle(tmp_path, mutate=mutate)
    with pytest.raises(ValueError, match='capture_two'): import_mobile_ocr_bundle(dataset, path)
    assert not list((dataset / 'receipts').iterdir())


def test_offline_fresh_process_and_cli(dataset, tmp_path):
    path, _, _ = make_bundle(tmp_path)
    script = '''
import builtins, socket, sqlite3, urllib.request, sys
original = builtins.__import__
def guarded(name, *args, **kwargs):
    if name == 'ocr' or name.startswith(('receipt_parser','receipt_context','receipt_service','db','api_',
       'ocr_apple','ocr_paddle','merchant_search','assistant_foundation','tools.receipt_training.runner',
       'tools.receipt_training.evaluator')):
        raise AssertionError(name)
    return original(name, *args, **kwargs)
builtins.__import__ = guarded
def denied(*a, **k): raise AssertionError('external access')
socket.socket = sqlite3.connect = urllib.request.urlopen = denied
from tools.receipt_training import store
store.load_gold_revision = store.load_latest_gold = store.list_gold_revisions = denied
from tools.receipt_training.cli import main
assert main(['import-mobile-bundle', '--dataset-root', sys.argv[1], sys.argv[2]]) == 0
'''
    result = subprocess.run([sys.executable, '-c', script, str(dataset), str(path)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)['new_ocr_snapshots'] == 1


def test_multi_success_and_duplicate_source(dataset, tmp_path):
    def mutate(m, blobs):
        second = copy.deepcopy(m['items'][0]); second['capture_id'] = 'capture_two'
        for field in ('source_file', 'processed_file', 'ocr_file'):
            old = second[field]; second[field] = old.replace('capture_one', 'capture_two')
            blobs[second[field]] = blobs[old]
        m['items'].append(second)
    path, _, _ = make_bundle(tmp_path, mutate=mutate)
    result = import_mobile_ocr_bundle(dataset, path)
    assert result['item_count'] == 2
    assert result['new_receipts'] == result['existing_receipts'] == 1
    assert result['new_ocr_snapshots'] == result['existing_snapshots'] == 1
    assert {row['receipt_id'] for row in result['items']} == {'r_000001'}
    assert store.validate_dataset(dataset).valid
