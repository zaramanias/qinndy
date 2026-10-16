"""Pinned query-language authority only. No receipt/DB/provider/tool dependencies."""
import hashlib,json,re,unicodedata
from dataclasses import dataclass,asdict
from pathlib import Path

EXPECTED_MANIFEST_HASH='542c2893125e66917114854ba07ced77e0f2cdac1e1a4a6379cbb82fd7478483'
VERSION='query-vocabulary-v2'
ROOT=Path(__file__).parent/'public_query_authority'

def safe_key(s):return ' '.join(unicodedata.normalize('NFC',s).casefold().split())
def digest(b):return hashlib.sha256(b).hexdigest()
def encode(x):return json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()

@dataclass(frozen=True)
class QueryConceptRef:
    namespace:str
    version:str
    concept:str
    def to_dict(self):return asdict(self)

@dataclass(frozen=True)
class Mapping:
    phrase:str
    language:str
    key:str
    target:QueryConceptRef
    decision_id:str

@dataclass(frozen=True)
class Resolution:
    status:str
    targets:tuple[QueryConceptRef,...]=()
    vocabulary_version:str=VERSION

class AuthorityError(ValueError):pass

def _require(condition):
    if not condition:raise AuthorityError('invalid_query_vocabulary_authority')

def _blob(folder,h):
    _require(isinstance(h,str) and re.fullmatch('[0-9a-f]{64}',h))
    b=(folder/(h+'.json')).read_bytes();_require(len(b)<=1000000 and digest(b)==h)
    return json.loads(b)

def _load(folder,pin):
    try:
        _require(pin==EXPECTED_MANIFEST_HASH)
        from .semantic_publication import read, PIN as semantic_pin
        m=_blob(folder,pin)
        _require(set(m)=={'schema','semantic_publication','records'} and m['schema']=='public-query-vocabulary-v1' and m['semantic_publication']==semantic_pin)
        versions,_=read();out=[];seen=set()
        _require(type(m['records']) is list and 0<len(m['records'])<=1000)
        for r in m['records']:
            _require(set(r)=={'phrase','language','target','review_id'})
            _require(r['review_id']=='user-authorized-query-privacy-transition-v1' and r['language'] in ('ru','es','en'))
            _require(type(r['phrase']) is str and 0<len(r['phrase'])<=256)
            t=r['target'];_require(set(t)=={'namespace','version','concept'})
            _require(t['namespace']=='registry_concept:stage7a' and t['version'] in versions and t['concept'] in {e[2] for e in versions[t['version']].entries})
            k=(r['language'],safe_key(r['phrase']));_require(k not in seen);seen.add(k)
            out.append(Mapping(r['phrase'],r['language'],k[1],QueryConceptRef(**t),r['review_id']))
        return tuple(out)
    except Exception:raise AuthorityError('query_vocabulary_unavailable') from None


def _resolve(mappings,phrase,language):
    if not isinstance(phrase,str) or len(phrase)>256 or language not in (None,'unknown','ru','es','en'):return Resolution('UNKNOWN')
    refs={m.target for m in mappings if m.key==safe_key(phrase) and (language in (None,'unknown') or m.language==language)}
    targets=tuple(sorted(refs,key=lambda r:(r.namespace,r.version,r.concept)))
    return Resolution('RESOLVED' if len(targets)==1 else 'AMBIGUOUS' if targets else 'UNKNOWN',targets)

def resolve_query_phrase(phrase,language=None):
    """Authority failure raises safe AuthorityError; never executes a query or guesses."""
    return _resolve(_load(ROOT/EXPECTED_MANIFEST_HASH,EXPECTED_MANIFEST_HASH),phrase,language)
