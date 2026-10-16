"""Explicit private validation -> candidate -> hash-approved public publication.

CLI requires a separately reviewed candidate digest; never infers new approval.
Private evidence is read only by candidate(), not by runtime or publish().
"""
import argparse,json
from pathlib import Path
from assistant_foundation.literal_identity import encode,digest
from assistant_foundation.semantic_publication import CONSTRAINTS,load

def candidate(private_root):
    from .private_validation import load_authority
    records=[]
    for folder in sorted(Path(private_root).iterdir()):
        if not folder.is_dir():continue
        blobs={p.stem:p.read_bytes() for p in folder.glob('*.json') if p.name!='manifest.json'}
        a=load_authority((folder/'manifest.json').read_bytes(),folder.name,blobs)
        records.append(dict(publication=a.manifest_hash,registry=a.registry_hash,review=a.review_hash,version=a.version,concepts=sorted(json.loads(blobs[a.registry_hash])['products']),entries=[list(e) for e in a.entries]))
    return records

def publish(records,output,*,approved_candidate,review_id):
    if digest(encode(records))!=approved_candidate:raise ValueError('candidate_not_explicitly_approved')
    sem=dict(schema='identity-semantics-v1',namespace='registry_concept:stage7a',versions=[])
    mappings=[]
    for record in sorted(records,key=lambda r:r['version']):
        aliases=[]
        for literal,aid,concept,identity,old_decision in record['entries']:
            if identity!=sem['namespace']+':'+record['version']+':'+concept:raise ValueError('candidate_identity_conflict')
            aliases.append(dict(alias_id=aid,literal=literal,concept_id=concept,review_id=review_id))
            mappings.append(dict(legacy_publication_id=record['publication'],legacy_registry_id=record['registry'],legacy_review_id=record['review'],legacy_decision_id=old_decision,namespace=sem['namespace'],version=record['version'],alias_id=aid,concept_id=concept,review_id=review_id))
        sem['versions'].append(dict(version=record['version'],normalization='existing-literal-key-v1',constraints=CONSTRAINTS,concepts=sorted(record.get('concepts',{a['concept_id'] for a in aliases})),aliases=sorted(aliases,key=lambda a:a['alias_id'])))
    sh=digest(encode(sem));approvals=dict(schema='public-semantic-approval-v1',semantic_hash=sh,reviews=[dict(review_id=review_id,approval_version='privacy-transition-v1',decision='approved',domain='concept_identity')])
    compatibility=dict(schema='historical-identity-compatibility-v1',mappings=sorted(mappings,key=lambda c:(c['version'],c['alias_id'])))
    objects=[sem,approvals,compatibility];blobs={digest(encode(o)):encode(o) for o in objects}
    m=dict(schema='semantic-publication-v1',semantics_hash=sh,approvals_hash=digest(encode(approvals)),compatibility_hash=digest(encode(compatibility)))
    raw=encode(m);pin=digest(raw);load(raw,pin,blobs) # Strict allowlisted public schema before writing anything.
    folder=Path(output)/pin;folder.mkdir(parents=True,exist_ok=True)
    for name,data in [('manifest.json',raw)]+[(h+'.json',b) for h,b in sorted(blobs.items())]:
        p=folder/name
        if p.exists() and p.read_bytes()!=data:raise ValueError('immutable_publication_conflict')
        if not p.exists():
            with p.open('xb') as f:f.write(data)
    return pin

def main():
    p=argparse.ArgumentParser();p.add_argument('--private-root',required=True);p.add_argument('--output',required=True);p.add_argument('--approve-candidate');p.add_argument('--review-id')
    a=p.parse_args();records=candidate(a.private_root)
    if not a.approve_candidate:print('candidate_sha256='+digest(encode(records)));return
    if not a.review_id:p.error('--review-id required for explicit publication')
    print(publish(records,a.output,approved_candidate=a.approve_candidate,review_id=a.review_id))
if __name__=='__main__':main()
