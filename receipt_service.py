"""Receipt analysis and upload lifecycle, independent of the UI."""
from dataclasses import dataclass, replace
import hashlib
from pathlib import Path

import db
import merchant_memory
import receipt_storage

from merchant_search import lookup_merchant
from ocr import recognize_receipt
from receipt_parser import parse_receipt
from receipt_context import detect_receipt_context
from receipt_models import ReceiptContext, ReceiptResult


@dataclass
class ReceiptAnalysis:
    receipt: ReceiptResult
    merchant_lookup_status: str | None
    merchant_sources: tuple[str, ...]
    context: ReceiptContext
    raw_ocr: str = ""
    item_source: dict | None = None
    receipt_identity: dict | None = None


class NoReceiptTextError(Exception):
    """The image contains no recognized receipt text."""


class ReceiptParseError(Exception):
    """Parsing failed after OCR completed; the original error is the cause."""


def analyze_receipt(image_path, context: ReceiptContext | None = None) -> ReceiptAnalysis:
    return analyze_ocr_lines(recognize_receipt(image_path), context)


def analyze_ocr_lines(lines, context: ReceiptContext | None = None) -> ReceiptAnalysis:
    if not lines:
        raise NoReceiptTextError()

    raw_ocr = getattr(lines, "raw_ocr", "")
    detected_context = detect_receipt_context(lines)
    effective_context = detected_context if context is None else replace(
        context,
        language=context.language if context.language is not None else detected_context.language,
        country=context.country if context.country is not None else detected_context.country,
    )

    status = None
    sources = ()

    def resolve_online(merchant):
        nonlocal status, sources
        rule = merchant_memory.lookup_rule(None, merchant, path=Path(db.DB_PATH).parent / "merchant_memory.db")
        if rule is not None:
            return rule["category"]
        result = lookup_merchant(merchant, country=effective_context.country,
                                 language=effective_context.language)
        status = result['status']
        sources = tuple(result['sources'])
        return result['category']

    try:
        receipt = parse_receipt(lines, merchant_lookup=resolve_online, context=effective_context)
    except Exception as exc:
        raise ReceiptParseError() from exc
    from receipt_identity import extract, encode
    return ReceiptAnalysis(receipt, status, sources, context=effective_context, raw_ocr=raw_ocr,
                           receipt_identity=encode(extract(lines)),
                           item_source={"lines": list(lines), "raw_ocr": raw_ocr, "source": "receipt-ocr-v1",
                                        "geometry": getattr(lines, "geometry", None)})


@dataclass
class PreparedReceipt:
    path: str
    filename: str
    file_hash: str
    analysis: ReceiptAnalysis
    prediction: ReceiptResult


@dataclass
class ReceiptConfirmation:
    duplicate_purchase: bool


class DuplicateReceiptFileError(Exception):
    pass


class ReceiptFileTooLargeError(Exception):
    pass


class ReceiptPreparationError(Exception):
    def __init__(self, stage):
        self.stage = stage
        super().__init__(stage)


def cancel_receipt(user_id, path, filename):
    if filename not in set(db.get_user_expenses(user_id)["Файл"]):
        Path(path).unlink(missing_ok=True)


def prepare_receipt(user_id, upload_folder, content, extension, pending_hashes=(), *, ocr_lines=None) -> PreparedReceipt:
    if len(content) > 20 * 1024 * 1024:
        raise ReceiptFileTooLargeError()
    file_hash = hashlib.sha256(content).hexdigest()
    if db.has_receipt_hash(user_id, file_hash) or file_hash in pending_hashes:
        raise DuplicateReceiptFileError()
    path = None
    stage = "file"
    prepared = False
    try:
        path = receipt_storage.save_upload(upload_folder, content, extension)
        stage = "ocr"
        analysis = analyze_receipt(str(path)) if ocr_lines is None else analyze_ocr_lines(ocr_lines)
        prediction = replace(analysis.receipt)
        memory_path = Path(db.DB_PATH).parent / "merchant_memory.db"
        merchant_memory.backfill(db.DB_PATH, path=memory_path)
        correction = merchant_memory.lookup_rule(user_id, prediction.merchant, path=memory_path)
        if correction is not None:
            analysis = replace(analysis, receipt=replace(
                analysis.receipt, merchant=correction["merchant"], category=correction["category"]))
        result = PreparedReceipt(str(path), path.name, file_hash, analysis, prediction)
        prepared = True
        return result
    except NoReceiptTextError:
        raise
    except ReceiptParseError as exc:
        raise ReceiptPreparationError("parse") from exc.__cause__
    except Exception as exc:
        raise ReceiptPreparationError(stage) from exc
    finally:
        # Successful preparations retain their image for confirmation.
        if path is not None and not prepared:
            cancel_receipt(user_id, str(path), path.name)


def confirm_receipt(user_id, filename, file_hash, receipt: ReceiptResult, prediction: ReceiptResult, *, item_source=None, confirm_duplicate=False, receipt_identity=None) -> ReceiptConfirmation:
    duplicate = db.receipt_duplicate_policy(user_id, receipt.date, receipt.merchant, receipt.total, receipt_identity)[0] != "distinct"
    db.add_expense(user_id, receipt.date, receipt.merchant, receipt.category,
                   receipt.total, filename, file_hash=file_hash, item_source=item_source, confirm_duplicate=confirm_duplicate,
                   receipt_identity=receipt_identity,
                   feedback=(prediction.merchant, receipt.merchant,
                             prediction.category, receipt.category,
                             prediction.total, receipt.total,
                             prediction.date, receipt.date))
    update_receipt_merchant_memory(user_id, prediction, receipt)
    return ReceiptConfirmation(duplicate_purchase=duplicate)


def update_receipt_merchant_memory(user_id, prediction: ReceiptResult, receipt: ReceiptResult):
    """Replayable memory update shared by confirmation and partial-save recovery."""
    memory_path = Path(db.DB_PATH).parent / "merchant_memory.db"
    merchant_memory.backfill(db.DB_PATH, path=memory_path)
    merchant_memory.save_correction(user_id, prediction, receipt, path=memory_path)
