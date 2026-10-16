"""RH-4 synthetic stored artifacts; setup never executes a parser or OCR."""
import ast
import json
from pathlib import Path
import subprocess
import sys

import pytest
from tools.receipt_training import evaluator as ev, store
from tools.receipt_training.contracts import FrozenOCRSnapshot, PredictionSnapshot, ReceiptGold, GoldField, GoldTotal
from tools.receipt_training.evaluation_contracts import (
    EvaluationCase, EvaluationSelection, OCRComparisonSelection, Outcome,
    FieldTransition, EvaluationResult, ComparisonResult,
)
from tools.receipt_training.hashing import canonical_json, content_sha256

STAMP = '2026-10-07T10:00:00Z'
RID = 'r_000001'


def change(p, **changes):
    data = p.model_dump(mode='json')
    for dotted, value in changes.items():
        parts = dotted.split('__'); target = data
        for key in parts[:-1]: target = target[key]
        target[parts[-1]] = value
    return type(p).model_validate(data)


@pytest.fixture
def sample(tmp_path):
    root = tmp_path/'dataset'; store.init_dataset(root)
    image = tmp_path/'image.jpg'; image.write_bytes(b'synthetic image')
    store.import_images(root, [image]); source = store.load_receipt_source(root, RID)
    snapshot = FrozenOCRSnapshot.create(receipt_id=RID, source_image_sha256=source.source_image_sha256,
        processed_image_sha256=source.source_image_sha256, created_at=STAMP,
        ocr=dict(engine='apple-vision', platform='ios', raw_text='TOTAL 23,47',
            lines=[dict(order=0,text='TOTAL 23,47',tokens=[],bounding_box=dict(x=.1,y=.1,width=.8,height=.1))]))
    store.store_ocr_snapshot(root, snapshot, image)
    run = dict(run_id='before',created_at=STAMP,source=dict(dirty=True,bundle_sha256='a'*64),
        runtime=dict(python_version='3.13',pydantic_version='2',unicode_version='15',
            decimal_precision=28,decimal_rounding='ROUND_HALF_EVEN',decimal_traps={'InvalidOperation':True}),
        preprocessing=dict(identifier='preprocess-v1',bundle_sha256='a'*64),
        inputs=dict(requested_context=None,detected_context=dict(language=None,country=None),
            effective_context=dict(language=None,country=None),fallback_date=None))
    prediction = PredictionSnapshot(receipt_id=RID,ocr_snapshot_id=snapshot.snapshot_id,
        ocr_snapshot_sha256=snapshot.snapshot_sha256,created_at=STAMP,run=run,
        prediction=dict(merchant='ALDI',date='2026-10-07',category='other',total=23.47))
    store.store_prediction_snapshot(root, prediction)
    gold = ReceiptGold(receipt_id=RID,gold_revision=1,created_at=STAMP,source_image_sha256=source.source_image_sha256,
        merchant=dict(state='value',value='ALDI'),date=dict(state='value',value='2026-10-07'),
        total=dict(state='value',value='23.4700'),category=dict(state='value',value='other'))
    store.store_gold_revision(root, gold)
    return root, snapshot, prediction, gold


def selection(sample, revision=1):
    return EvaluationSelection(cases=[dict(receipt_id=RID,snapshot_id=sample[1].snapshot_id,gold_revision=revision)])


def evaluate(sample, **kw):
    return ev.evaluate_run(sample[0], 'before', selection(sample), **kw)


def other_prediction(sample, **changes):
    p = change(sample[2], run__run_id='after', **changes)
    store.store_prediction_snapshot(sample[0],p)
    return p


def ocr_selection(sample):
    root, snapshot, p, gold = sample
    values = snapshot.model_dump(mode='json'); values.pop('snapshot_id')
    values['ocr']['engine']='ml-kit'; values['ocr']['platform']='android'
    second = FrozenOCRSnapshot.create(**values)
    store.store_ocr_snapshot(root,second,root/'receipts'/RID/'source/image.jpg')
    other_prediction(sample,ocr_snapshot_id=second.snapshot_id,ocr_snapshot_sha256=second.snapshot_sha256)
    return OCRComparisonSelection(cases=[dict(receipt_id=RID,before_snapshot_id=snapshot.snapshot_id,
        after_snapshot_id=second.snapshot_id,gold_revision=1)])


