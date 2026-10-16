"""Occurrence-bound quantity supplement. No alias/query vocabulary or financial inference."""
import hashlib,json,re
from decimal import Decimal,localcontext

DOMAIN='product_quantity_semantics'
def encode(x):return json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()
def digest(x):return hashlib.sha256(encode(x)).hexdigest()

def binding(row):
    # Exact occurrence, owner and existing parsed/source/identity chain; never alias scope.
    fields=('item_id','expense_id','ordinal','original_name','raw_text','source_hash','verification_hash','identity_ref','authority_manifest_hash')
    return {**{k:row[k] for k in fields},'owner_scope_hash':digest({'owner':row['owner']})}

def _evaluate(row,parsed,authority,expected_hash,*,independently_trusted=False):
    result={'purchase_units':None,'physical_item_count':None,'package_count':None,'volume':None,'weight':None,'reason':'missing_or_untrusted_semantics'}
    if not independently_trusted or not authority:return result
    if digest(authority)!=expected_hash or authority.get('domain')!=DOMAIN or authority.get('scope')!='occurrence':return result
    if authority.get('binding')!=binding(row):return {**result,'reason':'scope_or_evidence_mismatch'}
    if digest(parsed)!=row['verification_hash']:return {**result,'reason':'stale_parsed_evidence'}
    a=authority.get('assertions',{})
    if a!=dict(quantity_semantics='purchase_line_units',sale_unit='piece',physical_items_per_sale_unit='1'):return result
    v=parsed.get('verification',{});q=v.get('purchase_quantity',{})
    existing=v.get('quantity_semantics',{})
    if existing.get('status')=='verified' and existing.get('value')!='purchase_line_units':return {**result,'reason':'conflicting_receipt_semantics'}
    value=q.get('value')
    if q.get('status')!='verified' or parsed.get('eligibility',{}).get('purchased_units') is not True or parsed.get('purchase_unit')!='pcs':return {**result,'reason':'quantity_not_verified_or_eligible'}
    if not isinstance(value,str) or not re.fullmatch(r'\d{1,18}(?:\.\d{1,12})?',value):return result
    quantity=Decimal(value)
    if quantity<=0 or quantity!=quantity.to_integral_value():return {**result,'reason':'piece_quantity_not_positive_integer'}
    with localcontext() as ctx:
        ctx.prec=64
        physical=quantity*Decimal(a['physical_items_per_sale_unit'])
    return {**result,'purchase_units':str(quantity),'physical_item_count':str(physical),'reason':'verified_receipt_plus_occurrence_bound_human_semantics'}

def supplement(row,parsed,owner):
    """Legacy occurrence-only supplements retired by explicit compatibility policy.

    Independently persisted verification remains handled by the scoped reader.
    No private selector, approval corpus or reusable quantity rule is loaded.
    """
    return {'purchase_units':None,'physical_item_count':None,'package_count':None,
            'volume':None,'weight':None,'reason':'legacy_occurrence_authority_unbound'}
