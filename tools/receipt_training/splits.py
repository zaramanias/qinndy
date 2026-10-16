"""Immutable dataset annotation policy; never a parser input."""
from datetime import datetime, timezone
import hashlib
import re
from typing import Annotated, Literal

from pydantic import Field, StrictInt, StrictStr, field_validator
from .contracts import Contract, SHA256
from . import store


class SplitPolicy(Contract):
    schema_version: Literal[1] = 1
    split_id: Annotated[StrictStr, Field(pattern=r'^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$')]
    seed: Annotated[StrictStr, Field(min_length=1)]
    holdout_percent: Annotated[StrictInt, Field(ge=0, le=100)]
    forced_development_receipts: tuple[StrictStr, ...] = ()
    created_at: datetime

    @field_validator('forced_development_receipts')
    @classmethod
    def receipt_ids(cls, values):
        if len(set(values)) != len(values) or any(not store.RID.fullmatch(v) or v == 'r_000000' for v in values):
            raise ValueError('Invalid/duplicate forced development receipt IDs')
        return tuple(sorted(values))

    @field_validator('created_at')
    @classmethod
    def aware_timestamp(cls, value):
        if value.utcoffset() is None:
            raise ValueError('created_at must have timezone')
        return value


def _path(dataset_root, split_id):
    if not isinstance(split_id, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,127}', split_id):
        raise ValueError('Invalid split ID')
    return store._safe(store._open(dataset_root) / 'splits' / (split_id + '.json'))


def load_split_policy(dataset_root, split_id):
    policy = store._json(_path(dataset_root, split_id), SplitPolicy)
    if policy.split_id != split_id:
        raise store.IntegrityError('Split filename/ID mismatch')
    for rid in policy.forced_development_receipts:
        store.load_receipt_source(dataset_root, rid)
    return policy


def store_split_policy(dataset_root, policy):
    policy, data = store._bytes(policy)
    path = _path(dataset_root, policy.split_id)
    for rid in policy.forced_development_receipts:
        store.load_receipt_source(dataset_root, rid)
    store._write_once(path, data)
    return load_split_policy(dataset_root, policy.split_id)


def init_split_policy(dataset_root, split_id, holdout_percent, forced_development_receipts=(), seed=None):
    path = _path(dataset_root, split_id)
    existing = load_split_policy(dataset_root, split_id) if path.exists() else None
    policy = SplitPolicy(split_id=split_id, seed=seed if seed is not None else 'qinndy-receipt-holdout-' + split_id.removeprefix('split_'),
        holdout_percent=holdout_percent, forced_development_receipts=forced_development_receipts,
        created_at=existing.created_at if existing else datetime.now(timezone.utc))
    return store_split_policy(dataset_root, policy)


def source_bucket(seed, source_image_sha256):
    """Full SHA256 integer of UTF-8 seed:lowercase-source-hash, modulo 100."""
    from pydantic import TypeAdapter
    TypeAdapter(SHA256).validate_python(source_image_sha256)
    return int(hashlib.sha256((seed + ':' + source_image_sha256).encode('utf-8')).hexdigest(), 16) % 100


def classify_receipt_split(dataset_root, receipt_id, split_id):
    policy = load_split_policy(dataset_root, split_id)
    source = store.load_receipt_source(dataset_root, receipt_id)
    if receipt_id in policy.forced_development_receipts:
        return 'development'
    return 'holdout' if source_bucket(policy.seed, source.source_image_sha256) < policy.holdout_percent else 'development'


def list_receipts_by_split(dataset_root, split_id, split=None):
    if split not in (None, 'development', 'holdout'):
        raise ValueError('Invalid split')
    load_split_policy(dataset_root, split_id)
    sources = store._sources(store._open(dataset_root))
    rows = [dict(receipt_id=s.receipt_id, split=classify_receipt_split(dataset_root, s.receipt_id, split_id)) for s in sources]
    return [r for r in rows if split is None or r['split'] == split]