@pytest.mark.parametrize('field,state,expected,predicted,outcome',[
    ('merchant','unreviewed',None,'ALDI','UNSCORED'),
    ('merchant','value','ALDI','ALDI','CORRECT'),
    ('merchant','value','ALDI','aldi','WRONG'),
    ('merchant','value','ALDI','ALDI ','WRONG'),
    ('merchant','value','ALDI','Не найдено','UNKNOWN'),
    ('merchant','unknown',None,'Не найдено','CORRECT'),
    ('merchant','unknown',None,'ALDI','WRONG'),
    ('date','value','2026-10-07',None,'UNKNOWN'),
    ('date','unknown',None,None,'CORRECT'),
    ('date','value','2026-10-07','2026-10-07','CORRECT'),
    ('date','value','2026-10-07','2026-10-08','WRONG'),
    ('category','value','other','other','CORRECT'),
    ('category','unknown',None,'other','WRONG'),
    ('category','value','Other','other','WRONG'),
    ('total','value','0',0.0,'CORRECT'),
    ('total','unknown',None,0.0,'WRONG'),
    ('total','value','23.4700',23.47,'CORRECT'),
    ('total','value','23.47',23.470001,'WRONG'),
    ('total','unreviewed',None,0.0,'UNSCORED'),
])
def test_field_semantics(field,state,expected,predicted,outcome):
    model = GoldTotal if field == 'total' else GoldField
    value = ev.evaluate_field(field,model(state=state,value=expected),predicted)
    assert value.outcome == outcome and value.predicted == predicted and value.expected == expected


@pytest.mark.parametrize('state',['unreviewed','unknown','value'])
def test_aggregate(sample,state):
    gold = change(sample[3],gold_revision=2,merchant={'state':state,**({'value':'ALDI'} if state=='value' else {})})
    store.store_gold_revision(sample[0],gold)
    result=ev.evaluate_run(sample[0],'before',selection(sample,2))
    m=result.metrics['merchant']
    assert m.reviewed == (0 if state=='unreviewed' else 1)
    assert m.unscored == (1 if state=='unreviewed' else 0)
    assert m.correct == (1 if state=='value' else 0)
    assert m.wrong == (1 if state=='unknown' else 0) and m.unknown==0
    assert m.correct_rate == (None if state=='unreviewed' else (1.0 if state=='value' else 0.0))


def test_aggregate_mixed_exact(sample):
    result=evaluate(sample)
    cases=[result.cases[0]]
    for outcome in ('WRONG','UNKNOWN','UNSCORED'):
        changes = dict(merchant__outcome=outcome)
        if outcome == 'UNSCORED': changes.update(merchant__gold_state='unreviewed', merchant__expected=None)
        cases.append(change(result.cases[0],**changes))
    m=ev.aggregate(cases)['merchant']
    assert m.model_dump()==dict(reviewed=3,correct=1,wrong=1,unknown=1,unscored=1,correct_rate=1/3)


def test_explicit_revision_and_hashes(sample,monkeypatch):
    def deny(*a,**k): raise AssertionError('latest forbidden')
    monkeypatch.setattr(store,'load_latest_gold',deny)
    store.store_gold_revision(sample[0],change(sample[3],gold_revision=2,merchant__value='LIDL'))
    result=evaluate(sample)
    case=result.cases[0]
    assert case.gold_revision==1 and case.merchant.outcome=='CORRECT'
    assert case.gold_sha256==content_sha256(sample[3].model_dump(mode='json'))
    assert case.prediction_sha256==content_sha256(sample[2].model_dump(mode='json'))
    with pytest.raises(ValueError): ev.evaluate_run(sample[0],'before',selection(sample,3))
    with pytest.raises(ValueError): EvaluationCase(receipt_id=RID,snapshot_id=sample[1].snapshot_id)


@pytest.mark.parametrize('damage',['gold_json','gold_receipt','gold_source','prediction_json','prediction_receipt','prediction_run'])
def test_invalid_input_binding(sample,damage):
    root,snapshot,p,gold=sample
    if damage.startswith('gold'):
        path=root/'receipts'/RID/'gold/gold_0001.json'; data=gold.model_dump(mode='json')
    else:
        path=root/'runs/before/predictions'/RID/(snapshot.snapshot_id+'.json'); data=p.model_dump(mode='json')
    if damage.endswith('json'): path.write_bytes(b'bad')
    else:
        if damage.endswith('receipt'): data['receipt_id']='r_000002'
        if damage.endswith('source'): data['source_image_sha256']='b'*64
        if damage.endswith('run'): data['run']['run_id']='other'
        path.write_bytes(canonical_json(data))
    with pytest.raises(ValueError): evaluate(sample)


