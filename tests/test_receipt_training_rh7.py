"""RH-7 synthetic external datasets; no parser/OCR execution or real user files."""
import importlib
import io
import json
from pathlib import Path
import subprocess
import sys

import pytest
from PIL import Image
from tools.receipt_training import review, store
from tools.receipt_training.contracts import FrozenOCRSnapshot, PredictionSnapshot, ReceiptGold, ReceiptPrediction
from tools.receipt_training.batch_contracts import BatchParseSelection
from tools.receipt_training.hashing import canonical_json

STAMP = '2026-10-07T10:00:00Z'


@pytest.fixture
def dataset(tmp_path):
    root = tmp_path / 'dataset'
    store.init_dataset(root)
    addresses = []
    for i in range(3):
        image = tmp_path / f'image{i}.jpg'
        buffer = io.BytesIO()
        Image.new('RGB', (5, 5), (i * 40, 0, 0)).save(buffer, format='JPEG')
        image.write_bytes(buffer.getvalue())
        rid = store.import_images(root, [image])[0].receipt_id
        source = store.load_receipt_source(root, rid)
        snapshot = FrozenOCRSnapshot.create(receipt_id=rid,
            source_image_sha256=source.source_image_sha256,
            processed_image_sha256=source.source_image_sha256, created_at=STAMP,
            ocr=dict(engine='apple-vision', platform='ios', raw_text='TOTAL 23,47',
                lines=[dict(order=0, text='TOTAL 23,47', tokens=[],
                            bounding_box=dict(x=.1, y=.1, width=.8, height=.1))]))
        store.store_ocr_snapshot(root, snapshot, image)
        address = dict(receipt_id=rid, engine='apple-vision', snapshot_id=snapshot.snapshot_id)
        addresses.append(address)
        run = dict(run_id='baseline', created_at=STAMP,
            source=dict(dirty=True, bundle_sha256='a'*64),
            runtime=dict(python_version='3.13', pydantic_version='2', unicode_version='15',
                decimal_precision=28, decimal_rounding='ROUND_HALF_EVEN', decimal_traps={}),
            preprocessing=dict(identifier='synthetic', bundle_sha256='a'*64),
            inputs=dict(requested_context=None, detected_context=dict(language=None, country=None),
                effective_context=dict(language=None, country=None), fallback_date=None))
        store.store_prediction_snapshot(root, PredictionSnapshot(receipt_id=rid,
            ocr_snapshot_id=snapshot.snapshot_id, ocr_snapshot_sha256=snapshot.snapshot_sha256,
            created_at=STAMP, run=run, prediction=dict(merchant='ALDI', date='2025-12-04',
                                                    total=23.47, category='other')))
    store.store_parse_selection(root, 'baseline', BatchParseSelection(cases=addresses))
    return root


def cases(root):
    return review.load_review_run(root, 'baseline')


def save(root, case=None, fields=None):
    case = case or cases(root)[0]
    return review.save_review(root, 'baseline', case.address,
                             fields or review.prediction_fields(case.prediction.prediction))


@pytest.mark.parametrize('merchant,date,total,category,state', [
    ('ALDI','2025-12-04',23.47,'other','value'),
    ('Не найдено',None,0.0,'other','unknown'),
    ('ALDI',None,1e-7,'food','value'),
    ('ALDI','2025-12-04',1e20,'other','value'),
])
def test_prediction_mapping(merchant,date,total,category,state):
    p = ReceiptPrediction(merchant=merchant, date=date, total=total, category=category)
    f = review.prediction_fields(p)
    gold = ReceiptGold(receipt_id='r_000001', gold_revision=1, created_at=STAMP, **f)
    assert gold.merchant.state == state
    assert gold.date.state == ('unknown' if date is None else 'value')
    assert gold.total.state == gold.category.state == 'value'
    assert gold.category.value == category
    from decimal import Decimal
    assert Decimal(gold.total.value) == Decimal(str(total))
    from tools.receipt_training.evaluator import evaluate_field
    for field in f:
        assert evaluate_field(field, getattr(gold,field), getattr(p,field)).outcome == 'CORRECT'


