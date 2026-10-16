import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
from tools.receipt_training import store
from tools.receipt_training.contracts import FrozenOCRSnapshot, ReceiptGold
from tools.receipt_training.hashing import canonical_json

STAMP = '2026-10-07T10:00:00Z'


@pytest.fixture
def dataset(tmp_path):
    root = tmp_path / 'dataset'
    store.init_dataset(root)
    return root


def image(tmp_path, name='чек.HEIC', data=b'synthetic source'):
    path = tmp_path / name
    path.write_bytes(data)
    return path


def imported(dataset, tmp_path):
    store.import_images(dataset, [image(tmp_path)])
    return store.load_receipt_source(dataset, 'r_000001')


def snapshot(source, processed, engine='apple-vision', text='TOTAL 23,47', **overrides):
    values = dict(receipt_id=source.receipt_id, source_image_sha256=source.source_image_sha256,
                  processed_image_sha256=hashlib.sha256(processed.read_bytes()).hexdigest(),
                  created_at=STAMP, ocr=dict(engine=engine, platform='ios' if engine == 'apple-vision' else 'android',
                  raw_text=text, lines=[dict(order=0, text=text, tokens=[],
                      bounding_box=dict(x=.1, y=.1, width=.8, height=.1))]))
    return FrozenOCRSnapshot.create(**{**values, **overrides})


def gold(source, revision=1, **overrides):
    return ReceiptGold.model_validate(dict(receipt_id=source.receipt_id,
        source_image_sha256=source.source_image_sha256, gold_revision=revision,
        created_at=STAMP, merchant={'state':'unknown'}, category={'state':'unreviewed'},
        date={'state':'unknown'}, total={'state':'value','value':'23.47'}, **overrides))


def test_init_marker_and_foreign_directory(tmp_path):
    root = tmp_path / 'new'
    first = store.init_dataset(root)
    assert store.init_dataset(root) == first
    assert json.loads((root/'dataset.json').read_bytes())['dataset_type'] == 'qinndy_receipt_training'
    foreign = tmp_path/'foreign'; foreign.mkdir(); (foreign/'keep').write_text('safe')
    with pytest.raises(store.IntegrityError): store.init_dataset(foreign)
    assert (foreign/'keep').read_text() == 'safe'
    with pytest.raises(store.IntegrityError): store.list_receipts(foreign)
    (foreign/'dataset.json').write_text('{}')
    with pytest.raises(store.IntegrityError): store.import_images(foreign, [])


@pytest.mark.parametrize('root', [store.REPOSITORY, store.REPOSITORY/'new-dataset', Path('/var/lib/qinndy/eval')])
def test_protected_roots(root):
    with pytest.raises(store.IntegrityError): store.init_dataset(root)


def test_symlink_root_and_artifact_guards(dataset, tmp_path):
    link = tmp_path/'repo-link'; link.symlink_to(store.REPOSITORY, target_is_directory=True)
    with pytest.raises(store.IntegrityError): store.init_dataset(link/'data')
    source = imported(dataset, tmp_path)
    stored = dataset/'receipts'/source.receipt_id/'source'/source.stored_filename
    stored.unlink(); stored.symlink_to(tmp_path/'чек.HEIC')
    with pytest.raises(store.IntegrityError): store.load_receipt_source(dataset, source.receipt_id)
    assert not store.validate_dataset(dataset).valid