@pytest.mark.parametrize('before,after,bucket',[
    ('WRONG','CORRECT','improved_receipts'),('UNKNOWN','CORRECT','improved_receipts'),
    ('CORRECT','WRONG','regressed_receipts'),('CORRECT','UNKNOWN','regressed_receipts'),
    ('WRONG','UNKNOWN','safer_abstention_receipts'),('UNKNOWN','WRONG','unsafe_regression_receipts'),
    ('CORRECT','CORRECT',None),('WRONG','WRONG',None),('UNKNOWN','UNKNOWN',None),
])
def test_transition_matrix(sample,before,after,bucket):
    values={'CORRECT':'ALDI','WRONG':'LIDL','UNKNOWN':'Не найдено'}
    # Distinct runs, synthetic predictions only.
    bp=change(sample[2],run__run_id='b',prediction__merchant=values[before])
    ap=change(sample[2],run__run_id='a',prediction__merchant=values[after])
    store.store_prediction_snapshot(sample[0],bp); store.store_prediction_snapshot(sample[0],ap)
    result=ev.compare_runs(sample[0],'b','a',selection(sample),'parser_ab')
    m=result.metrics['merchant']
    assert m.transitions[before+'->'+after]==1 and sum(m.transitions.values())==1
    assert m.changed_receipts==([RID] if before!=after else [])
    for name in ('improved_receipts','regressed_receipts','safer_abstention_receipts','unsafe_regression_receipts'):
        assert getattr(m,name)==([RID] if bucket==name else [])
    assert result.fields['merchant'][0].before_snapshot_id==sample[1].snapshot_id


def test_unscored_no_transition(sample):
    store.store_gold_revision(sample[0],change(sample[3],gold_revision=2,merchant={'state':'unreviewed'}))
    other_prediction(sample,prediction__merchant='LIDL')
    result=ev.compare_runs(sample[0],'before','after',selection(sample,2),'parser_ab')
    assert result.fields['merchant']==[] and sum(result.metrics['merchant'].transitions.values())==0
    assert result.metrics['merchant'].changed_receipts==[]


def test_parser_bundle_change_allowed(sample):
    other_prediction(sample,run__source__bundle_sha256='b'*64,run__preprocessing__bundle_sha256='c'*64)
    assert ev.compare_runs(sample[0],'before','after',selection(sample),'parser_ab').status=='COMPARABLE'


def test_parser_different_snapshot_rejected(sample):
    selected=ocr_selection(sample)
    with pytest.raises(ValueError): ev.compare_runs(sample[0],'before','after',selected,'parser_ab')
    # Even one selected snapshot cannot silently fall back to another run snapshot.
    with pytest.raises(ValueError): ev.compare_runs(sample[0],'before','after',selection(sample),'parser_ab')


def test_ocr_context_differences_allowed(sample):
    selected=ocr_selection(sample)
    p=store.load_prediction_snapshot(sample[0],'after',RID,selected.cases[0].after_snapshot_id)
    p=change(p,run__run_id='context',run__inputs__detected_context={'language':'en','country':'US'},
        run__inputs__effective_context={'language':'en','country':'US'},run__source__dirty=False,run__source__git_head='b'*40)
    store.store_prediction_snapshot(sample[0],p)
    result=ev.compare_runs(sample[0],'before','context',selected,'ocr_ab')
    assert result.status=='COMPARABLE' and result.before.cases[0].gold_sha256==result.after.cases[0].gold_sha256
    assert store.validate_dataset(sample[0]).valid


@pytest.mark.parametrize('field,value',[
    ('source__bundle_sha256','b'*64),('preprocessing__bundle_sha256','b'*64),
    ('preprocessing__identifier','different'),('runtime__python_version','different'),
    ('runtime__decimal_precision',30),('inputs__requested_context',{'language':'en','country':None}),
    ('inputs__fallback_date','2026-01-01'),
])
def test_ocr_incompatible(sample,field,value):
    selected=ocr_selection(sample)
    p=store.load_prediction_snapshot(sample[0],'after',RID,selected.cases[0].after_snapshot_id)
    p=change(p,run__run_id='changed',**{'run__'+field:value}); store.store_prediction_snapshot(sample[0],p)
    result=ev.compare_runs(sample[0],'before','changed',selected,'ocr_ab')
    assert result.status=='NOT_COMPARABLE' and result.reasons and not result.metrics and not result.fields
    assert store.validate_dataset(sample[0]).valid