def test_queue_progress_resume_skip(dataset):
    original = cases(dataset)
    assert [c.address.receipt_id for c in original] == ['r_000001','r_000002','r_000003']
    assert review.progress(original) == dict(selected=3, reviewed=0, incomplete=0, unreviewed=3)
    assert review.next_address(review.queue(original)) == original[0].address
    assert review.next_address(original, original[0].address) == original[1].address
    assert review.next_address(original, original[-1].address) is None
    assert store.list_gold_revisions(dataset, original[0].address.receipt_id) == []
    save(dataset)
    partial = review.prediction_fields(original[1].prediction.prediction)
    partial['merchant'] = dict(state='unreviewed')
    store.store_gold_revision(dataset, ReceiptGold(receipt_id=original[1].address.receipt_id,
        gold_revision=1, created_at=STAMP, source_image_sha256=original[1].source.source_image_sha256, **partial))
    reloaded = cases(dataset)
    assert [c.state for c in reloaded] == ['reviewed','incomplete','unreviewed']
    assert review.progress(reloaded) == dict(selected=3, reviewed=1, incomplete=1, unreviewed=1)
    assert review.next_address(review.queue(reloaded)) == reloaded[1].address
    assert review.queue(reloaded,'Reviewed') == [reloaded[0]]
    assert review.queue(reloaded,'All') == reloaded
    assert review.initial_fields(reloaded[1])['merchant']['value'] == 'ALDI'


def test_revisions_and_semantic_noop(dataset):
    first, changed = save(dataset)
    assert changed and first.gold_revision == 1
    assert first.source_image_sha256 == cases(dataset)[0].source.source_image_sha256
    old_path = dataset/'receipts/r_000001/gold/gold_0001.json'
    old_bytes, old_time = old_path.read_bytes(), old_path.stat().st_mtime_ns
    fields = review.initial_fields(cases(dataset)[0])
    fields['merchant']['value'] = 'LIDL'
    second, changed = save(dataset, fields=fields)
    assert changed and second.gold_revision == 2
    assert review.initial_fields(cases(dataset)[0])['merchant']['value'] == 'LIDL'
    assert (old_path.read_bytes(),old_path.stat().st_mtime_ns) == (old_bytes,old_time)
    fields['total']['value'] = '23.4700'
    same, changed = save(dataset, fields=fields)
    assert not changed and same.gold_revision == 2
    assert store.list_gold_revisions(dataset,'r_000001') == [1,2]


@pytest.mark.parametrize('field,entry',[
    ('merchant',dict(state='value',value='  ')),
    ('category',dict(state='value',value='')),
    ('date',dict(state='value',value='2025-2-03')),
    ('date',dict(state='value',value='2025-02-30')),
    ('total',dict(state='value',value='NaN')),
    ('total',dict(state='value',value='1e2')),
    ('total',dict(state='value',value='1,25')),
    ('total',dict(state='value',value=1.25)),
    ('merchant',dict(state='unknown',value='ALDI')),
    ('merchant',dict(state='unreviewed')),
])
def test_invalid_save_rejected(dataset,field,entry):
    c = cases(dataset)[0]
    fields = review.initial_fields(c); fields[field] = entry
    with pytest.raises(ValueError): save(dataset,c,fields)
    assert store.list_gold_revisions(dataset,c.address.receipt_id) == []


def test_unknown_reviewer_and_source(dataset):
    c = cases(dataset)[0]
    fields = {f:dict(state='unknown') for f in ('merchant','date','total','category')}
    gold, changed = review.save_review(dataset,'baseline',c.address,fields,reviewer='nastya')
    assert changed and gold.reviewer == 'nastya' and gold.reviewed_at.tzinfo is not None
    assert review.review_state(gold) == 'reviewed'


@pytest.mark.parametrize('damage',['missing','processed','source','marker','prediction'])
def test_preflight_fail_closed(dataset,damage):
    c = cases(dataset)[0]
    if damage in ('missing','prediction'):
        path = dataset/'runs/baseline/predictions'/c.address.receipt_id/(c.address.snapshot_id+'.json')
    elif damage == 'processed':
        path = dataset/'receipts'/c.address.receipt_id/'processed'/(c.snapshot.processed_image_sha256+'.bin')
    elif damage == 'source':
        path = dataset/'receipts'/c.address.receipt_id/'source'/c.source.stored_filename
    else:
        path = dataset/'dataset.json'
    if damage == 'missing': path.unlink()
    else: path.write_bytes(b'corrupt')
    with pytest.raises((ValueError,OSError), match='Run incomplete: 1 predictions missing' if damage=='missing' else None):
        save(dataset,c)
    assert not (dataset/'receipts/r_000001/gold').exists()
    if damage == 'processed':
        with pytest.raises(ValueError): store.load_processed_image_bytes(dataset,c.address.receipt_id,c.address.engine,c.address.snapshot_id)


def test_exact_image_and_ocr(dataset,monkeypatch):
    c = cases(dataset)[0]
    loaded = []
    original = store._load_ocr
    def tracked(*args):
        loaded.append(args)
        return original(*args)
    monkeypatch.setattr(store,'_load_ocr',tracked)
    data = store.load_processed_image_bytes(dataset,c.address.receipt_id,c.address.engine,c.address.snapshot_id)
    assert loaded and data == store.load_source_image_bytes(dataset,c.address.receipt_id)
    assert c.snapshot.ocr.raw_text == 'TOTAL 23,47'


