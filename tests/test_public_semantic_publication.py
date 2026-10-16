"""Hermetic public trust/legacy compatibility and retired-quantity regressions."""
import copy,json,shutil,subprocess,sys,os
from pathlib import Path
import pytest
from assistant_foundation import semantic_publication as public,identity_integration as integration,quantity_semantics
from assistant_foundation.literal_identity import digest,encode,resolve,Authority
from tests.test_stage8_1_product_query import database,seed,query
from tools.authority_publication.build import publish


def occurrence(name):
    return dict(kind='product',evidence_kind='literal_name',literal_name=name,
                name_verification=dict(status='verified',value=name),native_text=name,
                span=[0,len(name)],source_index=0,source_hash='a'*64,occurrence_ref='synthetic:new')

def test_approved_exact_and_wrong_alias():
    versions,_=public.read();a=versions[sorted(versions)[-1]];e=a.entries[0]
    assert resolve(occurrence(e[0]),a)['concept_id']==e[2]
    assert resolve(occurrence('SYNTHETIC UNAPPROVED PRODUCT'),a)['status']=='ABSTAIN'
    ambiguous=Authority(a.manifest_hash,a.registry_hash,a.version,a.review_hash,a.entries+(e,))
    assert resolve(occurrence(e[0]),ambiguous)['status']=='ABSTAIN'
    repeated=occurrence(e[0]);repeated['native_text']=e[0]+' '+e[0]
    assert resolve(repeated,a)['status']=='ABSTAIN'
    o=occurrence(e[0]);o['conflicting_identity']='synthetic-conflict'
    assert resolve(o,a)['status']=='ABSTAIN'


def test_legacy_exact_mapping_and_unsupported_unbound(database):
    seed(database);assert query(database)['occurrence_count']==1
    import sqlite3
    with sqlite3.connect(database) as c:
        c.execute('DROP TRIGGER identity_no_update')
        c.execute("UPDATE occurrence_concept_identity SET authority_manifest_hash=?",('f'*64,))
    assert query(database)['occurrence_count']==0


def test_retired_supplement_preserves_independent_units(database):
    seed(database,qty='7',semantics=True)
    r=query(database)
    assert r['purchase_units']['known_value']=='7'
    assert r['physical_items']['known_value'] is None
    assert quantity_semantics.supplement({}, {}, 701)['reason']=='legacy_occurrence_authority_unbound'


def test_no_missing_quantity_default(database):
    seed(database,qty=None,semantics=False)
    r=query(database)
    assert r['purchase_units']['known_value'] is None and r['physical_items']['known_value'] is None


def test_exact_schema_rejects_private_fields_and_tampering(tmp_path):
    folder=public.ROOT/public.PIN;raw=(folder/'manifest.json').read_bytes();m=json.loads(raw)
    blobs={m[k]:(folder/(m[k]+'.json')).read_bytes() for k in ('semantics_hash','approvals_hash','compatibility_hash')}
    assert public.load(raw,public.PIN,blobs)
    with pytest.raises(ValueError):public.load(raw+b' ',public.PIN,blobs)
    sem=json.loads(blobs[m['semantics_hash']]);sem['expense_id']=701
    bad=encode(sem);h=digest(bad);blobs[h]=bad;m['semantics_hash']=h
    manifest=encode(m)
    with pytest.raises(ValueError):public.load(manifest,digest(manifest),blobs)
    forbidden={'item_id','expense_id','owner_scope_hash','raw_ocr','source_hash','verification_hash','geometry','receipt','source_path','raw_text'}
    def check(obj):
        if isinstance(obj,dict):
            assert not forbidden&obj.keys()
            for v in obj.values():check(v)
        elif isinstance(obj,list):
            for v in obj:check(v)
    for p in folder.glob('*.json'):check(json.loads(p.read_bytes()))


def test_private_mutation_cannot_change_pinned_runtime(tmp_path,monkeypatch):
    # The legacy path may exist or mutate; no runtime loader reads it.
    baseline=public.read()
    private=tmp_path/'private-corpus';private.mkdir();f=private/'native.json';f.write_text('{}')
    f.write_text('{"invented":"changed"}')
    monkeypatch.chdir(tmp_path)
    assert public.read()==baseline


