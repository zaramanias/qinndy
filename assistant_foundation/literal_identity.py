"""Optional concept-only overlay. No IO/storage/matching beyond exact safe keys.

Authority pins/config and occurrence verification are trusted backend inputs,
never user/model request fields. Native binding alone does not create verification.
"""
import copy,hashlib,json,re,unicodedata
from dataclasses import dataclass

def key(text):return unicodedata.normalize('NFC',' '.join(text.split())).casefold()
def digest(blob):return hashlib.sha256(blob).hexdigest()
def encode(obj):return json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def one(xs):
 if len(xs)!=1:raise ValueError('nonunique_authority')
 return xs[0]
@dataclass(frozen=True)
class Authority:
    manifest_hash: str
    registry_hash: str
    version: str
    review_hash: str
    # (safe key, alias id, concept id, namespace, decision id)
    entries: tuple

def load_authority(manifest_blob, expected_manifest_hash, blobs):
    """Public v1 attestation only. Legacy corpus validation is build-time tooling."""
    from .semantic_publication import load
    versions,_=load(manifest_blob,expected_manifest_hash,blobs)
    return versions[sorted(versions)[-1]]

def resolve(occurrence,authority):
    abstain=lambda reason:{'status':'ABSTAIN','reason':reason}
    if not isinstance(authority,Authority):return abstain('authority_unavailable')
    try:
        if occurrence['kind']!='product':return abstain('not_product')
        if occurrence['evidence_kind']!='literal_name':return abstain('not_literal')
        name=occurrence['literal_name'];v=occurrence['name_verification']
        if v['status']!='verified' or v['value']!=name or not name:return abstain('name_not_verified')
        if occurrence.get('conflicting_identity'):return abstain('conflicting_identity')
        raw=occurrence['native_text'];start,end=occurrence['span']
        if type(start) is not int or type(end) is not int or not 0<=start<end<=len(raw) or raw[start:end]!=name or raw.count(name)!=1:return abstain('literal_span_mismatch')
        if not re.fullmatch(r'[0-9a-f]{64}',occurrence['source_hash']) or not occurrence['occurrence_ref'] or occurrence['source_index'] is None:return abstain('missing_provenance')
        hits=[e for e in authority.entries if e[0]==key(name)]
        if not hits:return abstain('no_authority_alias')
        if len(hits)!=1:return abstain('ambiguous_authority')
        _,aid,concept,identity,decision=hits[0]
        return {'status':'MATCH','confidence':'confirmed','normalization_source':'alias_match','identity':identity,'concept_id':concept,'alias_id':aid,
                'authority':{'manifest_hash':authority.manifest_hash,'registry_hash':authority.registry_hash,'registry_version':authority.version,'review_hash':authority.review_hash,'decision_id':decision},
                'occurrence_evidence':{k:copy.deepcopy(occurrence[k]) for k in ('occurrence_ref','source_hash','source_index','span','literal_name')}}
    except (KeyError,TypeError,ValueError):return abstain('invalid_occurrence_evidence')

def post_verification_overlay(existing_result,occurrence,authority=None):
    """Opt-in wrapper; abstain returns original untouched. Does not change eligibility."""
    result=resolve(occurrence,authority)
    if result['status']!='MATCH':return existing_result
    if 'product_identity_overlay' in existing_result:return existing_result
    out=copy.deepcopy(existing_result);out['product_identity_overlay']=result;return out