def test_import_sequence_dedupe_basename_and_bytes(dataset, tmp_path):
    a=image(tmp_path); b=image(tmp_path,'b.JPG',b'different'); c=image(tmp_path,'copy.png')
    result=store.import_images(dataset,[a,b,c])
    assert [(r.receipt_id,r.duplicate) for r in result] == [('r_000001',False),('r_000002',False),('r_000001',True)]
    assert store.import_images(dataset,[a])[0].duplicate
    a.write_bytes(b'new bytes same name')
    assert store.import_images(dataset,[a])[0].receipt_id == 'r_000003'
    source=store.load_receipt_source(dataset,'r_000001')
    assert source.original_filename=='чек.HEIC' and source.stored_filename=='image.heic'
    raw=(dataset/'receipts/r_000001/source/source.json').read_bytes()
    assert str(tmp_path).encode() not in raw
    assert source.source_image_sha256==hashlib.sha256(b'synthetic source').hexdigest()
    assert (dataset/'receipts/r_000001/source/image.heic').read_bytes()==b'synthetic source'
    assert len(store.list_receipts(dataset))==3


@pytest.mark.parametrize('extension',['jpg','jpeg','png','heic','heif','webp'])
def test_opaque_extensions(dataset,tmp_path,extension):
    store.import_images(dataset,[image(tmp_path,'file.'+extension,b'not decoded')])
    assert store.validate_dataset(dataset).valid


def test_no_crawler_or_unsupported_files(dataset,tmp_path):
    for path in (tmp_path,image(tmp_path,'file.txt')):
        with pytest.raises(store.IntegrityError): store.import_images(dataset,[path])


def test_ocr_engines_multiple_snapshots_idempotency(dataset,tmp_path):
    source=imported(dataset,tmp_path); processed=image(tmp_path,'processed.jpg',b'processed bytes')
    for engine in store.ENGINES:
        for text in ('TOTAL 23,47','TOTAL 24,47'):
            snap=snapshot(source,processed,engine,text)
            assert store.store_ocr_snapshot(dataset,snap,processed)==snap
            assert store.store_ocr_snapshot(dataset,snap,processed)==snap
            file=dataset/'receipts/r_000001/ocr'/engine/(snap.snapshot_id+'.json')
            assert file.read_bytes()==canonical_json(snap.model_dump(mode='json'))
            assert store.load_ocr_snapshot(dataset,source.receipt_id,engine,snap.snapshot_id)==snap
    assert len(store.list_ocr_snapshots(dataset,source.receipt_id))==4
    assert store.list_receipts(dataset)[0]['ocr_snapshot_counts']=={'apple-vision':2,'ml-kit':2}
    assert store.validate_dataset(dataset).valid


@pytest.mark.parametrize('override',[{'source_image_sha256':None},{'source_image_sha256':'b'*64},
                                    {'receipt_id':'r_000002'},{'processed_image_sha256':'b'*64}])
def test_ocr_bad_binding(dataset,tmp_path,override):
    source=imported(dataset,tmp_path); processed=image(tmp_path,'p.jpg',b'p')
    with pytest.raises(ValueError): store.store_ocr_snapshot(dataset,snapshot(source,processed,**override),processed)
    assert not (dataset/'receipts/r_000001/ocr').exists()


def test_shallow_mutation_and_write_once_timestamp(dataset,tmp_path):
    source=imported(dataset,tmp_path); processed=image(tmp_path,'p.jpg',b'p'); snap=snapshot(source,processed)
    store.store_ocr_snapshot(dataset,snap,processed)
    changed=snapshot(source,processed,created_at='2026-10-08T10:00:00Z')
    assert changed.snapshot_id==snap.snapshot_id
    with pytest.raises(store.IntegrityError): store.store_ocr_snapshot(dataset,changed,processed)
    snap.ocr.raw_text=snap.ocr.lines[0].text='TOTAL 99,00'
    with pytest.raises(ValueError): store.store_ocr_snapshot(dataset,snap,processed)


