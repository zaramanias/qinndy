"""Receipt-level v1 file contracts. GOLD is never a parser-side input."""
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import (BaseModel, ConfigDict, Field, JsonValue, StrictBool,
                      StrictInt, StrictStr, field_validator, model_validator)
from mobile_ocr import MobileOCR
from receipt_models import ReceiptContext, ReceiptResult

from .hashing import canonical_json, content_sha256

SHA256 = Annotated[StrictStr, Field(pattern=r'^[0-9a-f]{64}$')]
NonEmpty = Annotated[StrictStr, Field(min_length=1)]
PositiveInt = Annotated[StrictInt, Field(ge=1)]


class Contract(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True, allow_inf_nan=False)

    @field_validator('schema_version', mode='before', check_fields=False)
    @classmethod
    def version_one(cls, value):
        if type(value) is not int or value != 1:
            raise ValueError('schema_version must be integer 1')
        return value


def iso_date(value: str) -> str:
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError('Expected YYYY-MM-DD')
    return value


class CaptureMetadata(Contract):
    engine_version: StrictStr | None = None
    os_version: StrictStr | None = None
    app_build: StrictStr | None = None
    settings: dict[str, JsonValue] | None = None
    image_width: PositiveInt | None = None
    image_height: PositiveInt | None = None

    @field_validator('settings')
    @classmethod
    def finite_json(cls, value):
        canonical_json(value)
        return value


class SnapshotContent(Contract):
    schema_version: Literal[1] = 1
    receipt_id: NonEmpty
    source_image_sha256: SHA256 | None = None
    processed_image_sha256: SHA256
    capture: CaptureMetadata = Field(default_factory=CaptureMetadata)
    ocr: MobileOCR
    created_at: datetime

    @field_validator('ocr', mode='before')
    @classmethod
    def validate_copy(cls, value):
        # Existing DTO remains the sole OCR schema. Detach mutable caller models.
        if isinstance(value, MobileOCR):
            value = value.model_dump(mode='json')
        return MobileOCR.model_validate(value)


class FrozenOCRSnapshot(SnapshotContent):
    snapshot_id: Annotated[StrictStr, Field(pattern=r'^ocr_[0-9a-f]{64}$')]

    def semantic_content(self) -> dict:
        return self.model_dump(mode='json', exclude={'snapshot_id', 'created_at'})

    @property
    def ocr_payload_sha256(self) -> str:
        return content_sha256(self.ocr.model_dump(mode='json'))

    @property
    def snapshot_sha256(self) -> str:
        return content_sha256(self.semantic_content())

    @model_validator(mode='after')
    def bound_identity(self):
        if self.snapshot_id != 'ocr_' + self.snapshot_sha256:
            raise ValueError('snapshot_id must match semantic content hash')
        return self

    @classmethod
    def create(cls, **values):
        """Derive ID from validated normalized fields; does not persist anything."""
        fields = SnapshotContent.model_validate(values)
        normalized = fields.model_dump(mode='json')
        semantic = {k: v for k, v in normalized.items() if k != 'created_at'}
        return cls.model_validate({**normalized, 'snapshot_id': 'ocr_' + content_sha256(semantic)})


class GoldField(Contract):
    state: Literal['unreviewed', 'value', 'unknown']
    value: StrictStr | None = None

    @model_validator(mode='after')
    def decision(self):
        if self.state == 'value':
            if self.value is None or not self.value.strip():
                raise ValueError('value state requires a non-empty string')
        elif self.value is not None:
            raise ValueError('Only value state may contain a value')
        return self


class GoldDate(GoldField):
    @field_validator('value')
    @classmethod
    def date_value(cls, value):
        return iso_date(value) if value is not None else None


class GoldTotal(GoldField):
    @field_validator('value')
    @classmethod
    def decimal_value(cls, value):
        if value is not None:
            import re
            if not re.fullmatch(r'-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?', value):
                raise ValueError('Expected exact plain decimal string')
            if not Decimal(value).is_finite():
                raise ValueError('Expected finite decimal')
        return value


class ReceiptGold(Contract):
    schema_version: Literal[1] = 1
    receipt_id: NonEmpty
    gold_revision: PositiveInt
    source_image_sha256: SHA256 | None = None
    merchant: GoldField
    date: GoldDate
    total: GoldTotal
    category: GoldField
    created_at: datetime
    reviewed_at: datetime | None = None
    reviewer: StrictStr | None = None
    note: StrictStr | None = None


class SourceIdentity(Contract):
    git_head: Annotated[StrictStr, Field(pattern=r'^[0-9a-f]{40}(?:[0-9a-f]{24})?$')] | None = None
    dirty: StrictBool
    bundle_sha256: SHA256


class RuntimeIdentity(Contract):
    python_version: NonEmpty
    pydantic_version: NonEmpty
    unicode_version: NonEmpty
    decimal_precision: PositiveInt
    decimal_rounding: Literal['ROUND_CEILING', 'ROUND_DOWN', 'ROUND_FLOOR',
                             'ROUND_HALF_DOWN', 'ROUND_HALF_EVEN', 'ROUND_HALF_UP',
                             'ROUND_UP', 'ROUND_05UP']
    decimal_traps: dict[str, StrictBool]


class ContextSnapshot(Contract):
    language: StrictStr | None = None
    country: StrictStr | None = None

    @classmethod
    def from_context(cls, context: ReceiptContext):
        return cls(language=context.language, country=context.country)


class ParserInputs(Contract):
    requested_context: ContextSnapshot | None
    detected_context: ContextSnapshot
    effective_context: ContextSnapshot
    fallback_date: StrictStr | None
    resolver_mode: Literal['disabled'] = 'disabled'

    @field_validator('fallback_date')
    @classmethod
    def fallback(cls, value):
        return iso_date(value) if value is not None else None


class PreprocessingIdentity(Contract):
    identifier: NonEmpty
    bundle_sha256: SHA256


class RunMetadata(Contract):
    schema_version: Literal[1] = 1
    run_id: NonEmpty
    created_at: datetime
    source: SourceIdentity
    runtime: RuntimeIdentity
    inputs: ParserInputs
    preprocessing: PreprocessingIdentity


class ReceiptPrediction(Contract):
    """Wire projection of ReceiptResult, without another domain implementation."""
    merchant: StrictStr
    category: StrictStr
    total: Annotated[float, Field(strict=True, allow_inf_nan=False)]
    date: StrictStr | None

    @classmethod
    def from_result(cls, result: ReceiptResult):
        from dataclasses import asdict
        return cls.model_validate(asdict(result))


class PredictionSnapshot(Contract):
    schema_version: Literal[1] = 1
    receipt_id: NonEmpty
    ocr_snapshot_id: Annotated[StrictStr, Field(pattern=r'^ocr_[0-9a-f]{64}$')]
    ocr_snapshot_sha256: SHA256
    prediction: ReceiptPrediction
    run: RunMetadata
    created_at: datetime

    @model_validator(mode='after')
    def input_identity(self):
        if self.ocr_snapshot_id != 'ocr_' + self.ocr_snapshot_sha256:
            raise ValueError('OCR snapshot ID/hash mismatch')
        return self
