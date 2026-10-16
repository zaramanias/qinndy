"""Trusted writer post-verification boundary; no public/request verification flags."""
import functools,json,logging
from pathlib import Path
from assistant_foundation.literal_identity import digest,encode,load_authority,post_verification_overlay
LOG=logging.getLogger(__name__)
ROOT=Path(__file__).resolve().parents[1]
# Deployment-controlled immutable publication pin; NEVER derived from a request.
EXPECTED_MANIFEST_HASH='17d16a88e15a0bc7ca779c193747e2163e9a3fbcb01a89121039c296f0635641'

def _load():
    from .semantic_publication import read
    versions,historical=read()
    if EXPECTED_MANIFEST_HASH in historical:return historical[EXPECTED_MANIFEST_HASH]
    from .semantic_publication import PIN
    if EXPECTED_MANIFEST_HASH!=PIN:raise ValueError('unsupported_identity_pin')
    return versions[sorted(versions)[-1]]

@functools.lru_cache(maxsize=1)
def authority():
    try:return _load()
    except Exception:
        LOG.warning('product_identity authority_unavailable')
        return None

def occurrence(item,parsed,source,source_hash,occurrence_ref,existing_identity=None):
    if item.kind!='product':raise ValueError('not_product')
    name=parsed['verification']['name']
    if name['status']!='verified' or name['value']!=item.name:raise ValueError('unverified_name')
    g=source.get('geometry')
    if not g or g.get('coordinates')!='normalized-bottom-left' or g.get('warnings'):raise ValueError('missing_native_binding')
    observations={o['source_index']:o for o in g['observations']}
    if len(observations)!=len(g['observations']):raise ValueError('duplicate_observation')
    matches=[]
    for i in item.source_lines:
        for oid in g['line_sources'][i]:
            o=observations[oid];raw=o['raw_text'];literal=name['value'];start=raw.find(literal)
            if start>=0:
                if raw.find(literal,start+1)>=0:raise ValueError('duplicate_literal')
                matches.append((o,start))
    if len(matches)!=1:raise ValueError('nonunique_literal')
    o,start=matches[0]
    return {'kind':'product','evidence_kind':'literal_name','literal_name':name['value'],'name_verification':name,
            'native_text':o['raw_text'],'span':[start,start+len(name['value'])],'source_index':o['source_index'],
            'source_hash':source_hash,'occurrence_ref':occurrence_ref,'conflicting_identity':existing_identity}

def after_verification(item,parsed,source,source_hash,occurrence_ref,existing_identity=None):
    """Writer-owned structures only. Exceptions never abort expense persistence.
    Result is ephemeral; callers must not serialize overlay into existing columns.
    """
    try:
        a=authority()
        if a is None:return parsed
        try:e=occurrence(item,parsed,source,source_hash,occurrence_ref,existing_identity)
        except (ValueError,KeyError,TypeError,IndexError):
            LOG.debug('product_identity occurrence_ineligible');return parsed
        result=post_verification_overlay(parsed,e,a)
        LOG.debug('product_identity %s','matched' if result is not parsed else 'abstained')
        return result
    except Exception:
        LOG.warning('product_identity adapter_failure')
        return parsed
