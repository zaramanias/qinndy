"""Build-only validation of legacy private review bundles; never in runtime manifest."""
import json,re
from assistant_foundation.literal_identity import Authority,digest,encode,one,key
def load_authority(manifest_blob, expected_manifest_hash, blobs):
    """Expected hash comes ONLY from deployment configuration. Raises on invalid input.
    blobs is a content-addressed map; pinned manifest is an approved publication
    of the validated Stage7-5B chain, not an arbitrary reviewed-string registry.
    """
    if digest(manifest_blob)!=expected_manifest_hash:raise ValueError('manifest_hash')
    m=json.loads(manifest_blob)
    if m['schema']=='bounded-literal-authority-v2':
        from tools.authority_publication.private_expansion import load_expansion
        return load_expansion(manifest_blob,expected_manifest_hash,blobs)
    if m['schema']!='bounded-literal-authority-v1':raise ValueError('manifest_schema')
    def get(h):
        b=blobs[h]
        if digest(b)!=h:raise ValueError('artifact_hash')
        return json.loads(b)
    reg=get(m['registry_hash']);human=get(m['human_hash']);packet=get(m['packet_hash']);review=get(m['review_hash']);bindings=get(m['bindings_hash'])['identity'];sources=get(m['sources_hash'])
    if reg['version']!=m['registry_version'] or packet['registry_hash']!=m['registry_hash'] or human['packet_hashes']['review_packet.json']!=m['packet_hash']:raise ValueError('registry_packet_version')
    if review['native_human_hash']!=m['human_hash'] or review['packet_hash']!=m['packet_hash']:raise ValueError('review_chain')
    if len(set(m['allowed_aliases']))!=len(m['allowed_aliases']):raise ValueError('duplicate_allowlist')
    entries=[]
    for aid in m['allowed_aliases']:
        a=one([a for a in reg['aliases'] if a['id']==aid]);b=one([b for b in bindings if b['alias_id']==aid]);d=one([d for d in human['decisions'] if d['alias_id']==aid]);rd=one([d for d in review['decisions'] if d['alias_id']==aid]);s=sources[b['source_ref']]
        identity=f"registry_concept:stage7a:{reg['version']}:{a['concept']}"
        if not re.fullmatch(r'registry_concept:stage7a:[A-Za-z0-9._-]+:[a-z0-9_-]+',identity):raise ValueError('namespace')
        if a['status']!='reviewed' or a['concept'] not in reg['products'] or b['identity']!=identity or b['granularity']!='concept' or b['status']!='confirmed':raise ValueError('alias_authority')
        if b['registry_hash']!=m['registry_hash'] or b['review_hash']!=m['review_hash'] or b['review_version']!=review['version']:raise ValueError('binding_pin')
        if {k:v for k,v in b.items() if k!='review_hash'}!=rd:raise ValueError('canonical_review_decision')
        if b['provenance']['original_decision']!=d or b['provenance']['original_human_hash']!=m['human_hash']:raise ValueError('human_decision')
        if d['identity_decision']!='confirmed' or d['confirmed_concept']!=a['concept'] or d['concept_namespace']!=identity or not d['reviewer']:raise ValueError('human_authority')
        if b['source_ref']!=d['source_ref'] or s['occurrence_ref']!=d['source_ref'] or b['native_source_hash']!=d['source_hash'] or b['literal_name']!=d['literal_name']:raise ValueError('source_reference_conflict')
        if s['name_kind']!='literal_name' or s['verification']!='verified' or digest(encode(s))!=b['source_hash'] or s['native_source_hash']!=d['source_hash'] or s['name']!=d['literal_name'] or key(s['name'])!=key(a['text']):raise ValueError('source_binding')
        c=one([c for c in packet['cases'] if c['alias_id']==aid]);e=one([e for e in c['evidence'] if e['primary']])
        if c['review_status']!='review-ready' or c['blocked_reasons'] or e['source_hash']!=d['source_hash'] or e['occurrence_ref']!=d['source_ref'] or e['literal_name']!=d['literal_name']:raise ValueError('packet_source')
        native=get(s['native_source_hash']);i=s['selector']['line'];raw=native['lines'][i]
        item=one([x for x in native['items'] if x['raw']==raw]);name=item['verification']['name']
        if name['status']!='verified' or name['value']!=s['name'] or item['parsed_product']!=s['name']:raise ValueError('native_verification')
        obs={o['source_index']:o for o in native['geometry']['observations']}
        if sum(s['name'] in obs[j]['raw_text'] for j in native['geometry']['line_sources'][i])!=1:raise ValueError('native_literal')
        if len([x for x in reg['aliases'] if x['status']=='reviewed' and key(x['text'])==key(a['text'])])!=1:raise ValueError('conflicting_alias')
        entries.append((key(a['text']),aid,a['concept'],identity,b['decision_id']))
    return Authority(expected_manifest_hash,m['registry_hash'],reg['version'],m['review_hash'],tuple(entries))
