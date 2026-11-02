import ast
from dataclasses import asdict
from decimal import getcontext
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import sys
import unicodedata

import pydantic
import pytest
from receipt_models import ReceiptContext, ReceiptResult
from receipt_context import detect_receipt_context
from receipt_parser import parse_receipt
from mobile_ocr import MobileOCR
from tools.receipt_training import runner, store, source_identity as identity
from tools.receipt_training.contracts import FrozenOCRSnapshot, PredictionSnapshot
from tools.receipt_training.hashing import canonical_json

STAMP='2026-10-07T10:00:00Z'


@pytest.fixture
def sample(tmp_path):
    root=tmp_path/'dataset'; store.init_dataset(root)
    image=tmp_path/'image.heic'; image.write_bytes(b'synthetic')
    store.import_images(root,[image]); source=store.load_receipt_source(root,'r_000001')
    text=['ALDI','Fecha 28/09/2026','TOTAL 23,47','EFECTIVO 23,47','GRACIAS']
    snapshot=FrozenOCRSnapshot.create(receipt_id=source.receipt_id,
        source_image_sha256=source.source_image_sha256, processed_image_sha256=source.source_image_sha256,
        created_at=STAMP, ocr=dict(engine='apple-vision',platform='ios',raw_text='\n'.join(text),
        lines=[dict(order=i,text=t,tokens=[],bounding_box=dict(x=.1,y=.8-i*.12,width=.8,height=.03)) for i,t in enumerate(text)]))
    store.store_ocr_snapshot(root,snapshot,image)
    return root,snapshot


def execute(sample,**kwargs):
    root,snapshot=sample
    return runner.run_receipt_parser(root,snapshot.receipt_id,engine=snapshot.ocr.engine,
                                     snapshot_id=snapshot.snapshot_id,**kwargs)


def artifact_path(root,prediction):
    return root/'runs'/prediction.run.run_id/'predictions'/prediction.receipt_id/(prediction.ocr_snapshot_id+'.json')


def updated(artifact,**changes):
    data=artifact.model_dump(mode='json')
    for dotted,value in changes.items():
        keys=dotted.split('__'); target=data
        for key in keys[:-1]: target=target[key]
        target[keys[-1]]=value
    return PredictionSnapshot.model_validate(data)


def test_production_flow_and_preprocessing(sample,monkeypatch):
    calls=[]; original=MobileOCR.receipt_lines
    def traced(self):
        lines=original(self); calls.append(lines)
        assert lines.geometry['line_sources'] and hasattr(lines,'logo_candidates')
        return lines
    monkeypatch.setattr(MobileOCR,'receipt_lines',traced)
    result=execute(sample)
    snapshot=sample[1]; lines=original(snapshot.ocr); detected=detect_receipt_context(lines)
    assert result.prediction.model_dump()==asdict(parse_receipt(lines,context=detected,merchant_lookup=None))
    assert len(calls)==1
    assert result.ocr_snapshot_id==snapshot.snapshot_id and result.ocr_snapshot_sha256==snapshot.snapshot_sha256
    assert result.run.inputs.fallback_date is None and result.run.inputs.resolver_mode=='disabled'
    assert store.load_prediction_snapshot(sample[0],result.run.run_id,result.receipt_id,result.ocr_snapshot_id)==result
    assert store.validate_dataset(sample[0]).valid


@pytest.mark.parametrize('requested,expected',[(None,ReceiptContext('en','ES')),
    (ReceiptContext('es','US'),ReceiptContext('es','US')),
    (ReceiptContext('es',None),ReceiptContext('es','ES')),
    (ReceiptContext(None,None),ReceiptContext('en','ES'))])
def test_context_policy(requested,expected):
    detected=ReceiptContext('en','ES')
    assert runner.merge_context(requested,detected)==expected


@pytest.mark.parametrize('requested',[ReceiptContext('xx','ES'),ReceiptContext('es','bad'),ReceiptContext(3,None),{},'es'])
def test_invalid_context(sample,requested):
    with pytest.raises(ValueError): execute(sample,requested_context=requested)
    assert not (sample[0]/'runs').exists()


