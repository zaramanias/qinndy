"""Optional post-verification identity overlay; no matching, persistence or evidence edits.

product_id/alias references point to existing registries, not a new product catalog.
This contract does not grant any verification or query capability.
"""
from dataclasses import dataclass, asdict
import json
from decimal import Decimal, InvalidOperation

VERSION = 'product-normalization-contract-v1'
SOURCES = frozenset({'receipt_explicit', 'deterministic_normalization', 'alias_match',
                     'external_identity', 'human_confirmed'})
FIELDS = frozenset({'normalized_name', 'brand', 'variant', 'category', 'package_size', 'pack_count'})

@dataclass(frozen=True)
class Field:
    name: str
    value: str
    source: str
    source_version: str
    evidence_refs: tuple[str, ...]
    status: str = 'unknown'
    unit: str | None = None

    def __post_init__(self):
        if self.name not in FIELDS or self.source not in SOURCES:
            raise ValueError('unsupported_normalization_field_or_source')
        if self.status not in {'unknown', 'probable', 'confirmed'}:
            raise ValueError('invalid_field_status')
        if not isinstance(self.value,str) or not self.value.strip() or not self.source_version:
            raise ValueError('missing_field_value_or_version')
        if not isinstance(self.evidence_refs,tuple) or not all(isinstance(x,str) and x.strip() for x in self.evidence_refs):
            raise ValueError('invalid_evidence_refs')
        if self.status != 'unknown' and not self.evidence_refs:
            raise ValueError('evidence_required')
        if self.name in {'package_size','pack_count'}:
            # Receipt-facing numeric descriptors require direct evidence, never catalog inference.
            if self.source not in {'receipt_explicit','human_confirmed'}:
                raise ValueError('receipt_numeric_evidence_required')
            try:n=Decimal(self.value)
            except InvalidOperation:raise ValueError('invalid_numeric_descriptor') from None
            if not n.is_finite() or n<=0:raise ValueError('invalid_numeric_descriptor')
            if self.name=='pack_count' and (n!=n.to_integral_value() or self.unit is not None):
                raise ValueError('invalid_pack_count')
            if self.name=='package_size' and self.unit not in {'g','kg','ml','l'}:
                raise ValueError('explicit_physical_unit_required')
        elif self.unit is not None:
            raise ValueError('unexpected_unit')

@dataclass(frozen=True)
class AliasReference:
    """Reference to an existing alias; never an automatically accepted new alias."""
    alias_id: str
    registry: str
    version: str
    status: str
    evidence_refs: tuple[str, ...]

    def __post_init__(self):
        if self.status not in {'reviewed','candidate','rejected'}:
            raise ValueError('invalid_alias_status')
        if not all(isinstance(x,str) and x.strip() for x in (self.alias_id,self.registry,self.version)):
            raise ValueError('invalid_alias_reference')
        if not isinstance(self.evidence_refs,tuple) or not all(isinstance(x,str) and x.strip() for x in self.evidence_refs):
            raise ValueError('invalid_alias_evidence')

@dataclass(frozen=True)
class Normalization:
    """Occurrence-bound optional overlay. raw_name is literal, not canonical."""
    occurrence_ref: str
    raw_name: str
    product_id: str | None = None
    fields: tuple[Field, ...] = ()
    aliases: tuple[AliasReference, ...] = ()
    version: str = VERSION

    def __post_init__(self):
        if self.version != VERSION:raise ValueError('unsupported_contract_version')
        if not isinstance(self.occurrence_ref,str) or not self.occurrence_ref or not isinstance(self.raw_name,str):
            raise ValueError('invalid_occurrence')
        if not isinstance(self.fields,tuple) or not all(isinstance(f,Field) for f in self.fields):raise ValueError('invalid_fields')
        if not isinstance(self.aliases,tuple) or not all(isinstance(a,AliasReference) for a in self.aliases):raise ValueError('invalid_aliases')
        if len({f.name for f in self.fields})!=len(self.fields):raise ValueError('duplicate_field')
        if self.product_id is not None:
            if not isinstance(self.product_id,str) or not self.product_id.strip():raise ValueError('invalid_product_id')
            if not any(a.status=='reviewed' and a.evidence_refs for a in self.aliases):
                raise ValueError('identity_requires_reviewed_reference')
        # References remain assertions, not authority: registry/version resolution belongs
        # to a future trusted integration. No search eligibility is granted here.

    def to_dict(self):
        return json.loads(json.dumps(asdict(self),ensure_ascii=False))

    @classmethod
    def from_dict(cls, data):
        allowed={'occurrence_ref','raw_name','product_id','fields','aliases','version'}
        if set(data)-allowed:raise ValueError('unknown_contract_fields')
        payload=dict(data)
        payload['fields']=tuple(Field(**{**f,'evidence_refs':tuple(f.get('evidence_refs',()))}) for f in data.get('fields',()))
        payload['aliases']=tuple(AliasReference(**{**a,'evidence_refs':tuple(a.get('evidence_refs',()))}) for a in data.get('aliases',()))
        return cls(**payload)