@pytest.mark.parametrize('damage',['json','content','processed','engine','filename'])
def test_ocr_corruption(dataset,tmp_path,damage):
    source=imported(dataset,tmp_path); processed=image(tmp_path,'p.jpg',b'p'); snap=snapshot(source,processed)
    store.store_ocr_snapshot(dataset,snap,processed)
    file=dataset/'receipts/r_000001/ocr/apple-vision'/(snap.snapshot_id+'.json')
    if damage=='json': file.write_bytes(b'{broken')
    elif damage=='content':
        payload=json.loads(file.read_bytes()); payload['ocr']['raw_text']=payload['ocr']['lines'][0]['text']='changed'
        file.write_bytes(canonical_json(payload))
    elif damage=='processed': (dataset/'receipts/r_000001/processed'/(snap.processed_image_sha256+'.bin')).write_bytes(b'bad')
    elif damage=='engine':
        folder=file.parent.parent/'ml-kit'; folder.mkdir(); file.rename(folder/file.name)
    else: file.rename(file.with_name('ocr_'+'b'*64+'.json'))
    with pytest.raises(store.IntegrityError): store.load_ocr_snapshot(dataset,source.receipt_id,'apple-vision',snap.snapshot_id)
    assert not store.validate_dataset(dataset).valid


def test_gold_revisions(dataset,tmp_path):
    source=imported(dataset,tmp_path)
    a=gold(source); b=gold(source,2)
    assert store.load_latest_gold(dataset,source.receipt_id) is None
    assert store.store_gold_revision(dataset,a)==a
    assert store.store_gold_revision(dataset,a)==a
    with pytest.raises(store.IntegrityError): store.store_gold_revision(dataset,gold(source,3))
    assert store.store_gold_revision(dataset,b)==b
    assert store.list_gold_revisions(dataset,source.receipt_id)==[1,2]
    assert store.load_latest_gold(dataset,source.receipt_id)==b
    assert store.load_gold_revision(dataset,source.receipt_id,1)==a
    with pytest.raises(store.IntegrityError): store.store_gold_revision(dataset,gold(source,note='changed'))
    assert sorted(p.name for p in (dataset/'receipts/r_000001/gold').iterdir())==['gold_0001.json','gold_0002.json']


@pytest.mark.parametrize('field,value',[('source_image_sha256',None),('source_image_sha256','b'*64),('receipt_id','r_000002')])
def test_gold_binding(dataset,tmp_path,field,value):
    source=imported(dataset,tmp_path); data=gold(source).model_dump(mode='json'); data[field]=value
    with pytest.raises(store.IntegrityError): store.store_gold_revision(dataset,ReceiptGold.model_validate(data))


@pytest.mark.parametrize('damage',['source','duplicate','folder','gold_revision','gold_gap'])
def test_dataset_integrity(dataset,tmp_path,damage):
    source=imported(dataset,tmp_path)
    store.store_gold_revision(dataset,gold(source))
    receipt=dataset/'receipts/r_000001'
    if damage=='source': (receipt/'source/image.heic').write_bytes(b'changed')
    elif damage=='duplicate':
        import shutil
        target=dataset/'receipts/r_000002'; shutil.copytree(receipt,target)
        payload=json.loads((target/'source/source.json').read_bytes()); payload['receipt_id']='r_000002'
        (target/'source/source.json').write_bytes(canonical_json(payload))
    elif damage=='folder': (dataset/'receipts/bad-id').mkdir()
    elif damage=='gold_revision': (receipt/'gold/gold_0001.json').rename(receipt/'gold/gold_0002.json')
    else:
        store.store_gold_revision(dataset,gold(source,2)); (receipt/'gold/gold_0001.json').unlink()
    report=store.validate_dataset(dataset)
    assert not report.valid and report.errors[0]['path'].startswith('receipts/')


def test_private_permissions(dataset,tmp_path):
    if os.name!='posix': pytest.skip('POSIX permissions')
    imported(dataset,tmp_path)
    for path in [dataset,*dataset.rglob('*')]:
        assert path.stat().st_mode & 0o777 == (0o700 if path.is_dir() else 0o600)