def test_ocr_processed_image_incompatible(sample,tmp_path):
    selected=ocr_selection(sample)
    root=sample[0]; processed=tmp_path/'processed.bin'; processed.write_bytes(b'another processed image')
    values=sample[1].model_dump(mode='json'); values.pop('snapshot_id')
    import hashlib
    values['processed_image_sha256']=hashlib.sha256(processed.read_bytes()).hexdigest()
    snap=FrozenOCRSnapshot.create(**values); store.store_ocr_snapshot(root,snap,processed)
    p=change(sample[2],run__run_id='processed',ocr_snapshot_id=snap.snapshot_id,ocr_snapshot_sha256=snap.snapshot_sha256)
    store.store_prediction_snapshot(root,p)
    selected=OCRComparisonSelection(cases=[dict(receipt_id=RID,before_snapshot_id=sample[1].snapshot_id,
        after_snapshot_id=snap.snapshot_id,gold_revision=1)])
    assert ev.compare_runs(root,'before','processed',selected,'ocr_ab').status=='NOT_COMPARABLE'


@pytest.mark.parametrize('field,value',[('runtime__unicode_version','changed'),
    ('inputs__effective_context',{'language':'en','country':None}),('inputs__fallback_date','2026-01-01')])
def test_parser_input_incompatible(sample,field,value):
    other_prediction(sample,**{'run__'+field:value})
    assert ev.compare_runs(sample[0],'before','after',selection(sample),'parser_ab').status=='NOT_COMPARABLE'


def test_storage_canonical_idempotent_conflict(sample):
    result=evaluate(sample,evaluation_id='fixed'); root=sample[0]
    folder=root/'evaluations/fixed'
    assert (folder/'result.json').read_bytes()==canonical_json(result.model_dump(mode='json'))
    assert (folder/'selection.json').read_bytes()==canonical_json(selection(sample).model_dump(mode='json'))
    assert evaluate(sample,evaluation_id='fixed')==result
    assert store.store_evaluation(root,selection(sample),result)==result
    different=change(result, evaluation_id='fixed', cases=[change(result.cases[0],gold_sha256='b'*64).model_dump(mode='json')])
    with pytest.raises(ValueError): store.store_evaluation(root,selection(sample),different)
    store.store_gold_revision(root,change(sample[3],gold_revision=2,merchant__value='LIDL'))
    with pytest.raises(ValueError,match='Write-once conflict'):
        ev.evaluate_run(root,'before',selection(sample,2),evaluation_id='fixed')
    assert store.validate_dataset(root).valid


@pytest.mark.parametrize('target',['gold','prediction'])
def test_report_detects_changed_canonical_artifact(sample,target):
    result=evaluate(sample)
    root,snapshot,p,gold=sample
    if target=='gold':
        path=root/'receipts'/RID/'gold/gold_0001.json'; changed=change(gold,merchant__value='LIDL')
    else:
        path=root/'runs/before/predictions'/RID/(snapshot.snapshot_id+'.json'); changed=change(p,prediction__merchant='LIDL')
    path.write_bytes(canonical_json(changed.model_dump(mode='json')))
    with pytest.raises(ValueError,match='hash mismatch'): store.load_evaluation(root,result.evaluation_id)
    assert not store.validate_dataset(root).valid


@pytest.mark.parametrize('damage',['gold_hash','prediction_hash','receipt','snapshot','revision','id','selection','noncanonical','extra','symlink'])
def test_report_corruption_validator(sample,damage):
    result=evaluate(sample,evaluation_id='report'); root=sample[0]; folder=root/'evaluations/report'
    data=result.model_dump(mode='json'); path=folder/'result.json'
    if damage=='gold_hash': data['cases'][0]['gold_sha256']='b'*64
    elif damage=='prediction_hash': data['cases'][0]['prediction_sha256']='b'*64
    elif damage=='receipt': data['cases'][0]['receipt_id']='r_000002'
    elif damage=='snapshot': data['cases'][0]['snapshot_id']='ocr_'+'b'*64
    elif damage=='revision': data['cases'][0]['gold_revision']=2
    elif damage=='id': data['evaluation_id']='different'
    elif damage=='selection':
        selected=selection(sample,2); (folder/'selection.json').write_bytes(canonical_json(selected.model_dump(mode='json')))
    elif damage=='extra': (folder/'latest.json').write_bytes(b'{}')
    elif damage=='symlink':
        backup=root/'saved.json'; backup.write_bytes(path.read_bytes()); path.unlink(); path.symlink_to(backup)
    if damage=='noncanonical': path.write_text(json.dumps(data,indent=2))
    elif damage not in ('selection','extra','symlink'): path.write_bytes(canonical_json(data))
    assert not store.validate_dataset(root).valid