def test_manifest_runtime_physically_has_no_private_corpus(tmp_path):
    root=Path(__file__).resolve().parents[1];pkg=tmp_path/'package';pkg.mkdir()
    entries=(root/'deployment/linux/runtime_manifest.txt').read_text().splitlines()
    for entry in entries:
        dest=pkg/entry;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(root/entry,dest)
    assert not (pkg/'diagnostics').exists() and not (pkg/'assistant_foundation/identity_authority').exists()
    env={k:os.environ[k] for k in ('PATH','SYSTEMROOT') if k in os.environ};env.update(PYTHONDONTWRITEBYTECODE='1',QINNDY_OCR_ENGINE='disabled',QINNDY_DATA_DIR=str(tmp_path/'data'))
    code="from assistant_foundation.semantic_publication import read; assert read(); from assistant_foundation.identity_integration import authority; assert authority(); from assistant_foundation.product_query import historical_authorities; assert historical_authorities(); from assistant_foundation.query_vocabulary import resolve_query_phrase; assert resolve_query_phrase('огурцы').status=='RESOLVED'"
    r=subprocess.run([sys.executable,'-c',code],cwd=pkg,env=env,capture_output=True,timeout=20)
    assert r.returncode==0, 'isolated_public_runtime_failed' # Never echo private/environment payloads.


def test_builder_requires_exact_explicit_candidate_review(tmp_path):
    with pytest.raises(ValueError):publish([],tmp_path,approved_candidate='f'*64,review_id='synthetic-review')
    assert list(tmp_path.iterdir())==[]


def test_ordinary_converted_consumers_use_no_private_snapshot():
    root=Path(__file__).resolve().parents[1]
    for name in ('test_stage7_7_integration.py','test_stage6g3_aldi_next.py','test_stage6f_lidl_relationship.py'):
        assert 'historical_backfill_september' not in (root/'tests'/name).read_text()


def test_every_reviewed_legacy_alias_keeps_exact_concept():
    versions,historical=public.read()
    for authority in historical.values():
        for literal,alias,concept,identity,decision in authority.entries:
            r=resolve(occurrence(literal),authority)
            assert r['status']=='MATCH' and r['concept_id']==concept and r['identity']==identity
            assert r['alias_id']==alias


@pytest.mark.parametrize('field',['concept_id','alias_id','registry_version','registry_hash','review_hash','decision_id'])
def test_historical_mapping_is_exact_not_broad(database,field):
    import sqlite3
    seed(database)
    with sqlite3.connect(database) as c:
        c.execute('DROP TRIGGER identity_no_update')
        value='f'*64 if field.endswith('_hash') else 'synthetic-unsupported'
        if field in ('concept_id','registry_version'):
            ns,version,concept=c.execute('SELECT namespace,registry_version,concept_id FROM occurrence_concept_identity').fetchone()
            identity=ns+':'+(value if field=='registry_version' else version)+':'+(value if field=='concept_id' else concept)
            c.execute('UPDATE occurrence_concept_identity SET '+field+'=?,identity_ref=?',(value,identity))
        else:c.execute('UPDATE occurrence_concept_identity SET '+field+'=?',(value,))
    assert query(database)['occurrence_count']==0


def test_builder_public_output_is_deterministic_and_review_scoped(tmp_path):
    records=[dict(publication='a'*64,registry='b'*64,review='c'*64,version='synthetic-v1',
                  entries=[['synthetic product','synthetic-alias','sample','registry_concept:stage7a:synthetic-v1:sample','legacy-review']])]
    approved=digest(encode(records))
    pin=publish(records,tmp_path,approved_candidate=approved,review_id='synthetic-review-v1')
    before={p.name:p.read_bytes() for p in (tmp_path/pin).iterdir()}
    assert publish(records,tmp_path,approved_candidate=approved,review_id='synthetic-review-v1')==pin
    assert before=={p.name:p.read_bytes() for p in (tmp_path/pin).iterdir()}
    changed=copy.deepcopy(records);changed[0]['entries'][0][2]='another-concept'
    with pytest.raises(ValueError):publish(changed,tmp_path,approved_candidate=approved,review_id='synthetic-review-v1')