def test_fallback_exact_result_and_no_resolver(sample,monkeypatch):
    def fake(lines,**kwargs):
        assert kwargs['merchant_lookup'] is None and kwargs['fallback_date']=='2025-01-02'
        return ReceiptResult('Не найдено','other',0.0,None)
    monkeypatch.setattr(runner,'parse_receipt',fake)
    result=execute(sample,fallback_date='2025-01-02',requested_context=ReceiptContext(None,None))
    assert result.prediction.model_dump()==dict(merchant='Не найдено',category='other',total=0.0,date=None)
    assert result.run.inputs.requested_context.model_dump()==dict(language=None,country=None)
    assert result.run.inputs.fallback_date=='2025-01-02'
    with pytest.raises(TypeError): execute(sample,resolver_mode='live')


def test_explicit_selection(sample):
    root,snapshot=sample
    with pytest.raises(TypeError): runner.run_receipt_parser(root,snapshot.receipt_id)
    with pytest.raises(ValueError): runner.run_receipt_parser(root,snapshot.receipt_id,engine='ml-kit',snapshot_id=snapshot.snapshot_id)


def test_bundle_identity(tmp_path):
    assert identity.bundle_hash()==identity.bundle_hash(files=reversed(identity.PARSER_FILES))
    assert identity.collect_preprocessing_identity()==identity.collect_preprocessing_identity()
    for name in identity.PARSER_FILES:
        target=tmp_path/name; target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes((identity.ROOT/name).read_bytes())
    before=identity.bundle_hash(tmp_path)
    file=tmp_path/'receipt_parser.py'; file.write_bytes(file.read_bytes()+b'\n# changed\n')
    assert identity.bundle_hash(tmp_path)!=before
    assert {'receipt_parser.py','receipt_items.py','receipt_weight_relationship.py','mobile_ocr.py','ocr_layout.py','receipt_context.py','category_rules/es.py'}<=set(identity.PARSER_FILES)
    assert not any(name.startswith(('tools/','tests/','diagnostics/','mobile/')) for name in identity.PARSER_FILES)
    assert {name for name in identity.PARSER_FILES if name.startswith('assistant_foundation/')} == {
        'assistant_foundation/__init__.py',
        'assistant_foundation/geometry_columns.py',
        'assistant_foundation/geometry_grouping.py',
    }


def test_explicit_manifest_import_closure():
    names={str(Path(p).with_suffix('')).replace('/','.') for p in identity.PARSER_FILES}
    for file in identity.PARSER_FILES:
        for node in ast.walk(ast.parse((identity.ROOT/file).read_text())):
            if isinstance(node,ast.ImportFrom) and node.module and not node.level:
                local=identity.ROOT/(node.module.replace('.','/')+'.py')
                if local.exists(): assert node.module in names
    assert set(identity.PREPROCESSING_FILES)<=set(identity.PARSER_FILES)


def test_runtime_metadata_and_no_mutation():
    context=getcontext(); before=(context.prec,context.rounding,dict(context.traps),dict(context.flags))
    value=runner.collect_runtime_identity()
    assert value.python_version==platform.python_version() and value.pydantic_version==pydantic.__version__
    assert value.unicode_version==unicodedata.unidata_version
    assert value.decimal_precision==context.prec and value.decimal_rounding==context.rounding
    assert value.decimal_traps=={s.__name__:v for s,v in context.traps.items()}
    assert before==(context.prec,context.rounding,dict(context.traps),dict(context.flags))


def test_write_once(sample):
    p=execute(sample); root=sample[0]; path=artifact_path(root,p)
    assert path.read_bytes()==canonical_json(p.model_dump(mode='json'))
    assert store.store_prediction_snapshot(root,p)==p
    changed=updated(p,prediction__total=99.0)
    with pytest.raises(store.IntegrityError): store.store_prediction_snapshot(root,changed)
    assert store.list_prediction_snapshots(root,p.run.run_id)==[p]


