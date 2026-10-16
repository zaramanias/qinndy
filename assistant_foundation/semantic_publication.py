"""Strict public semantic attestation loader. No legacy corpus, DB or network IO."""
import json,re
from pathlib import Path
from .literal_identity import Authority,key,digest,encode

ROOT=Path(__file__).parent/'semantic_authority'
PIN='17d16a88e15a0bc7ca779c193747e2163e9a3fbcb01a89121039c296f0635641'  # Updated only by explicit reviewed publication build.
CONSTRAINTS=dict(product_only=True,literal_name_only=True,verified_name_required=True,
                 unique_native_literal_required=True,conflicting_identity_abstains=True,exact_key_only=True)

def require(ok):
    if not ok:raise ValueError('invalid_public_semantic_publication')

def object_pairs(pairs):
    out={}
    for k,v in pairs:
        require(k not in out);out[k]=v
    return out

def parse(raw):
    require(len(raw)<=262144)
    return json.loads(raw,object_pairs_hook=object_pairs)

def fields(obj,names):require(type(obj) is dict and set(obj)==set(names.split()))
def text(s):require(type(s) is str and 0<len(s)<=256 and not re.search(r'[\\@\n\r]|^/|\.\./|(?i:storage/users|/users/|bearer|secret|token|password)',s))
def hexid(s):require(type(s) is str and re.fullmatch('[a-f0-9]{64}',s))

def load(manifest_blob,pin,blobs):
    hexid(pin);require(digest(manifest_blob)==pin)
    m=parse(manifest_blob);fields(m,'schema semantics_hash approvals_hash compatibility_hash');require(m['schema']=='semantic-publication-v1')
    def get(h):
        hexid(h);raw=blobs[h];require(digest(raw)==h);return parse(raw)
    sem=get(m['semantics_hash']);approval=get(m['approvals_hash']);compat=get(m['compatibility_hash'])
    fields(sem,'schema namespace versions');require(sem['schema']=='identity-semantics-v1' and sem['namespace']=='registry_concept:stage7a')
    fields(approval,'schema semantic_hash reviews');require(approval['schema']=='public-semantic-approval-v1' and approval['semantic_hash']==m['semantics_hash'])
    fields(compat,'schema mappings');require(compat['schema']=='historical-identity-compatibility-v1')
    require(type(approval['reviews']) is list and 0<len(approval['reviews'])<=1000)
    reviewed=set()
    for r in approval['reviews']:
        fields(r,'review_id approval_version decision domain');text(r['review_id']);text(r['approval_version'])
        require(r['decision']=='approved' and r['domain']=='concept_identity' and r['review_id'] not in reviewed);reviewed.add(r['review_id'])
    versions={};aliases={}
    require(type(sem['versions']) is list and 0<len(sem['versions'])<=16)
    for v in sem['versions']:
        fields(v,'version normalization constraints concepts aliases');text(v['version'])
        require(v['version'] not in versions and v['normalization']=='existing-literal-key-v1' and v['constraints']==CONSTRAINTS)
        require(type(v['concepts']) is list and v['concepts']==sorted(set(v['concepts'])))
        for c in v['concepts']:require(type(c) is str and re.fullmatch('[a-z][a-z0-9_-]*',c))
        require(type(v['aliases']) is list and 0<len(v['aliases'])<=1000)
        entries=[];seen=set();ids=set()
        for a in v['aliases']:
            fields(a,'alias_id literal concept_id review_id')
            for k in a:text(a[k])
            require(a['review_id'] in reviewed and a['concept_id'] in v['concepts'] and key(a['literal']) not in seen and a['alias_id'] not in ids)
            seen.add(key(a['literal']));ids.add(a['alias_id'])
            e=(key(a['literal']),a['alias_id'],a['concept_id'],sem['namespace']+':'+v['version']+':'+a['concept_id'],a['review_id'])
            entries.append(e);aliases[(v['version'],a['alias_id'])]=e
        versions[v['version']]=Authority(pin,m['semantics_hash'],v['version'],m['approvals_hash'],tuple(entries))
    # Legacy publication metadata is an exact compatibility selector, not receipt evidence.
    legacy={};seen=set()
    require(type(compat['mappings']) is list and len(compat['mappings'])<=2000)
    for c in compat['mappings']:
        fields(c,'legacy_publication_id legacy_registry_id legacy_review_id legacy_decision_id namespace version alias_id concept_id review_id')
        for k in ('legacy_publication_id','legacy_registry_id','legacy_review_id'):hexid(c[k])
        for k in ('legacy_decision_id','version','alias_id','concept_id','review_id'):text(c[k])
        require(c['namespace']==sem['namespace'] and c['review_id'] in reviewed)
        e=aliases[(c['version'],c['alias_id'])];require(e[2]==c['concept_id'] and e[4]==c['review_id'])
        selector=(c['legacy_publication_id'],c['alias_id']);require(selector not in seen);seen.add(selector)
        meta=(c['legacy_registry_id'],c['version'],c['legacy_review_id'])
        slot=legacy.setdefault(c['legacy_publication_id'],[meta,[]]);require(slot[0]==meta)
        slot[1].append((*e[:4],c['legacy_decision_id']))
    historical={p:Authority(p,meta[0],meta[1],meta[2],tuple(entries)) for p,(meta,entries) in legacy.items()}
    historical.update({pin+':'+v:a for v,a in versions.items()})
    return versions,historical

def read(folder=None,pin=None):
    pin=PIN if pin is None else pin;hexid(pin)
    folder=ROOT/pin if folder is None else Path(folder)
    raw=(folder/'manifest.json').read_bytes();m=parse(raw)
    fields(m,'schema semantics_hash approvals_hash compatibility_hash')
    blobs={m[k]:(folder/(m[k]+'.json')).read_bytes() for k in ('semantics_hash','approvals_hash','compatibility_hash') if type(m[k]) is str and re.fullmatch('[a-f0-9]{64}',m[k])}
    return load(raw,pin,blobs)

def catalog(version):
    read()  # Verify the complete pinned public graph first.
    folder=ROOT/PIN;m=parse((folder/'manifest.json').read_bytes())
    sem=parse((folder/(m['semantics_hash']+'.json')).read_bytes())
    return set(next(v['concepts'] for v in sem['versions'] if v['version']==version))
