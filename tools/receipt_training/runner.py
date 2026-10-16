"""One explicit frozen OCR → production offline parser. Never reads GOLD."""
from dataclasses import replace
from datetime import datetime, timezone
from decimal import getcontext
import platform
import unicodedata
from uuid import uuid4

import pydantic
from receipt_context import detect_receipt_context
from receipt_models import ReceiptContext
from receipt_parser import parse_receipt

from .contracts import (ContextSnapshot, ParserInputs, PredictionSnapshot,
                        ReceiptPrediction, RunMetadata, RuntimeIdentity)
from .source_identity import collect_source_identity, collect_preprocessing_identity
from .store import load_ocr_snapshot, store_prediction_snapshot, validate_run_id


def merge_context(requested: ReceiptContext | None, detected: ReceiptContext) -> ReceiptContext:
    """Same null-fill policy as production service; no service imports."""
    return detected if requested is None else replace(
        requested,
        language=requested.language if requested.language is not None else detected.language,
        country=requested.country if requested.country is not None else detected.country)


def collect_runtime_identity():
    context = getcontext()
    return RuntimeIdentity(python_version=platform.python_version(),
        pydantic_version=pydantic.__version__, unicode_version=unicodedata.unidata_version,
        decimal_precision=context.prec, decimal_rounding=context.rounding,
        decimal_traps={signal.__name__: enabled for signal, enabled in context.traps.items()})


def validate_requested_context(requested_context):
    requested = None
    if requested_context is not None:
        if not isinstance(requested_context, ReceiptContext):
            raise ValueError('requested_context must be ReceiptContext or None')
        requested = ContextSnapshot.from_context(requested_context)
        if requested.language not in (None, 'es', 'en', 'ru'):
            raise ValueError('Unsupported context language')
        if requested.country is not None and (len(requested.country) != 2 or
                not requested.country.isascii() or not requested.country.isupper() or
                not requested.country.isalpha()):
            raise ValueError('Expected uppercase ISO country code')
    return requested


def run_receipt_parser(dataset_root, receipt_id, *, engine, snapshot_id,
                       requested_context=None, fallback_date=None, run_id=None):
    run_id = validate_run_id(run_id if run_id is not None else 'run_' + uuid4().hex)
    requested = validate_requested_context(requested_context)
    snapshot = load_ocr_snapshot(dataset_root, receipt_id, engine, snapshot_id)
    source = collect_source_identity()
    preprocessing = collect_preprocessing_identity()
    runtime = collect_runtime_identity()
    lines = snapshot.ocr.receipt_lines()
    detected = detect_receipt_context(lines)
    effective = merge_context(requested_context, detected)
    inputs = ParserInputs(requested_context=requested,
        detected_context=ContextSnapshot.from_context(detected),
        effective_context=ContextSnapshot.from_context(effective),
        fallback_date=fallback_date, resolver_mode='disabled')
    result = parse_receipt(lines, fallback_date=inputs.fallback_date,
                           merchant_lookup=None, context=effective)
    # Detect source edits during execution; source modules must not be edited in-process.
    if collect_source_identity().bundle_sha256 != source.bundle_sha256:
        raise ValueError('Parser source changed during run')
    now = datetime.now(timezone.utc)
    artifact = PredictionSnapshot(receipt_id=receipt_id, ocr_snapshot_id=snapshot.snapshot_id,
        ocr_snapshot_sha256=snapshot.snapshot_sha256, prediction=ReceiptPrediction.from_result(result),
        run=RunMetadata(run_id=run_id, created_at=now, source=source, runtime=runtime,
                        inputs=inputs, preprocessing=preprocessing), created_at=now)
    return store_prediction_snapshot(dataset_root, artifact)
