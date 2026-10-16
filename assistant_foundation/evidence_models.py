"""Immutable backend evidence DTOs, not a public LLM/tool wire contract.

IDs retain DB linkage for trusted backend consumers. A future tool adapter must
replace them with scoped revision-bound handles; never serialize whole OCR/DB rows.
"""
from dataclasses import asdict, dataclass
from typing import Generic, Literal, TypeVar

EvidenceStatus = Literal['RAW_OCR', 'PARSED', 'VERIFIED', 'APPLICATION_RECORD', 'UNKNOWN']


@dataclass(frozen=True)
class FieldEvidence:
    value: str | None = None
    status: EvidenceStatus = 'UNKNOWN'
    stored_status: str | None = None
    reason: str = 'not_available'
    unit: str | None = None


@dataclass(frozen=True)
class Provenance:
    source_kind: str
    integrity: Literal['BOUND', 'MISSING', 'UNBOUND']
    parser_version: str | None = None
    verification_version: str | None = None
    parse_run_id: int | None = None
    source_line_indexes: tuple[int, ...] = ()
    reason: str = 'not_available'


@dataclass(frozen=True)
class OCRObservation:
    source_index: int
    text: str
    x: float
    y: float
    width: float
    height: float
    confidence: float | None
    coordinates: Literal['normalized-bottom-left'] = 'normalized-bottom-left'


@dataclass(frozen=True)
class OCRLine:
    index: int
    text: str
    observations: tuple[OCRObservation, ...] = ()
    status: Literal['RAW_OCR'] = 'RAW_OCR'


@dataclass(frozen=True)
class MonetaryEvidence:
    line_total: FieldEvidence
    currency: FieldEvidence
    unit_price: FieldEvidence
    spend_eligible: bool
    reason: str
    parsed_gross_amount: FieldEvidence = FieldEvidence()
    parsed_discount_amount: FieldEvidence = FieldEvidence()
    parsed_net_amount: FieldEvidence = FieldEvidence()


@dataclass(frozen=True)
class ExpenseEvidence:
    expense_id: int
    date: FieldEvidence
    merchant: FieldEvidence
    category: FieldEvidence
    amount: FieldEvidence
    currency: FieldEvidence
    receipt_reference: bool
    provenance: Provenance


@dataclass(frozen=True)
class ReceiptEvidence:
    expense: ExpenseEvidence
    # Today a receipt is keyed by expense, not a separate receipts table.
    receipt_id: int
    image_status: Literal['AVAILABLE', 'MISSING', 'NOT_CHECKED', 'NO_REFERENCE']
    raw_ocr_available: bool
    ordered_lines_available: bool
    geometry_available: bool
    item_count: int | None
    extraction_coverage: Literal['partial', 'complete', 'unreliable', 'unknown']
    parsed_receipt_total: FieldEvidence
    current_total_matches_parse: bool | None
    provenance: Provenance


@dataclass(frozen=True)
class ReceiptItemEvidence:
    expense_id: int
    receipt_id: int
    item_id: int
    ordinal: int
    raw_text: FieldEvidence
    literal_name: FieldEvidence
    monetary: MonetaryEvidence
    purchase_quantity: FieldEvidence
    quantity_semantics: FieldEvidence
    physical_items: FieldEvidence
    concept: FieldEvidence
    source_lines: tuple[OCRLine, ...]
    provenance: Provenance
    normalized_product: FieldEvidence = FieldEvidence()


T = TypeVar('T')


@dataclass(frozen=True)
class EvidencePage(Generic[T]):
    rows: tuple[T, ...]
    limit: int
    offset: int
    has_more: bool
    next_offset: int | None
    persistence: Literal['AVAILABLE', 'MISSING']
    extraction_coverage: Literal['partial', 'complete', 'unreliable', 'unknown'] = 'unknown'
    complete_history: Literal[False] = False
    schema_version: str = 'evidence-read-v1'
    consistency: str = 'snapshot within call; pages may shift after writes'

    def to_dict(self):
        return asdict(self)