@pytest.mark.parametrize('partial',[False,True])
def test_eval_selection_pending(dataset,tmp_path,partial):
    if partial:
        c = cases(dataset)[0]; f=review.initial_fields(c); f['date']=dict(state='unreviewed')
        store.store_gold_revision(dataset,ReceiptGold(receipt_id=c.address.receipt_id,gold_revision=1,
            created_at=STAMP,source_image_sha256=c.source.source_image_sha256,**f))
    output=tmp_path/'selection.json'
    with pytest.raises(ValueError,match='r_000001 .*incomplete' if partial else 'r_000001 .*unreviewed'):
        review.make_eval_selection(dataset,'baseline',output)
    assert not output.exists()


def test_eval_selection_exact_canonical_write_once(dataset,tmp_path):
    for c in cases(dataset): save(dataset,c)
    c=cases(dataset)[0]; f=review.initial_fields(c); f['merchant']['value']='LIDL'; save(dataset,c,f)
    output=tmp_path/'eval.json'
    selection=review.make_eval_selection(dataset,'baseline',output)
    assert [c.gold_revision for c in selection.cases] == [2,1,1]
    assert output.read_bytes() == canonical_json(selection.model_dump(mode='json'))
    before=output.stat().st_mtime_ns
    review.make_eval_selection(dataset,'baseline',output)
    assert output.stat().st_mtime_ns == before
    c=cases(dataset)[0]; f=review.initial_fields(c); f['merchant']['value']='ALDI'; save(dataset,c,f)
    with pytest.raises(ValueError): review.make_eval_selection(dataset,'baseline',output)
    from tools.receipt_training.cli import main
    assert main(['make-eval-selection','--dataset-root',str(dataset),'--run-id','baseline','--output',str(tmp_path/'cli.json')]) == 0


def test_no_selection(dataset):
    (dataset/'runs/baseline/selection.json').unlink()
    with pytest.raises((ValueError,OSError)): cases(dataset)


@pytest.mark.parametrize('argv',[[],['--dataset-root','/tmp/x'],['--run-id','baseline']])
def test_args_required(argv):
    from tools.receipt_training.review_app import parse_args
    with pytest.raises(SystemExit): parse_args(argv)


def test_streamlit_smoke(dataset):
    from streamlit.testing.v1 import AppTest
    script=f'''from tools.receipt_training.review_app import main
main(['--dataset-root', {str(dataset)!r}, '--run-id', 'baseline'])'''
    app=AppTest.from_string(script).run(timeout=20)
    assert not app.exception
    assert any('Receipt 1 / 3' == s.value for s in app.subheader)
    assert any(t.value == 'TOTAL 23,47' for t in app.text_area)
    app.button[0].click().run(timeout=20)
    assert not app.exception
    assert review.progress(cases(dataset))['reviewed']==1
    assert any('Receipt 2 / 3' == s.value for s in app.subheader)
    # A correction changes just the merchant; other values remain prefilled.
    next(t for t in app.text_input if t.label=='Merchant').set_value('LIDL')
    next(b for b in app.button if b.label=='Save corrections & Next').click().run(timeout=20)
    assert not app.exception
    assert cases(dataset)[1].gold.merchant.value=='LIDL'
    next(b for b in app.button if b.label=='Accept prediction & Next').click().run(timeout=20)
    assert not app.exception and any('Review complete' in s.value for s in app.success)


def test_import_boundary_and_runtime(dataset,tmp_path):
    script = '''
import sys, importlib.abc
class Guard(importlib.abc.MetaPathFinder):
 def find_spec(self, fullname, *args):
  if fullname in ('receipt_parser','receipt_service','db','ocr','ocr_apple','ocr_paddle','merchant_search','sqlite3','tools.receipt_training.batch') or fullname.startswith(('api_','assistant_foundation','tools.receipt_training.runner','tools.receipt_training.evaluator')):
   raise AssertionError('Forbidden import: '+fullname)
sys.meta_path.insert(0,Guard())
import socket, urllib.request
socket.socket=lambda *a,**k: (_ for _ in ()).throw(AssertionError('network'))
urllib.request.urlopen=socket.socket
from mobile_ocr import MobileOCR
MobileOCR.receipt_lines=lambda *a,**k: (_ for _ in ()).throw(AssertionError('grouping'))
from tools.receipt_training import review, store
from tools.receipt_training import review_app
root=sys.argv[1]
cases=review.load_review_run(root,'baseline')
for c in cases:
 store.load_processed_image_bytes(root,c.address.receipt_id,c.address.engine,c.address.snapshot_id)
 review.save_review(root,'baseline',c.address,review.initial_fields(c))
review.make_eval_selection(root,'baseline',sys.argv[2])
'''
    result=subprocess.run([sys.executable,'-c',script,str(dataset),str(tmp_path/'safe.json')],capture_output=True,text=True)
    assert result.returncode==0, result.stderr
    # UI and state helpers only access images through store, never raw dataset paths.
    for module in (review, importlib.import_module('tools.receipt_training.review_app')):
        text=Path(module.__file__).read_text()
        assert '.read_bytes(' not in text and '.read_text(' not in text
        assert 'processed/' not in text and 'gold/' not in text


