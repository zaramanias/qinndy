"""Versioned human-reviewed expansion loader. No IO, matching or attribute propagation.

Only backend-pinned manifests are accepted. Parent authority is independently validated.
New names require exact frozen candidate -> current verified output -> native span binding.
"""
import json
from assistant_foundation.literal_identity import Authority, digest, encode, key, one
from tools.authority_publication.private_validation import load_authority


def verify_decision(d):
    if d['decision_hash'] != digest(encode({k:v for k,v in d.items() if k!='decision_hash'})):
        raise ValueError('decision_hash')
    if d['decision']!='confirmed' or d['reviewer']!='human_user' or d['provenance']['kind']!='explicit_user_message':
        raise ValueError('not_human_confirmed')


def validate_binding(d, packet, packet_hash, corpus, get):
    verify_decision(d)
    if d['packet_hash']!=packet_hash or d['batch_id']!=packet['version']:
        raise ValueError('packet_binding')
    c=one([c for c in packet['cases'] if c['case_id']==d['candidate_id']])
    if d['exact_alias']!=c['exact_alias'] or d['safe_key']!=key(c['exact_alias']) or d['evidence']!=c['evidence']:
        raise ValueError('candidate_binding')
    if not c['evidence']:raise ValueError('missing_evidence')
    for e in c['evidence']:
        if packet['input_hashes'][e['source_path']]!=e['source_hash'] or corpus['source_hashes'][e['source_path']]!=e['source_hash']:
            raise ValueError('source_hash_binding')
        native=get(e['source_hash'])
        row=corpus['receipts'][e['expense_id']]['items'][e['ordinal']]
        item=row['item'];v=row['verification']['verification']['name'];name=d['exact_alias']
        if item['kind']!='product' or item['name']!=name or item['source_lines']!=e['source_lines'] or item['raw_text']!=e['raw']:
            raise ValueError('frozen_product_binding')
        if v!={**e['name_verification']} or v['status']!='verified' or v['value']!=name:
            raise ValueError('independent_name_verification')
        if row['verification']['verification'].get('normalized_product',{}).get('value') is not None:
            raise ValueError('existing_identity_conflict')
        if key(name) in {'a pagar','contaminantes'}:raise ValueError('not_product_evidence')
        g=native['geometry']
        if g['coordinates']!='normalized-bottom-left' or g.get('warnings'):raise ValueError('geometry')
        obs={o['source_index']:o for o in g['observations']}
        if len(obs)!=len(g['observations']):raise ValueError('duplicate_observation')
        ids=[j for i in item['source_lines'] for j in g['line_sources'][i]]
        hits=[j for j in ids if name in obs[j]['raw_text']]
        if hits!=[e['source_index']]:raise ValueError('nonunique_literal')
        o=obs[hits[0]];start,end=e['span']
        if o['raw_text']!=e['native_text'] or o['raw_text'][start:end]!=name or o['raw_text'].count(name)!=1:
            raise ValueError('native_span')
        if e['literal_name']!=name or e['ref']!='expense'+e['expense_id']+'/source'+','.join(map(str,item['source_lines'])):
            raise ValueError('occurrence_reference')
        if e['bbox']!={k:o[k] for k in ('x','y','width','height')}:
            raise ValueError('native_bbox')
    return c


