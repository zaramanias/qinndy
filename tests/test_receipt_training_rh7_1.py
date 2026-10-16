"""RH-7.1 synthetic policy and blind annotation regression checks."""
from dataclasses import replace
import hashlib
from pathlib import Path

import pytest
from categories import CANONICAL_CATEGORIES
from tools.receipt_training import review, splits, store
from tools.receipt_training.contracts import ReceiptGold, FrozenOCRSnapshot, PredictionSnapshot
from tools.receipt_training.cli import main
from test_receipt_training_rh7 import dataset, STAMP, cases, save


def policy(root, percent=20, forced=()):
    return splits.init_split_policy(root, 'split_v1', percent, forced, seed='qinndy-receipt-holdout-v1')


def app_for(root, group):
    from streamlit.testing.v1 import AppTest
    app = AppTest.from_string(f'''from tools.receipt_training.review_app import main
main(['--dataset-root', {str(root)!r}, '--run-id', 'baseline', '--split-id', 'split_v1'])''').run(timeout=20)
    next(r for r in app.radio if r.label == 'Split').set_value(group).run(timeout=20)
    assert not app.exception
    return app


def test_taxonomy_current_rules_and_ui(dataset):
    from category_rules import common, es, en, ru
    assert review.category_options() == CANONICAL_CATEGORIES
    assert 'other' in review.category_options() and 'clothings' not in review.category_options()
    for pack in (common, es, en, ru):
        assert {r[2] for r in pack.RULES} <= set(CANONICAL_CATEGORIES)
    policy(dataset, 0)
    app = app_for(dataset, 'Development')
    assert tuple(app.selectbox[0].options) == CANONICAL_CATEGORIES
    assert app.selectbox[0].value == 'other'
    assert any(b.label == 'Accept prediction & Next' and not b.disabled for b in app.button)
    assert any(t.label == 'Merchant' and t.value == 'ALDI' for t in app.text_input)


def test_invalid_old_gold_explicit_warning_and_revision(dataset):
    c = cases(dataset)[0]
    fields = review.initial_fields(c)
    fields['category']['value'] = 'clothings'
    old = ReceiptGold(receipt_id=c.address.receipt_id, gold_revision=1, source_image_sha256=c.source.source_image_sha256,
                      created_at=STAMP, **fields)
    store.store_gold_revision(dataset, old)
    old_path = dataset/'receipts/r_000001/gold/gold_0001.json'
    before = old_path.read_bytes(), old_path.stat().st_mtime_ns
    policy(dataset, 0)
    app = app_for(dataset, 'Development')
    next(r for r in app.radio if r.label == 'Queue').set_value('Reviewed').run(timeout=20)
    assert any('clothings' in w.value for w in app.warning)
    assert app.selectbox[0].value is None
    app.selectbox[0].set_value('clothing')
    next(b for b in app.button if b.label == 'Save corrections & Next').click().run(timeout=20)
    assert store.load_latest_gold(dataset,c.address.receipt_id).category.value == 'clothing'
    assert store.load_latest_gold(dataset,c.address.receipt_id).gold_revision == 2
    assert before == (old_path.read_bytes(), old_path.stat().st_mtime_ns)


def test_invalid_prediction_manual_choice(dataset):
    c = cases(dataset)[0]
    prediction = c.prediction.model_copy(update={'prediction': c.prediction.prediction.model_copy(update={'category':'clothings'})})
    unusual = replace(c, prediction=prediction)
    assert 'clothings' in review.category_warning(review.initial_fields(unusual))
    assert not review.can_accept_prediction(unusual)
    with pytest.raises(ValueError, match='canonical'):
        review.save_review(dataset,'baseline',c.address,review.initial_fields(unusual))


def test_policy_write_once_and_cli(dataset,capsys):
    p = policy(dataset, forced=['r_000001'])
    path=dataset/'splits/split_v1.json'
    before=path.read_bytes(),path.stat().st_mtime_ns
    assert splits.load_split_policy(dataset,'split_v1') == p
    assert splits.store_split_policy(dataset,p) == p
    assert policy(dataset,forced=['r_000001']) == p
    assert before == (path.read_bytes(),path.stat().st_mtime_ns)
    with pytest.raises(ValueError,match='Write-once'):
        policy(dataset,21,forced=['r_000001'])
    assert store.validate_dataset(dataset).valid
    assert main(['split-status','--dataset-root',str(dataset),'--split-id','split_v1']) == 0
    assert '"total": 3' in capsys.readouterr().out
    assert main(['init-split','--dataset-root',str(dataset),'--split-id','split_v1',
                 '--holdout-percent','20','--seed',p.seed,'--force-development','r_000001']) == 0
    assert main(['init-split','--dataset-root',str(dataset),'--split-id','split_v1','--holdout-percent','21']) == 1


