"""Read-only typed product queries. No public API/NL matching or active-pin coupling."""
from assistant_foundation.quantity_semantics import supplement
from dataclasses import dataclass
from datetime import date
from decimal import Decimal,localcontext
import json,re,sqlite3
from pathlib import Path
from types import SimpleNamespace
from assistant_foundation.literal_identity import load_authority,resolve,encode,digest
from assistant_foundation.identity_integration import occurrence

# Explicit historical read trust, independent of the active write deployment pin.
# Retain publications on upgrade; revocation requires separate reviewed policy change.
READ_PUBLICATIONS=(
 '6d520da7e36317fd0ba2badca807ca261dda492641720983e0bcc5d65f0d6333',
 '81fb24967842dd602443fd936beaef58211099e1c7d69df291523c9650bfba7e',
)
from .semantic_publication import PIN as PUBLIC_PIN
READ_PUBLICATIONS=(*READ_PUBLICATIONS,PUBLIC_PIN)
@dataclass(frozen=True)
class ConceptRef:
    namespace: str
    version: str
    concept: str
    def __post_init__(self):
        if self.namespace!='registry_concept:stage7a' or not re.fullmatch(r'[A-Za-z0-9._-]+',self.version) or not re.fullmatch(r'[a-z][a-z0-9_]*',self.concept):
            raise ValueError('invalid_concept_ref')
    @property
    def identity(self):return f'{self.namespace}:{self.version}:{self.concept}'


def decimal(value):
    # Never accept binary floats, exponent/NaN or unbounded input.
    if not isinstance(value,str) or not re.fullmatch(r'\d{1,18}(?:\.\d{1,12})?',value):return None
    n=Decimal(value)
    return n if n.is_finite() else None


def verified(fields,name):
    x=fields.get(name,{})
    return x.get('value') if x.get('status')=='verified' else None


def historical_authorities():
    from .semantic_publication import read
    try:
        versions,historical=read()
        # Same publication can contain multiple semantic versions. Current write
        # selects latest; historical entries use exact legacy metadata selectors.
        from .semantic_publication import PIN
        out={p:a for p,a in historical.items() if ':' not in p}
        out[PIN]=versions[sorted(versions)[-1]]
        return out
    except (OSError,ValueError,KeyError,TypeError):return {}


def _trusted(row,authorities):
    try:
        a=authorities.get(row['authority_manifest_hash'])
        if a is None:return None,'publication_unavailable_or_not_read_trusted'
        p=json.loads(row['parsed_json']);source=json.loads(row['source_json'])
        if digest(row['source_json'].encode())!=row['stored_source_hash'] or row['source_hash']!=row['stored_source_hash']:return None,'source_binding'
        if digest(encode(p))!=row['verification_hash']:return None,'stale_verification_binding'
        item=SimpleNamespace(kind='product',name=row['original_name'],source_lines=json.loads(row['source_lines_json']))
        ev=occurrence(item,p,source,row['source_hash'],f"expense:{row['expense_id']}:item:{row['ordinal']}",row['product_id'])
        result=resolve(ev,a)
        if result['status']!='MATCH':return None,'identity_'+result['reason']
        required={'identity_kind':'concept','namespace':'registry_concept:stage7a','registry_version':a.version,'identity_ref':result['identity'],'concept_id':result['concept_id'],'alias_id':result['alias_id'],'normalization_source':'alias_match','status':'confirmed','registry_hash':a.registry_hash,'review_hash':a.review_hash,'decision_id':result['authority']['decision_id']}
        if any(row[k]!=v for k,v in required.items()) or json.loads(row['evidence_json'])!=result['occurrence_evidence']:return None,'identity_provenance_conflict'
        date.fromisoformat(row['date'])
        return p,None
    except (ValueError,TypeError,KeyError,IndexError,AttributeError):return None,'malformed_or_missing_provenance'


