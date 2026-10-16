"""Internal authenticated read-only boundary. No endpoint, LLM or write operations."""
from dataclasses import dataclass,asdict
from datetime import date
from pathlib import Path
import json,logging,sqlite3,time
from assistant_foundation import product_query as reader
from assistant_foundation.literal_identity import digest

LOG=logging.getLogger(__name__)
_SCOPE_TOKEN=object()
DEFAULT_LIMIT=20
MAX_LIMIT=100
MAX_OFFSET=10000

@dataclass(frozen=True)
class _Scope:
    user_id:int
    token:object

@dataclass(frozen=True)
class QueryError:
    code:str

@dataclass(frozen=True)
class QueryResponse:
    ok:bool
    operation:str
    result:dict|None=None
    error:QueryError|None=None
    schema_version:str='product-query-service-v2'
    def to_dict(self):return asdict(self)

class _BoundaryError(Exception):
    def __init__(self,code):self.code=code


def _validate_concept(ref):
    if not isinstance(ref,reader.ConceptRef):raise _BoundaryError('invalid_concept')
    # Validate against approved historical registry, not only aliases or active write pin.
    refs=[a for a in reader.historical_authorities().values() if a.version==ref.version]
    if not refs:raise _BoundaryError('unsupported_publication')
    if ref.namespace!='registry_concept:stage7a':raise _BoundaryError('invalid_concept')
    from .semantic_publication import catalog
    concepts=catalog(ref.version)
    if ref.concept not in concepts:raise _BoundaryError('invalid_concept')


def _validate_dates(start,end):
    try:
        for x in (start,end):
            if x is not None and (not isinstance(x,str) or date.fromisoformat(x).isoformat()!=x):raise ValueError()
        if start is not None and end is not None and start>=end:raise ValueError()
    except (ValueError,TypeError):raise _BoundaryError('invalid_date_range') from None


def _occurrence(x):
    if x is None:return None
    return {k:x[k] for k in ('item_id','expense_id','ordinal','date','company','raw_text','original_name','concept','verified_line_total','currency','purchase_units','physical_item_count','purchase_units_semantics','spend_unavailable_reason','purchase_units_unavailable_reason')}


def _metadata(q):
    cov=q['coverage'];codes=[]
    if q['zero_matches']:codes.append('ZERO_CONFIRMED_MATCHES')
    if not cov['product_identification_complete']:codes.append('INCOMPLETE_PRODUCT_IDENTIFICATION')
    if cov['historical_backfill_status']=='INCOMPLETE_PERSISTENCE':codes.append('INCOMPLETE_PERSISTENCE')
    if cov['historical_backfill_execution'].startswith('UNKNOWN'):codes.append('BACKFILL_NOT_ATTESTED')
    if q['purchase_units']['coverage']['status']=='UNKNOWN':codes.append('PURCHASE_UNITS_UNKNOWN')
    if q['excluded_identities']:codes.append('UNTRUSTED_IDENTITIES_EXCLUDED')
    codes.append('PACKAGE_VOLUME_WEIGHT_UNSUPPORTED')
    return {'coverage':cov,'warnings':codes,'claims':{'confirmed_matches_only':True,'zero_confirmed_matches':q['zero_matches'],'complete_lifetime_claim_allowed':False,'product_identification_complete':cov['product_identification_complete'],'historical_coverage_status':cov['identity_coverage_status']}}


class ProductQueryService:
    """Construct ONLY via backend authentication adapter, never from tool JSON.

    Python callers are trusted backend code; this is not a cryptographic capability.
    Future tools get a bound service instance, no user_id/path/auth-context arguments.
    """
    def __init__(self,scope,db_path):
        self._scope=scope
        self._db_path=db_path

    @classmethod
    def _from_authenticated_user(cls,user_id,db_path):
        if type(user_id) is not int or user_id<=0:raise ValueError('unauthorized_scope')
        return cls(_Scope(user_id,_SCOPE_TOKEN),db_path)

    def product_summary(self,concept_ref,*,date_from=None,date_to=None):
        return self._run('product_summary',concept_ref,date_from,date_to)

    def product_history(self,concept_ref,*,date_from=None,date_to=None,limit=DEFAULT_LIMIT,offset=0):
        return self._run('product_history',concept_ref,date_from,date_to,limit,offset)

    def _run(self,op,ref,start,end,limit=None,offset=0):
        began=time.monotonic()
        try:
            if not isinstance(self._scope,_Scope) or self._scope.token is not _SCOPE_TOKEN or type(self._scope.user_id) is not int or self._scope.user_id<=0:
                raise _BoundaryError('unauthorized_scope')
            _validate_concept(ref);_validate_dates(start,end)
            if op=='product_history' and (type(limit) is not int or not 1<=limit<=MAX_LIMIT or type(offset) is not int or not 0<=offset<=MAX_OFFSET):
                raise _BoundaryError('invalid_pagination')
            q=reader.product_query(self._db_path,user_id=self._scope.user_id,concept_ref=ref,date_from=start,date_to=end)
            common={'concept_ref':q['concept'],'period':q['period'],**_metadata(q)}
            if op=='product_summary':
                result={**common,'occurrence_count':q['occurrence_count'],'receipts_count':q['receipts_count'],'verified_spend_by_currency':q['verified_spend_by_currency'],'spend_coverage':q['spend_coverage'],'latest_purchase':_occurrence(q['latest_purchase']),'physical_items':q['physical_items'],'purchase_units':q['purchase_units'],'unsupported_dimensions':q['unsupported_dimensions']}
            else:
                page=q['occurrences'][offset:offset+limit];next_offset=offset+len(page)
                has_more=next_offset<q['occurrence_count']
                result={**common,'occurrences':[_occurrence(x) for x in page],'total_matched_occurrences':q['occurrence_count'],'pagination':{'limit':limit,'offset':offset,'returned':len(page),'has_more':has_more,'next_offset':next_offset if has_more and next_offset<=MAX_OFFSET else None,'range_narrowing_required':has_more and next_offset>MAX_OFFSET,'consistency':'snapshot within call; offset pages may shift after new writes'}}
            # No names, amounts, user IDs, SQL, paths, provenance or exception messages in logs.
            LOG.info('product_query op=%s namespace=%s version=%s concept=%s matches=%d elapsed_ms=%d',op,ref.namespace,ref.version,ref.concept,q['occurrence_count'],int((time.monotonic()-began)*1000))
            return QueryResponse(True,op,result=result)
        except _BoundaryError as e:code=e.code
        except (sqlite3.OperationalError,OSError):code='query_unavailable'
        except Exception:code='internal_integrity_failure'
        LOG.warning('product_query op=%s error=%s elapsed_ms=%d',op,code,int((time.monotonic()-began)*1000))
        return QueryResponse(False,op,error=QueryError(code))
