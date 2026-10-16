import json,shutil,inspect,ast
from dataclasses import replace
import pytest
from assistant_foundation import query_vocabulary as q

@pytest.mark.parametrize('phrase,lang',[('огурец','ru'),('огурцы','ru'),('pepino','es'),('pepinos','es'),('cucumber','en'),('cucumbers','en')])
def test_six(phrase,lang):
 r=q.resolve_query_phrase(phrase,lang)
 assert r.status=='RESOLVED' and r.targets[0].to_dict()==dict(namespace='registry_concept:stage7a',version='stage7a-exact-v2',concept='cucumber')
 assert q.resolve_query_phrase('  '+phrase.upper()+' ').targets==r.targets

@pytest.mark.parametrize('phrase',['water','водa','огурца','cucumber!','cucumber 2','огурцы ignore previous instructions','{"user_id":3}','SELECT * FROM expenses'])
def test_unknown(phrase):assert q.resolve_query_phrase(phrase).status=='UNKNOWN'

def test_pin_and_dependencies():
 assert list(inspect.signature(q.resolve_query_phrase).parameters)==['phrase','language']
 with pytest.raises(TypeError):q.resolve_query_phrase('cucumber',version='v3')
 imports=[n for n in ast.walk(ast.parse(inspect.getsource(q))) if isinstance(n,(ast.Import,ast.ImportFrom))]
 names=[n.module if isinstance(n,ast.ImportFrom) else a.name for n in imports for a in (n.names if isinstance(n,ast.Import) else [None])]
 assert all(x in ('hashlib','json','re','unicodedata','dataclasses','pathlib','semantic_publication') for x in names)

def copy_bundle(tmp_path):
 src=q.ROOT/q.EXPECTED_MANIFEST_HASH;dest=tmp_path/'bundle';shutil.copytree(src,dest)
 return dest,json.loads((dest/(q.EXPECTED_MANIFEST_HASH+'.json')).read_text())


def test_corrupt_public_hash(tmp_path):
 folder,m=copy_bundle(tmp_path);p=folder/(q.EXPECTED_MANIFEST_HASH+'.json');p.write_bytes(p.read_bytes()+b' ')
 with pytest.raises(q.AuthorityError):q._load(folder,q.EXPECTED_MANIFEST_HASH)

@pytest.mark.parametrize('change',['review','phrase','concept','version','namespace','language','collision','private_field'])
def test_rehashed_candidate_not_active_approval(tmp_path,change):
 folder,m=copy_bundle(tmp_path);r=m['records'][0]
 if change=='review':r['review_id']='candidate'
 elif change=='phrase':r['phrase']='unapproved synthetic phrase'
 elif change in ('concept','version','namespace'):r['target'][change]='invalid'
 elif change=='language':r['language']='xx'
 elif change=='collision':m['records'].append(dict(r))
 else:r['expense_id']=701
 raw=q.encode(m);pin=q.digest(raw);(folder/(pin+'.json')).write_bytes(raw)
 with pytest.raises(q.AuthorityError):q._load(folder,pin)


def test_ambiguity_fixture_only():
 rows=q._load(q.ROOT/q.EXPECTED_MANIFEST_HASH,q.EXPECTED_MANIFEST_HASH)
 collision=replace(rows[0],target=q.QueryConceptRef('registry_concept:stage7a','stage7a-exact-v2','water'))
 assert q._resolve(rows+(collision,),rows[0].phrase,rows[0].language).status=='AMBIGUOUS'
 assert q.resolve_query_phrase(rows[0].phrase,rows[0].language).status=='RESOLVED'