@pytest.mark.parametrize('damage',['json','run','receipt','snapshot','hash','missing_ocr'])
def test_prediction_corruption(sample,damage):
    p=execute(sample); root,snapshot=sample; path=artifact_path(root,p); data=p.model_dump(mode='json')
    if damage=='json': path.write_bytes(b'broken')
    elif damage=='missing_ocr': (root/'receipts/r_000001/ocr/apple-vision'/(snapshot.snapshot_id+'.json')).unlink()
    else:
        if damage=='run': data['run']['run_id']='another'
        if damage=='receipt': data['receipt_id']='r_000002'
        if damage=='snapshot': data['ocr_snapshot_id']='ocr_'+'a'*64; data['ocr_snapshot_sha256']='a'*64
        if damage=='hash': data['ocr_snapshot_sha256']='a'*64
        path.write_bytes(canonical_json(data))
    with pytest.raises(ValueError): store.load_prediction_snapshot(root,p.run.run_id,p.receipt_id,p.ocr_snapshot_id)
    assert not store.validate_dataset(root).valid


@pytest.mark.parametrize('field,value',[('source__bundle_sha256','b'*64),('preprocessing__bundle_sha256','b'*64),
    ('runtime__python_version','different'),('inputs__requested_context',{'language':'en','country':None}),
    ('inputs__fallback_date','2025-01-02')])
def test_run_invariant_conflict(sample,field,value):
    p=execute(sample)
    with pytest.raises(store.IntegrityError): store.store_prediction_snapshot(sample[0],updated(p,**{'run__'+field:value}))


def test_same_run_multiple_receipts_different_detected_effective(sample,tmp_path):
    p=execute(sample,run_id='shared'); root,snapshot=sample
    image=tmp_path/'two.jpg'; image.write_bytes(b'other source'); store.import_images(root,[image])
    source=store.load_receipt_source(root,'r_000002')
    data=snapshot.model_dump(mode='json'); data.pop('snapshot_id'); data['receipt_id']=source.receipt_id
    data['source_image_sha256']=data['processed_image_sha256']=source.source_image_sha256
    second=FrozenOCRSnapshot.create(**data); store.store_ocr_snapshot(root,second,image)
    candidate=updated(p,receipt_id=source.receipt_id,ocr_snapshot_id=second.snapshot_id,ocr_snapshot_sha256=second.snapshot_sha256,
        run__inputs__detected_context={'language':'en','country':'US'},run__inputs__effective_context={'language':'en','country':'US'})
    store.store_prediction_snapshot(root,candidate)
    assert len(store.list_prediction_snapshots(root,'shared'))==2
    assert store.validate_dataset(root).valid


@pytest.mark.parametrize('run_id',['','../bad','a/b','a\\b','..','a..b'])
def test_unsafe_run_id(sample,run_id):
    with pytest.raises(ValueError): execute(sample,run_id=run_id)


def test_cli_parse_one(sample):
    root,snapshot=sample
    args=[sys.executable,'-m','tools.receipt_training.cli','parse-one','--dataset-root',str(root),
          '--receipt-id',snapshot.receipt_id,'--engine','apple-vision','--snapshot-id',snapshot.snapshot_id]
    for extra in ([],['--run-id','safe-run_1']):
        process=subprocess.run(args+extra,capture_output=True,text=True)
        assert process.returncode==0,process.stdout+process.stderr
        result=json.loads(process.stdout); assert result['prediction']=='stored'
        assert result['run_id']==('safe-run_1' if extra else result['run_id'])
        assert store.load_prediction_snapshot(root,result['run_id'],snapshot.receipt_id,snapshot.snapshot_id)
    process=subprocess.run(args+['--run-id','../bad'],capture_output=True,text=True)
    assert process.returncode==1


def test_offline_denial_smoke(sample,monkeypatch):
    import socket, sqlite3, urllib.request
    def deny(*a,**kw): raise AssertionError('Forbidden boundary')
    monkeypatch.setattr(socket,'socket',deny); monkeypatch.setattr(socket,'create_connection',deny)
    monkeypatch.setattr(sqlite3,'connect',deny); monkeypatch.setattr(urllib.request,'urlopen',deny)
    for name in ('load_gold_revision','load_latest_gold','list_gold_revisions','_gold_list','_load_gold','list_receipts'):
        monkeypatch.setattr(store,name,deny)
    original=Path.read_bytes
    def read(path):
        assert 'gold' not in path.parts
        return original(path)
    monkeypatch.setattr(Path,'read_bytes',read)
    # A corrupt GOLD file proves neither runner nor prediction storage tries to read it.
    folder=sample[0]/'receipts/r_000001/gold'; folder.mkdir(); (folder/'gold_0001.json').write_bytes(b'bad')
    assert execute(sample).run.inputs.resolver_mode=='disabled'