def product_query(db_path, *, user_id, concept_ref, date_from=None, date_to=None):
    """user_id must come from future authenticated backend, never from an LLM tool.
    ISO purchase date interval: [date_from,date_to); neither bound means lifetime
    of accessible persisted data, NOT a complete lifetime claim.
    """
    if type(user_id) is not int or user_id<=0:raise ValueError('invalid_user_scope')
    if not isinstance(concept_ref,ConceptRef):raise ValueError('typed_concept_required')
    for value in (date_from,date_to):
        if value is not None and (not isinstance(value,str) or date.fromisoformat(value).isoformat()!=value):raise ValueError('invalid_date')
    if date_from and date_to and date_from>=date_to:raise ValueError('invalid_period')
    c=sqlite3.connect(Path(db_path).resolve().as_uri()+'?mode=ro',uri=True);c.row_factory=sqlite3.Row
    c.execute('PRAGMA query_only=ON');c.execute('PRAGMA foreign_keys=ON');c.execute('BEGIN')
    try:return _query(c,user_id,concept_ref,date_from,date_to,historical_authorities())
    finally:c.close()


def _query(c,user_id,ref,start,end,authorities):
    args=(user_id,start,start,end,end)
    expenses=c.execute('''SELECT e.id,e.date,s.expense_id AS has_source,v.status AS coverage
        FROM expenses e LEFT JOIN assistant_receipt_sources s ON s.expense_id=e.id
        LEFT JOIN assistant_receipt_coverage v ON v.expense_id=e.id
        WHERE e.user_id=? AND (? IS NULL OR e.date>=?) AND (? IS NULL OR e.date<?) ORDER BY e.date,e.id''',args).fetchall()
    # Scope ownership before reading item/provenance; no raw-string product search.
    rows=c.execute('''SELECT i.id AS item_id,i.expense_id,i.ordinal,i.raw_text,i.original_name,i.product_id,i.source_lines_json,
        e.date,e.company,q.parsed_json,s.source_json,s.source_hash AS stored_source_hash,
        x.identity_kind,x.namespace,x.registry_version,x.concept_id,x.identity_ref,x.alias_id,x.normalization_source,x.status,
        x.authority_manifest_hash,x.registry_hash,x.review_hash,x.decision_id,x.source_hash,x.evidence_json,x.verification_hash
        FROM assistant_receipt_items i JOIN expenses e ON e.id=i.expense_id
        LEFT JOIN occurrence_concept_identity x ON x.item_id=i.id
        LEFT JOIN assistant_item_quantities q ON q.item_id=i.id
        LEFT JOIN assistant_receipt_sources s ON s.expense_id=e.id
        WHERE e.user_id=? AND (? IS NULL OR e.date>=?) AND (? IS NULL OR e.date<?)
        ORDER BY e.date DESC,e.id DESC,i.ordinal,i.id''',args).fetchall()
    found=[];rejected=[];trusted_count=0;missing_identity=0
    totals={};spend_known=0;units=Decimal(0);units_known=0;physical=Decimal(0);physical_known=0
    with localcontext() as ctx:
        ctx.prec=64
        for r in rows:
            if r['identity_ref'] is None:
                missing_identity+=1;continue
            p,reason=_trusted(r,authorities)
            if reason:
                rejected.append({'item_id':r['item_id'],'reason':reason});continue
            trusted_count+=1
            if r['identity_ref']!=ref.identity:continue
            v=p.get('verification',{});elig=p.get('eligibility',{})
            amount=decimal(verified(v,'line_total'));currency=verified(v,'currency')
            spend_ok=elig.get('spend') is True and amount is not None and isinstance(currency,str) and bool(re.fullmatch(r'[A-Z]{3}',currency))
            q=decimal(verified(v,'purchase_quantity'))
            qok=(elig.get('purchased_units') is True and verified(v,'quantity_semantics')=='purchase_line_units' and p.get('purchase_unit')=='pcs' and q is not None and q>0)
            semantic=supplement(r,p,user_id)
            if not qok and semantic['purchase_units'] is not None:
                q=Decimal(semantic['purchase_units']);qok=True
            physical_value=semantic['physical_item_count'] if qok else None
            if physical_value is not None:physical+=Decimal(physical_value);physical_known+=1
            if spend_ok:totals[currency]=totals.get(currency,Decimal(0))+amount;spend_known+=1
            if qok:units+=q;units_known+=1
            found.append({'item_id':r['item_id'],'expense_id':r['expense_id'],'ordinal':r['ordinal'],'date':r['date'],'company':r['company'],'raw_text':r['raw_text'],'original_name':r['original_name'],'concept':r['identity_ref'],
                'verified_line_total':str(amount) if spend_ok else None,'currency':currency if spend_ok else None,
                'physical_item_count':physical_value,'purchase_units':str(q) if qok else None,'purchase_units_semantics':'purchase_line_units' if qok else None,
                'spend_unavailable_reason':None if spend_ok else 'requires_verified_line_total_currency_and_spend_eligibility',
                'purchase_units_unavailable_reason':None if qok else 'requires_explicit_verified_purchase_line_units_semantics_and_quantity',
                'provenance':{k:r[k] for k in ('authority_manifest_hash','registry_hash','review_hash','decision_id','alias_id','source_hash','verification_hash')}})
    n=len(found)
    def coverage(known):return {'status':'COMPLETE' if n>0 and known==n else 'PARTIAL' if known else 'UNKNOWN','included':known,'unknown':n-known,'complete_for_matches':known==n,'scope':'trusted_matches_only'}
    persisted=[e for e in expenses if e['has_source'] is not None]
    warnings=['Only confirmed persisted matches; absence is not proof of no purchases.','No cross-version concept merging; query the explicit reviewed version.']
    if missing_identity or rejected:warnings.append('Some persisted product occurrences have no trusted identity.')
    if len(persisted)<len(expenses):warnings.append('Some expenses have no receipt product persistence; no full-period/lifetime claim.')
    if n and units_known<n:warnings.append('Verified pcs alone does not establish explicit purchase_line_units semantics.')
    return {'contract_version':'stage8-1-v2','concept':ref.identity,'period':{'date_from':start,'date_to_exclusive':end,'field':'expenses.date'},'occurrence_count':n,'receipts_count':len({x['expense_id'] for x in found}),
        'verified_spend_by_currency':{k:str(v) for k,v in sorted(totals.items())},'spend_coverage':coverage(spend_known),'zero_matches':n==0,
        'latest_purchase':found[0] if found else None,'occurrences':found,
        'purchase_units':{'known_value':str(units) if units_known else None,'semantics':'purchase_line_units','coverage':coverage(units_known)},
        'physical_items':{'known_value':str(physical) if physical_known else None,'semantics':'physical_item_count','coverage':coverage(physical_known)},
        'unsupported_dimensions':{k:{'value':None,'status':'UNKNOWN','reason':'separate_authoritative_semantic_reader_not_implemented; never inferred from pcs'} for k in ('volume','weight','package_count')},
        'coverage':{'matched_occurrences':n,'queried_expenses':len(expenses),'queried_receipts_with_product_persistence':len(persisted),'persisted_product_occurrences':len(rows),'trusted_identity_occurrences':trusted_count,'unnormalized_occurrences':missing_identity,'untrusted_identity_occurrences':len(rejected),
            'identity_coverage_status':'PARTIAL' if expenses else 'UNKNOWN','product_identification_complete':False,
            'historical_backfill_status':'INCOMPLETE_PERSISTENCE' if len(persisted)<len(expenses) else 'NOT_ATTESTED','historical_backfill_execution':'UNKNOWN (no authoritative completion ledger)',
            'earliest_queryable_date':min((e['date'] for e in persisted),default=None),'earliest_date_scope':'observed persisted receipts within query; not a completeness boundary'},
        'excluded_identities':rejected,'warnings':warnings}