@pytest.mark.parametrize('identity',['','../bad','a/b','a\\b','..','a..b','é'])
def test_safe_ids(sample,identity):
    with pytest.raises(ValueError): evaluate(sample,evaluation_id=identity)
    other_prediction(sample)
    with pytest.raises(ValueError): ev.compare_runs(sample[0],'before','after',selection(sample),'parser_ab',comparison_id=identity)


def test_cli_evaluate_compare(sample):
    other_prediction(sample,prediction__merchant='LIDL')
    path=sample[0].parent/'selection.json'; path.write_text(selection(sample).model_dump_json())
    base=[sys.executable,'-m','tools.receipt_training.cli']
    for command,args in [('evaluate',['--run-id','before']),('compare',['--before-run','before','--after-run','after','--mode','parser_ab'])]:
        process=subprocess.run(base+[command,'--dataset-root',str(sample[0]),'--selection',str(path)]+args,capture_output=True,text=True)
        assert process.returncode==0,process.stderr+process.stdout
        data=json.loads(process.stdout)
        if command=='evaluate': assert data['metrics']['merchant']['correct']==1
        else: assert data['metrics']['merchant']['regressed_receipts']==[RID]
    path.write_text('{"cases":[{"receipt_id":"r_000001"}]}')
    process=subprocess.run(base+['evaluate','--dataset-root',str(sample[0]),'--selection',str(path),'--run-id','before'],capture_output=True,text=True)
    assert process.returncode==1


def test_validator_never_rescores(sample,monkeypatch):
    evaluate(sample); other_prediction(sample)
    ev.compare_runs(sample[0],'before','after',selection(sample),'parser_ab')
    def deny(*a,**k): raise AssertionError('rescore forbidden')
    for name in ('evaluate_run','compare_runs','evaluate_field','aggregate','_evaluate','transition_metrics'):
        monkeypatch.setattr(ev,name,deny)
    assert store.validate_dataset(sample[0]).valid


def test_evaluator_runtime_denial(sample,monkeypatch):
    import socket, sqlite3, urllib.request
    from mobile_ocr import MobileOCR
    def deny(*a,**k): raise AssertionError('forbidden execution')
    for obj,name in [(socket,'socket'),(socket,'create_connection'),(sqlite3,'connect'),
                     (urllib.request,'urlopen'),(MobileOCR,'receipt_lines'),(store,'load_latest_gold')]:
        monkeypatch.setattr(obj,name,deny)
    other_prediction(sample)
    assert evaluate(sample).metrics['total'].correct==1
    assert ev.compare_runs(sample[0],'before','after',selection(sample),'parser_ab').status=='COMPARABLE'


def test_fresh_import_and_execution_denial(sample):
    selected=ocr_selection(sample)
    code=f'''
import importlib.abc,sys,socket,sqlite3,urllib.request
class Deny(importlib.abc.MetaPathFinder):
    def find_spec(self,fullname,path=None,target=None):
        if fullname in {{'receipt_parser','receipt_context','receipt_service','db','merchant_search','ocr'}} or fullname.startswith(('api_','assistant_foundation','ocr_apple','ocr_paddle','providers')):
            raise AssertionError(fullname)
sys.meta_path.insert(0,Deny())
def deny(*a,**k): raise AssertionError('forbidden call')
socket.socket=socket.create_connection=sqlite3.connect=urllib.request.urlopen=deny
from mobile_ocr import MobileOCR
MobileOCR.receipt_lines=deny
from tools.receipt_training.evaluator import evaluate_run,compare_runs
evaluate_run({str(sample[0])!r},'before',{selection(sample).model_dump(mode='json')!r})
compare_runs({str(sample[0])!r},'before','after',{selected.model_dump(mode='json')!r},'ocr_ab')
'''
    result=subprocess.run([sys.executable,'-c',code],capture_output=True,text=True)
    assert result.returncode==0,result.stderr