def test_forbidden_imports_and_gold_static():
    tree=ast.parse(Path(runner.__file__).read_text())
    imports=[]
    for node in ast.walk(tree):
        if isinstance(node,ast.Import): imports.extend(a.name for a in node.names)
        if isinstance(node,ast.ImportFrom): imports.append(node.module or ''); imports.extend(a.name for a in node.names)
    assert not set(imports)&{'receipt_service','db','merchant_search','ocr','ReceiptGold','load_gold_revision','load_latest_gold'}
    assert not any(n.startswith(('api_','assistant_foundation')) for n in imports)


def test_fresh_process_denial(sample):
    root,snapshot=sample
    code=f'''
import sys, importlib.abc, socket, sqlite3, urllib.request
class Deny(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname in {{'db','receipt_service','merchant_search','ocr'}} or fullname.startswith(('api_', 'assistant_foundation', 'ocr_apple', 'ocr_paddle')):
            raise AssertionError(fullname)
sys.meta_path.insert(0,Deny())
def denied(*a,**k): raise AssertionError('boundary call')
socket.socket=socket.create_connection=sqlite3.connect=urllib.request.urlopen=denied
from tools.receipt_training.runner import run_receipt_parser
run_receipt_parser({str(root)!r},'r_000001',engine='apple-vision',snapshot_id={snapshot.snapshot_id!r})
'''
    result=subprocess.run([sys.executable,'-c',code],capture_output=True,text=True)
    assert result.returncode==0,result.stderr


def test_actual_partial_merge_passed_to_parser(sample,monkeypatch):
    monkeypatch.setattr(runner,'detect_receipt_context',lambda lines:ReceiptContext('en','ES'))
    def fake(lines,**kwargs):
        assert kwargs['context']==ReceiptContext('es','ES')
        assert kwargs['merchant_lookup'] is None
        return ReceiptResult('merchant','other',0.0,None)
    monkeypatch.setattr(runner,'parse_receipt',fake)
    p=execute(sample,requested_context=ReceiptContext('es',None))
    assert p.run.inputs.detected_context.model_dump()=={'language':'en','country':'ES'}
    assert p.run.inputs.effective_context.model_dump()=={'language':'es','country':'ES'}


def test_git_unavailable_does_not_block_identity(monkeypatch):
    def missing(*a,**k): raise OSError('git unavailable')
    monkeypatch.setattr(identity.subprocess,'run',missing)
    result=identity.collect_source_identity()
    assert result.git_head is None and result.dirty is True
    assert result.bundle_sha256==identity.bundle_hash()


def test_validator_run_invariant_and_bad_directory(sample):
    p=execute(sample)
    path=artifact_path(sample[0],p)
    data=p.model_dump(mode='json'); data['run']['inputs']['resolver_mode']='live'
    path.write_bytes(canonical_json(data))
    assert not store.validate_dataset(sample[0]).valid
    path.write_bytes(canonical_json(p.model_dump(mode='json')))
    (sample[0]/'runs/bad..run').mkdir()
    assert not store.validate_dataset(sample[0]).valid


def test_mixed_chain_offline_production_branch(sample,monkeypatch):
    root,snapshot=sample
    values=snapshot.model_dump(mode='json'); values.pop('snapshot_id')
    values['ocr']['lines'][0]['text']='Action'
    values['ocr']['raw_text']='\n'.join(line['text'] for line in values['ocr']['lines'])
    another=FrozenOCRSnapshot.create(**values)
    source=root/'receipts/r_000001/source/image.heic'
    store.store_ocr_snapshot(root,another,source)
    import sqlite3, socket
    def deny(*a,**kw): raise AssertionError('forbidden')
    monkeypatch.setattr(sqlite3,'connect',deny); monkeypatch.setattr(socket,'socket',deny)
    result=runner.run_receipt_parser(root,snapshot.receipt_id,engine='apple-vision',snapshot_id=another.snapshot_id)
    assert result.prediction.merchant=='Action'