def test_first_five_forced_are_data(dataset,tmp_path):
    for i in range(3,5):
        path=tmp_path/f'extra{i}.jpg'; path.write_bytes(f'extra{i}'.encode())
        store.import_images(dataset,[path])
    ids=[f'r_{i:06d}' for i in range(1,6)]
    policy(dataset,100,ids)
    assert [r['split'] for r in splits.list_receipts_by_split(dataset,'split_v1')] == ['development']*5
    assert all(rid not in Path(splits.__file__).read_text() for rid in ids)


@pytest.mark.parametrize('percent',[0,1,20,99,100])
def test_algorithm_exact_boundaries(dataset,percent):
    policy(dataset,percent)
    for c in cases(dataset):
        h=c.source.source_image_sha256
        expected=int(hashlib.sha256(('qinndy-receipt-holdout-v1:'+h).encode()).hexdigest(),16)%100
        assert splits.source_bucket('qinndy-receipt-holdout-v1',h) == expected
        assert splits.classify_receipt_split(dataset,c.address.receipt_id,'split_v1') == ('holdout' if expected<percent else 'development')
    # All boundary buckets exercised deterministically, without statistical assertions.
    hashes={}
    for i in range(10000):
        h=hashlib.sha256(str(i).encode()).hexdigest()
        hashes.setdefault(splits.source_bucket('boundary',h),h)
        if len(hashes)==100: break
    assert len(hashes)==100
    for bucket,h in hashes.items():
        assert splits.source_bucket('boundary',h)==bucket
        assert (bucket<percent)==(splits.source_bucket('boundary',h)<percent)


def test_assignment_independent_of_gold_ocr_run(dataset):
    policy(dataset)
    before=splits.list_receipts_by_split(dataset,'split_v1')
    for c in cases(dataset):
        save(dataset,c)
        fields=review.initial_fields(c);fields['merchant']['value']='LIDL';save(dataset,c,fields)
        snapshot=c.snapshot.model_dump(exclude={'snapshot_id'},mode='json')
        snapshot['capture']['engine_version']='another-version'
        new=FrozenOCRSnapshot.create(**snapshot)
        processed=dataset/'receipts'/c.address.receipt_id/'source'/c.source.stored_filename
        store.store_ocr_snapshot(dataset,new,processed)
        data=c.prediction.model_dump(mode='json');data['run']['run_id']='another-run'
        data['run']['source']['bundle_sha256']='b'*64
        store.store_prediction_snapshot(dataset,PredictionSnapshot.model_validate(data))
    assert before==splits.list_receipts_by_split(dataset,'split_v1')
    assert before==splits.list_receipts_by_split(dataset,'split_v1')


def test_holdout_rendering_state_and_complete_save(dataset):
    policy(dataset,100)
    blind=review.load_review_run(dataset,'baseline','split_v1')
    assert all(c.prediction is None and c.split=='holdout' for c in blind)
    assert not review.can_accept_prediction(blind[0])
    assert review.initial_fields(blind[0])=={f:dict(state='value',value=None) for f in ('merchant','date','total','category')}
    app=app_for(dataset,'Holdout')
    assert len(app.json)==0
    assert app.selectbox[0].value is None
    assert not any(b.label=='Accept prediction & Next' for b in app.button)
    assert all(t.value=='' for t in app.text_input if t.label in ('Merchant','Date','Total'))
    next(b for b in app.button if b.label=='Save corrections & Next').click().run(timeout=20)
    assert app.error and store.load_latest_gold(dataset,'r_000001') is None
    for label,value in [('Merchant','HUMAN'),('Date','2026-01-02'),('Total','10.00')]:
        next(t for t in app.text_input if t.label==label).set_value(value)
    app.selectbox[0].set_value('clothing')
    next(b for b in app.button if b.label=='Save corrections & Next').click().run(timeout=20)
    assert not app.exception
    gold=store.load_latest_gold(dataset,'r_000001')
    assert review.review_state(gold)=='reviewed' and gold.merchant.value=='HUMAN'
    rereview=review.load_review_run(dataset,'baseline','split_v1')[0]
    assert review.initial_fields(rereview)['merchant']['value']=='HUMAN' and rereview.prediction is None
    next(r for r in app.radio if r.label=='Queue').set_value('Reviewed').run(timeout=20)
    assert len(app.json)==0 and app.selectbox[0].value=='clothing'
    assert next(t for t in app.text_input if t.label=='Merchant').value=='HUMAN'