def test_architecture_no_runner_feedback():
    root=Path(__file__).resolve().parents[1]
    source=(root/'tools/receipt_training/evaluator.py').read_text()
    imports=[]
    for node in ast.walk(ast.parse(source)):
        if isinstance(node,ast.Import): imports.extend(a.name for a in node.names)
        if isinstance(node,ast.ImportFrom): imports.append(node.module or '')
    assert set(imports)<= {'decimal','uuid','', 'evaluation_contracts','hashing','semantics'}
    assert 'runner' not in source and 'receipt_lines' not in source
    runner=(root/'tools/receipt_training/runner.py').read_text()
    names = [n.id for n in ast.walk(ast.parse(runner)) if isinstance(n, ast.Name)]
    imports = [n.module or '' for n in ast.walk(ast.parse(runner)) if isinstance(n, ast.ImportFrom)]
    assert not any('gold' in n.lower() or 'evaluator' in n for n in names + imports)


def test_selection_strict_and_mode(sample):
    for payload in [dict(cases=[]),dict(cases=selection(sample).model_dump(mode='json')['cases']*2),
        dict(cases=[dict(receipt_id=RID,snapshot_id=sample[1].snapshot_id,gold_revision=True)]),
        dict(cases=[dict(receipt_id=RID,snapshot_id=sample[1].snapshot_id,gold_revision=1,latest=True)])]:
        with pytest.raises(ValueError): EvaluationSelection.model_validate(payload)
    with pytest.raises(ValueError): ev.compare_runs(sample[0],'before','before',selection(sample),'mixed')


def test_ocr_same_snapshot_allowed(sample):
    other_prediction(sample)
    selected=OCRComparisonSelection(cases=[dict(receipt_id=RID,before_snapshot_id=sample[1].snapshot_id,
        after_snapshot_id=sample[1].snapshot_id,gold_revision=1)])
    assert ev.compare_runs(sample[0],'before','after',selected,'ocr_ab').status=='COMPARABLE'


def test_cli_ocr_ab_and_comparison_write_once(sample):
    selected=ocr_selection(sample)
    result=ev.compare_runs(sample[0],'before','after',selected,'ocr_ab',comparison_id='fixed')
    folder=sample[0]/'evaluations/fixed'
    assert (folder/'comparison.json').read_bytes()==canonical_json(result.model_dump(mode='json'))
    assert ev.compare_runs(sample[0],'before','after',selected,'ocr_ab',comparison_id='fixed')==result
    with pytest.raises(ValueError): ev.evaluate_run(sample[0],'before',selection(sample),evaluation_id='fixed')
    path=sample[0].parent/'ocr-selection.json'; path.write_text(selected.model_dump_json())
    process=subprocess.run([sys.executable,'-m','tools.receipt_training.cli','compare','--dataset-root',str(sample[0]),
        '--before-run','before','--after-run','after','--selection',str(path),'--mode','ocr_ab'],capture_output=True,text=True)
    assert process.returncode==0,process.stderr+process.stdout
    assert json.loads(process.stdout)['status']=='COMPARABLE'


@pytest.mark.parametrize('damage',['metric','transition','bucket','gold_binding'])
def test_comparison_structural_corruption(sample,damage):
    other_prediction(sample,prediction__merchant='LIDL')
    result=ev.compare_runs(sample[0],'before','after',selection(sample),'parser_ab',comparison_id='report')
    path=sample[0]/'evaluations/report/comparison.json'; data=result.model_dump(mode='json')
    if damage=='metric': data['before']['metrics']['merchant'].update(correct=0,wrong=1,correct_rate=0)
    elif damage=='transition': data['fields']['merchant'][0]['receipt_id']='r_000002'
    elif damage=='bucket': data['metrics']['merchant']['regressed_receipts']=[]
    else: data['after']['cases'][0]['gold_sha256']='b'*64
    path.write_bytes(canonical_json(data))
    assert not store.validate_dataset(sample[0]).valid


def test_gold_loaded_only_after_prediction(sample,monkeypatch):
    def deny(*a,**k): raise AssertionError('GOLD before prediction')
    monkeypatch.setattr(store,'load_gold_revision',deny)
    with pytest.raises(ValueError): ev.evaluate_run(sample[0],'missing-run',selection(sample))
    with pytest.raises(TypeError):
        from tools.receipt_training.runner import run_receipt_parser
        run_receipt_parser(sample[0],RID,engine='apple-vision',snapshot_id=sample[1].snapshot_id,gold=sample[3])