def test_reviewed_ui_prefill_noop_previous_skip_restart(dataset):
    for c in cases(dataset): save(dataset,c)
    c=cases(dataset)[0]; fields=review.initial_fields(c); fields['merchant']['value']='LIDL'; save(dataset,c,fields)
    from streamlit.testing.v1 import AppTest
    script=f'''from tools.receipt_training.review_app import main
main(['--dataset-root', {str(dataset)!r}, '--run-id', 'baseline'])'''
    app=AppTest.from_string(script).run(timeout=20)
    app.radio[0].set_value('Reviewed').run(timeout=20)
    assert not app.exception
    assert next(t for t in app.text_input if t.label=='Merchant').value=='LIDL'
    next(b for b in app.button if b.label=='Save corrections & Next').click().run(timeout=20)
    assert any(i.value=='No GOLD changes' for i in app.info)
    assert cases(dataset)[0].gold.gold_revision==2
    next(b for b in app.button if b.label=='Previous').click().run(timeout=20)
    assert next(t for t in app.text_input if t.label=='Merchant').value=='LIDL'
    next(b for b in app.button if b.label=='Skip / Next without saving').click().run(timeout=20)
    assert cases(dataset)[0].gold.gold_revision==2
    restarted=AppTest.from_string(script).run(timeout=20)
    assert not restarted.exception and any('3 / 3 reviewed' in s.value for s in restarted.success)


@pytest.mark.parametrize('helper',['load_source_image_bytes','load_processed_image_bytes'])
def test_image_helpers_protected_root(dataset,helper):
    c=cases(dataset)[0]
    args=(c.address.receipt_id,) if helper=='load_source_image_bytes' else (
        c.address.receipt_id,c.address.engine,c.address.snapshot_id)
    with pytest.raises(ValueError,match='outside repository'):
        getattr(store,helper)(Path(__file__).resolve().parents[1],*args)


def test_selection_only_missing_all(dataset):
    for c in cases(dataset):
        (dataset/'runs/baseline/predictions'/c.address.receipt_id/(c.address.snapshot_id+'.json')).unlink()
    with pytest.raises(ValueError,match='Run incomplete: 3 predictions missing'): cases(dataset)


def test_selection_order(dataset):
    original=cases(dataset)
    selection=BatchParseSelection(cases=[c.address for c in reversed(original)])
    store.store_parse_selection(dataset,'reordered',selection)
    for c in original:
        data=c.prediction.model_dump(mode='json'); data['run']['run_id']='reordered'
        store.store_prediction_snapshot(dataset,PredictionSnapshot.model_validate(data))
    assert [c.address for c in review.load_review_run(dataset,'reordered')] == list(reversed([c.address for c in original]))


@pytest.mark.parametrize('helper',['source','processed'])
def test_image_symlink_rejected(dataset,helper,tmp_path):
    c=cases(dataset)[0]
    path=(dataset/'receipts'/c.address.receipt_id/'source'/c.source.stored_filename if helper=='source'
        else dataset/'receipts'/c.address.receipt_id/'processed'/(c.snapshot.processed_image_sha256+'.bin'))
    target=tmp_path/'alias.jpg'; target.write_bytes(path.read_bytes()); path.unlink(); path.symlink_to(target)
    with pytest.raises(ValueError,match='Symlink'):
        if helper=='source': store.load_source_image_bytes(dataset,c.address.receipt_id)
        else: store.load_processed_image_bytes(dataset,c.address.receipt_id,c.address.engine,c.address.snapshot_id)


def test_selection_output_symlink_denied(dataset,tmp_path):
    for c in cases(dataset): save(dataset,c)
    target=tmp_path/'target'; target.write_bytes(b'keep')
    output=tmp_path/'alias'; output.symlink_to(target)
    with pytest.raises(ValueError,match='Symlink'): review.make_eval_selection(dataset,'baseline',output)
    assert target.read_bytes()==b'keep'


def test_args_and_import():
    module=importlib.import_module('tools.receipt_training.review_app')
    args=module.parse_args(['--dataset-root','/tmp/dataset','--run-id','baseline','--reviewer','nastya'])
    assert args.reviewer=='nastya'
    with pytest.raises(ValueError): module.parse_args(['--dataset-root','/tmp/x','--run-id','../bad'])