def test_cli(tmp_path):
    root=tmp_path/'cli-dataset'
    def cli(*args):
        return subprocess.run([sys.executable,'-m','tools.receipt_training.cli',*args,'--dataset-root',str(root)],capture_output=True,text=True)
    assert cli('init').returncode==0
    a=image(tmp_path); b=image(tmp_path,'b.JPG',b'b')
    assert 'imported: r_000002 b.JPG' in cli('import-images',str(a),str(b)).stdout
    assert 'duplicate: r_000001' in cli('import-images',str(a)).stdout
    counts=json.loads(cli('status').stdout)
    assert counts==dict(receipts=2,source_images=2,apple_ocr_snapshots=0,ml_kit_ocr_snapshots=0,gold_revisions=0,receipts_with_any_gold=0)
    assert cli('validate').returncode==0
    (root/'receipts/r_000001/source/image.heic').write_bytes(b'corrupt')
    assert cli('validate').returncode==1


def test_fresh_import_boundaries():
    script='''
import sys, importlib.abc
class Deny(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname in {'db','receipt_service','receipt_parser','merchant_search','ocr'} or fullname.startswith(('api_', 'assistant_foundation', 'ocr_apple', 'ocr_paddle')):
            raise AssertionError(fullname)
sys.meta_path.insert(0,Deny())
import tools.receipt_training.store
import tools.receipt_training.cli
'''
    result=subprocess.run([sys.executable,'-c',script],capture_output=True,text=True)
    assert result.returncode==0,result.stderr


@pytest.mark.parametrize('folder',['ocr','gold','processed'])
def test_dangling_symlink_detected(dataset,tmp_path,folder):
    imported(dataset,tmp_path)
    (dataset/'receipts/r_000001'/folder).symlink_to(tmp_path/'missing',target_is_directory=True)
    assert not store.validate_dataset(dataset).valid


def test_existing_processed_conflict(dataset,tmp_path):
    source=imported(dataset,tmp_path); processed=image(tmp_path,'p.jpg',b'p')
    snap=snapshot(source,processed)
    folder=dataset/'receipts/r_000001/processed'; folder.mkdir()
    (folder/(snap.processed_image_sha256+'.bin')).write_bytes(b'wrong')
    with pytest.raises(store.IntegrityError): store.store_ocr_snapshot(dataset,snap,processed)
    assert not (dataset/'receipts/r_000001/ocr').exists()


def test_read_gold_corruption(dataset,tmp_path):
    source=imported(dataset,tmp_path); store.store_gold_revision(dataset,gold(source))
    file=dataset/'receipts/r_000001/gold/gold_0001.json'
    payload=json.loads(file.read_bytes()); payload['source_image_sha256']='b'*64
    file.write_bytes(canonical_json(payload))
    with pytest.raises(store.IntegrityError): store.load_latest_gold(dataset,source.receipt_id)
    assert not store.validate_dataset(dataset).valid


def test_no_repair_and_unexpected_artifact(dataset,tmp_path):
    imported(dataset,tmp_path)
    bad=dataset/'receipts/r_000001/predictions'; bad.mkdir()
    before=sorted(str(p) for p in dataset.rglob('*'))
    assert not store.validate_dataset(dataset).valid
    assert before==sorted(str(p) for p in dataset.rglob('*'))


def test_cli_status_with_ocr_and_gold(dataset,tmp_path):
    source=imported(dataset,tmp_path); processed=image(tmp_path,'p.jpg',b'p')
    for engine in store.ENGINES: store.store_ocr_snapshot(dataset,snapshot(source,processed,engine),processed)
    store.store_gold_revision(dataset,gold(source)); store.store_gold_revision(dataset,gold(source,2))
    result=subprocess.run([sys.executable,'-m','tools.receipt_training.cli','status','--dataset-root',str(dataset)],capture_output=True,text=True)
    assert result.returncode==0
    assert json.loads(result.stdout)==dict(receipts=1,source_images=1,apple_ocr_snapshots=1,ml_kit_ocr_snapshots=1,gold_revisions=2,receipts_with_any_gold=1)
