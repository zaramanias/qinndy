import json,copy,shutil
from unittest.mock import patch
import pytest
from assistant_foundation import query_vocabulary as q
from tests.test_stage8_1_product_query import database,seed
from tests.test_stage9_2_assistant import app,payload

NEW=['огурцов','огурцами','огурцах']
NEG=['огурцу','огурцом','огурца','огурчики','огурчиков','воду','вода','agua','water']

@pytest.mark.parametrize('phrase',['огурец','огурцы',*NEW,'pepino','pepinos','cucumber','cucumbers'])
def test_nine(phrase):
 r=q.resolve_query_phrase(phrase)
 assert r.status=='RESOLVED' and r.vocabulary_version=='query-vocabulary-v2'
 assert r.targets[0].concept=='cucumber' and r.targets[0].version=='stage7a-exact-v2'

@pytest.mark.parametrize('phrase',NEG)
def test_unapproved_no_tools(database,phrase):
 lang='en' if phrase=='water' else 'es' if phrase=='agua' else 'ru'
 a=app(database,payload(phrase,lang,'PRODUCT_PHYSICAL_QUANTITY'))
 with patch.object(a.dispatcher,'execute') as spy:
  result=a.ask('Product: '+phrase)
 assert result['status']=='RESOLUTION_UNKNOWN' and result['tool_calls']==0;spy.assert_not_called()

@pytest.mark.parametrize('phrase',NEW)
def test_approved_to_tool(database,phrase):
 seed(database,semantics=False)
 r=app(database,payload(phrase,'ru','PRODUCT_PHYSICAL_QUANTITY')).ask('Покупки: '+phrase)
 assert r['tool_calls']==1 and r['status']=='ANSWERED'
 assert r['tool_result']['result']['physical_items']['known_value'] is None # approval not quantity authority

def test_public_review_scope_and_target():
 folder=q.ROOT/q.EXPECTED_MANIFEST_HASH;m=q._blob(folder,q.EXPECTED_MANIFEST_HASH)
 assert m['schema']=='public-query-vocabulary-v1'
 assert len(m['records'])==9
 assert all(r['review_id']=='user-authorized-query-privacy-transition-v1' for r in m['records'])
 assert not {'parent_vocabulary_hash','source_hash','expense_id'}&m.keys()


def test_public_corruption_fails_closed(tmp_path,monkeypatch):
 folder=tmp_path/q.EXPECTED_MANIFEST_HASH;shutil.copytree(q.ROOT/q.EXPECTED_MANIFEST_HASH,folder)
 p=folder/(q.EXPECTED_MANIFEST_HASH+'.json');p.write_bytes(p.read_bytes()+b' ')
 monkeypatch.setattr(q,'ROOT',tmp_path)
 with pytest.raises(q.AuthorityError):q.resolve_query_phrase('огурцов')