def load_expansion(manifest_blob,expected_hash,blobs):
    if digest(manifest_blob)!=expected_hash:raise ValueError('manifest_hash')
    m=json.loads(manifest_blob)
    if m['schema']!='bounded-literal-authority-v2':raise ValueError('manifest_schema')
    def get(h):
        b=blobs[h]
        if digest(b)!=h:raise ValueError('artifact_hash')
        return json.loads(b)
    parent_blob=blobs[m['parent_manifest_hash']]
    if json.loads(parent_blob)['schema']!='bounded-literal-authority-v1':raise ValueError('parent_version')
    parent=load_authority(parent_blob,m['parent_manifest_hash'],blobs)
    old=get(parent.registry_hash);reg=get(m['registry_hash']);packet=get(m['packet_hash'])
    human=get(m['human_identity_hash']);attrs=get(m['human_attribute_hash']);review=get(m['review_hash'])
    corpus=get(packet['input_hashes']['diagnostics/stage6g7/production.json'])
    if packet['authority_manifest_hash']!=parent.manifest_hash or packet['input_hashes']['experiments/stage7a/aliases.json']!=parent.registry_hash:
        raise ValueError('parent_packet')
    if reg['version']!=m['registry_version'] or reg['version']==old['version']:raise ValueError('registry_version')
    if review['identity_hash']!=m['human_identity_hash'] or review['attribute_hash']!=m['human_attribute_hash']:
        raise ValueError('review_hash_binding')
    for concept,definition in old['products'].items():
        if reg['products'].get(concept)!=definition:raise ValueError('old_concept_changed')
    for a in old['aliases']:
        if one([x for x in reg['aliases'] if x['id']==a['id']])!=a:raise ValueError('old_alias_changed')
    if len({a['id'] for a in reg['aliases']})!=len(reg['aliases']):raise ValueError('duplicate_alias_id')
    decisions=human['decisions']
    if len({d['candidate_id'] for d in decisions})!=len(decisions):raise ValueError('duplicate_decision')
    for d in decisions:verify_decision(d)
    entries=[]
    for k,aid,concept,identity,decision in parent.entries:
        entries.append((k,aid,concept,'registry_concept:stage7a:'+reg['version']+':'+concept,decision))
    published=[]
    for binding in review['identity_bindings']:
        d=one([d for d in decisions if d['decision_id']==binding['decision_id']])
        validate_binding(d,packet,m['packet_hash'],corpus,get)
        a=one([a for a in reg['aliases'] if a['id']==binding['alias_id']])
        if a['text']!=d['exact_alias'] or a['concept']!=d['concept'] or a['status']!='reviewed' or a['attributes']!={}:
            raise ValueError('registry_decision_conflict')
        if a['provenance']!={'human_decision_hash':d['decision_hash'],'packet_hash':m['packet_hash']}:
            raise ValueError('alias_provenance')
        if binding['decision_hash']!=d['decision_hash'] or a['concept'] not in reg['products']:
            raise ValueError('identity_binding')
        entries.append((key(a['text']),a['id'],a['concept'],'registry_concept:stage7a:'+reg['version']+':'+a['concept'],d['decision_id']))
        published.append(d['candidate_id'])
    if len(set(published))!=len(published) or sorted(m['allowed_aliases'])!=sorted(e[1] for e in entries):
        raise ValueError('publication_allowlist')
    if len({e[0] for e in entries})!=len(entries):raise ValueError('exact_key_collision')
    for e in entries:
        if len([a for a in reg['aliases'] if a['status']=='reviewed' and key(a['text'])==e[0]])!=1:
            raise ValueError('registry_key_collision')
    # Separate reviewed attributes are validated, but never returned in resolver Authority.
    for binding in review['attribute_bindings']:
        d=one([d for d in attrs['decisions'] if d['decision_id']==binding['decision_id']]);verify_decision(d)
        identity=one([i for i in decisions if i['candidate_id']==d['candidate_id']])
        if d['candidate_id'] not in published or d['packet_hash']!=m['packet_hash'] or d['evidence']!=identity['evidence'] or d['exact_alias']!=identity['exact_alias']:
            raise ValueError('attribute_source_binding')
        c=one([c for c in packet['cases'] if c['case_id']==d['candidate_id']])
        if not any(a['field']==d['field'] and a['value']==d['value'] for a in c['attribute_proposals']):raise ValueError('unapproved_attribute')
        if binding['decision_hash']!=d['decision_hash']:raise ValueError('attribute_decision_hash')
    return Authority(expected_hash,m['registry_hash'],reg['version'],m['review_hash'],tuple(entries))