def test_unknown_category_disabled(dataset):
    save(dataset,fields={f:dict(state='unknown') for f in ('merchant','date','total','category')})
    policy(dataset,0)
    app=app_for(dataset,'Development')
    next(r for r in app.radio if r.label=='Queue').set_value('Reviewed').run(timeout=20)
    assert app.selectbox[0].disabled
    assert next(r for r in app.radio if r.label=='Category state').value=='UNKNOWN'


def test_filters_and_exact_eval_selection(dataset,tmp_path):
    policy(dataset,100,['r_000001'])
    all_cases=review.load_review_run(dataset,'baseline','split_v1')
    assert len(review.queue(all_cases,'All','Development'))==1
    assert len(review.queue(all_cases,'All','Holdout'))==2
    assert len(review.queue(all_cases,'All','All'))==3
    save(dataset,cases(dataset)[0])
    assert not review.queue(review.load_review_run(dataset,'baseline','split_v1'),'Unreviewed','Development')
    assert len(review.queue(review.load_review_run(dataset,'baseline','split_v1'),'Reviewed','Development'))==1
    dev=review.make_eval_selection(dataset,'baseline',tmp_path/'dev.json','split_v1','development')
    assert [c.receipt_id for c in dev.cases]==['r_000001']
    with pytest.raises(ValueError,match='Missing/incomplete'):
        review.make_eval_selection(dataset,'baseline',tmp_path/'hold.json','split_v1','holdout')
    for c in cases(dataset)[1:]: save(dataset,c)
    c=cases(dataset)[1]; fields=review.initial_fields(c);fields['merchant']['value']='HUMAN';save(dataset,c,fields)
    hold=review.make_eval_selection(dataset,'baseline',tmp_path/'hold.json','split_v1','holdout')
    assert [c.receipt_id for c in hold.cases]==['r_000002','r_000003']
    assert [c.gold_revision for c in hold.cases]==[2,1]
    assert len(review.make_eval_selection(dataset,'baseline',tmp_path/'all.json').cases)==3
    assert main(['make-eval-selection','--dataset-root',str(dataset),'--run-id','baseline','--output',str(tmp_path/'cli.json'),
                 '--split-id','split_v1','--split','holdout'])==0
    with pytest.raises(ValueError): review.make_eval_selection(dataset,'baseline',tmp_path/'bad.json',split='holdout')


@pytest.mark.parametrize('change',[
    {'holdout_percent':True},{'holdout_percent':101},{'holdout_percent':-1},
    {'split_id':'../bad'},{'forced_development_receipts':['r_000001','r_000001']},
    {'forced_development_receipts':['r_000000']},{'seed':''},{'schema_version':True}])
def test_policy_contract_rejections(change):
    with pytest.raises(ValueError):
        splits.SplitPolicy(**(dict(split_id='split_v1',seed='seed',holdout_percent=20,created_at=STAMP)|change))


def test_policy_corruption_and_symlink(dataset,tmp_path):
    policy(dataset)
    path=dataset/'splits/split_v1.json'
    target=tmp_path/'policy';target.write_bytes(path.read_bytes());path.unlink();path.symlink_to(target)
    with pytest.raises(ValueError,match='Symlink'): splits.load_split_policy(dataset,'split_v1')
    assert not store.validate_dataset(dataset).valid


def test_runner_split_boundary():
    from tools.receipt_training import runner, batch
    for module in (runner,batch):
        text=Path(module.__file__).read_text()
        assert 'split' not in text and 'review' not in text
    from tools.receipt_training.contracts import ParserInputs
    with pytest.raises(ValueError): ParserInputs(split_id='split_v1')


def test_fresh_process_offline_blind_policy(dataset,tmp_path):
    import subprocess
    import sys
    script='''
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
MobileOCR.receipt_lines=lambda *a,**k: (_ for _ in ()).throw(AssertionError('OCR execution'))
from tools.receipt_training import splits, review, store, review_app
root=sys.argv[1]
splits.init_split_policy(root,'split_v1',100)
assert all(r['split']=='holdout' for r in splits.list_receipts_by_split(root,'split_v1'))
for c in review.load_review_run(root,'baseline','split_v1'):
 assert c.prediction is None
 assert all(f['value'] is None for f in review.initial_fields(c).values())
 review.save_review(root,'baseline',c.address,{f:dict(state='unknown') for f in ('merchant','date','total','category')})
review.make_eval_selection(root,'baseline',sys.argv[2],'split_v1','holdout')
assert store.validate_dataset(root).valid
'''
    result=subprocess.run([sys.executable,'-c',script,str(dataset),str(tmp_path/'offline.json')],capture_output=True,text=True)
    assert result.returncode==0,result.stderr
