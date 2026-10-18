"""Persistent API preparation snapshots, independent of HTTP and Streamlit."""
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import secrets

import db
import receipt_service
from receipt_models import ReceiptContext, ReceiptResult
from receipt_service import ReceiptAnalysis

CONFIRMING_STALE_SECONDS = 120

PENDING_RECEIPT_TTL_SECONDS = 24 * 60 * 60


@dataclass
class ApiPendingReceipt:
    """Internal snapshot; storage metadata must not be exposed as an API response."""
    pending_receipt_id: str
    analysis: ReceiptAnalysis
    prediction: ReceiptResult
    filename: str
    relative_path: str
    file_hash: str
    duplicate_status: str | None = None
    duplicate_reason: str | None = None


def _exact_precheck(user_id, snapshot):
    """Read-only UX hint; confirm always rechecks under its write lock."""
    receipt = snapshot.analysis.receipt
    kind, reason = db.receipt_duplicate_policy(user_id, receipt.date, receipt.merchant,
                                               receipt.total, snapshot.analysis.receipt_identity)
    if kind == 'exact':
        snapshot.duplicate_status = 'exact_duplicate'
        snapshot.duplicate_reason = reason
    return snapshot


def prepare_api_receipt(user_id, storage_root, content, extension, *, ocr_lines=None) -> ApiPendingReceipt:
    root = Path(storage_root).resolve()
    prepared = receipt_service.prepare_receipt(
        user_id, root, content, extension,
        pending_hashes=db.get_user_api_pending_hashes(user_id),
        **({"ocr_lines": ocr_lines} if ocr_lines is not None else {}),
    )
    try:
        file_path = Path(prepared.path).resolve(strict=True)
        relative_path = file_path.relative_to(root)
        if not file_path.is_file():
            raise ValueError("Prepared receipt must be a file inside storage root")
        pending_id = secrets.token_urlsafe(32)
        analysis = prepared.analysis
        prediction_json = json.dumps(asdict(prepared.prediction), ensure_ascii=False, allow_nan=False)
        analysis_json = json.dumps({
            "receipt": asdict(analysis.receipt),
            "context": asdict(analysis.context),
            "merchant_lookup_status": analysis.merchant_lookup_status,
            "merchant_sources": list(analysis.merchant_sources),
            **({"receipt_identity": analysis.receipt_identity} if analysis.receipt_identity is not None else {}),
            **({"item_source": analysis.item_source} if analysis.item_source is not None else {}),
        }, ensure_ascii=False, allow_nan=False)
        snapshot = ApiPendingReceipt(pending_id, analysis, prepared.prediction,
                                     prepared.filename, relative_path.as_posix(), prepared.file_hash)
        _exact_precheck(user_id, snapshot)
        expires_at = datetime.now(timezone.utc) + timedelta(seconds=PENDING_RECEIPT_TTL_SECONDS)
        db.create_api_pending_receipt(
            user_id, pending_id, prepared.filename, snapshot.relative_path, prepared.file_hash,
            prediction_json, analysis_json, expires_at.isoformat(),
        )
        return snapshot
    except db.PendingReceiptDuplicateError as exc:
        receipt_service.cancel_receipt(user_id, prepared.path, prepared.filename)
        raise receipt_service.DuplicateReceiptFileError() from exc
    except Exception:
        receipt_service.cancel_receipt(user_id, prepared.path, prepared.filename)
        raise


def get_api_pending_receipt(user_id, pending_id) -> ApiPendingReceipt | None:
    row = db.get_api_pending_receipt(user_id, pending_id)
    return _active_pending_snapshot(row)


def _active_pending_snapshot(row) -> ApiPendingReceipt | None:
    if row is None or row["state"] != "pending":
        return None
    try:
        expires_at = datetime.fromisoformat(row["expires_at"])
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None
    if expires_at <= datetime.now(timezone.utc):
        return None
    analysis = json.loads(row["analysis_json"])
    return _exact_precheck(row["user_id"], ApiPendingReceipt(
        pending_receipt_id=row["id"],
        analysis=ReceiptAnalysis(
            receipt=ReceiptResult(**analysis["receipt"]),
            context=ReceiptContext(**analysis["context"]),
            merchant_lookup_status=analysis["merchant_lookup_status"],
            merchant_sources=tuple(analysis["merchant_sources"]),
            item_source=analysis.get("item_source"),
            receipt_identity=analysis.get("receipt_identity"),
        ),
        prediction=ReceiptResult(**json.loads(row["prediction_json"])),
        filename=row["filename"], relative_path=row["relative_path"], file_hash=row["file_hash"],
    ))


def cancel_api_pending_receipt(user_id, pending_id, storage_root) -> bool:
    # Use the DB lookup directly: owners may cancel expired snapshots too.
    row = db.get_api_pending_receipt(user_id, pending_id)
    if row is None or row['state'] != 'pending':
        return False
    root = Path(storage_root).resolve()
    relative_path = Path(row['relative_path'])
    path = (root / relative_path).resolve()
    try:
        path.relative_to(root)
    except ValueError:
        return False
    if relative_path.is_absolute() or path == root:
        return False
    if not db.transition_api_pending_receipt(user_id, pending_id, 'pending', 'cancelling'):
        return False
    # Keep the cancelling row if cleanup fails, for future recovery.
    receipt_service.cancel_receipt(user_id, path, row['filename'])
    db.delete_api_pending_receipt(user_id, pending_id)
    return True


class PendingReceiptUnavailableError(Exception):
    pass


class PendingReceiptBusyError(Exception):
    pass


class PendingReceiptConflictError(Exception):
    pass


class ReceiptConfirmationJournalError(Exception):
    pass


class InvalidReceiptConfirmationError(ValueError):
    pass


def _confirmation_receipt(receipt):
    from categories import CANONICAL_CATEGORIES

    try:
        date, merchant, category, total, _ = db.expense_values({
            "Дата": receipt.date, "Организация": receipt.merchant,
            "Категория": receipt.category, "Сумма (€)": receipt.total,
        })
    except ValueError:
        raise InvalidReceiptConfirmationError("Invalid receipt fields") from None
    if total <= 0 or category not in CANONICAL_CATEGORIES:
        raise InvalidReceiptConfirmationError("Invalid receipt category or total")
    return ReceiptResult(merchant, category, total, date)


def _confirmation_json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"))


def _saved_confirmation_matches(expense, row, receipt, prediction):
    if expense is None:
        return False
    if (expense["filename"], expense["file_hash"], expense["company"], expense["category"],
        expense["amount"], expense["date"]) != (
        row["filename"], row["file_hash"], receipt.merchant, receipt.category, receipt.total, receipt.date):
        return False
    feedback = expense["feedback"]
    if feedback is None:
        return False
    from categories import normalize_category
    for prefix, value in (("predicted", prediction), ("final", receipt)):
        for field in ("merchant", "category", "total", "date"):
            expected = getattr(value, field)
            if field == "category" and expected is not None:
                expected = normalize_category(expected)
            if feedback[prefix + "_" + field] != expected:
                return False
    return True


def confirm_api_pending_receipt(user_id, pending_id, storage_root, final_receipt, *, confirm_duplicate=False, enforce_account_currency=False):
    row = db.get_api_pending_receipt(user_id, pending_id)
    if row is None or row["state"] == "cancelling":
        raise PendingReceiptUnavailableError()
    receipt = _confirmation_receipt(final_receipt)
    if row["state"] == "confirmed":
        result = json.loads(row["result_json"])
        if result["receipt"] != asdict(receipt):
            raise PendingReceiptConflictError()
        return result
    if row["state"] not in ("pending", "confirming"):
        raise PendingReceiptUnavailableError()
    prediction = ReceiptResult(**json.loads(row["prediction_json"]))
    previous_claim = row["result_json"]
    recovering = row["state"] == "confirming"
    if recovering:
        journal = json.loads(previous_claim)
        if journal.get("receipt") != asdict(receipt):
            raise PendingReceiptConflictError()
        duplicate = journal.get("duplicate_purchase", False)
        expense = db.get_expense_by_file_hash(user_id, row["file_hash"])
        if _saved_confirmation_matches(expense, row, receipt, prediction):
            return _finish_confirmation(user_id, pending_id, previous_claim, receipt, prediction, duplicate)
        if journal.get("claim_id") and journal.get("claimed_at"):
            claimed_at = datetime.fromisoformat(journal["claimed_at"])
            if claimed_at.tzinfo is None:
                claimed_at = claimed_at.replace(tzinfo=timezone.utc)
            if (datetime.now(timezone.utc) - claimed_at).total_seconds() < CONFIRMING_STALE_SECONDS:
                raise PendingReceiptBusyError()
    expires_at = datetime.fromisoformat(row["expires_at"])
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if not recovering and expires_at <= datetime.now(timezone.utc):
        raise PendingReceiptUnavailableError()
    root = Path(storage_root).resolve()
    relative = Path(row["relative_path"])
    path = (root / relative).resolve()
    try:
        path.relative_to(root)
    except ValueError:
        raise PendingReceiptUnavailableError() from None
    if relative.is_absolute() or not path.is_file():
        raise PendingReceiptUnavailableError()
    # Decode server snapshots before claiming so malformed data cannot strand a claim.
    prediction = ReceiptResult(**json.loads(row["prediction_json"]))
    analysis_data = json.loads(row["analysis_json"])
    analysis = ReceiptAnalysis(
        ReceiptResult(**analysis_data["receipt"]), analysis_data["merchant_lookup_status"],
        tuple(analysis_data["merchant_sources"]), ReceiptContext(**analysis_data["context"]))
    if not recovering:
        duplicate = db.receipt_duplicate_policy(user_id, receipt.date, receipt.merchant, receipt.total,
                                                analysis_data.get("receipt_identity"))[0] != "distinct"
    # HTTP-only enforcement: completed replays and saved recovery above remain
    # available; a rejected new attempt must not acquire a confirmation claim.
    if enforce_account_currency:
        from api_auth import require_account_currency
        require_account_currency(user_id)
    claim_json = _confirmation_json({
        "version": 1, "claim_id": secrets.token_urlsafe(32),
        "claimed_at": datetime.now(timezone.utc).isoformat(),
        "receipt": asdict(receipt), "duplicate_purchase": duplicate,
    })
    claimed = (db.replace_api_pending_confirmation_claim(user_id, pending_id, previous_claim, claim_json)
               if recovering else db.claim_api_pending_confirmation(user_id, pending_id, claim_json))
    if not claimed:
        raise PendingReceiptBusyError()
    # Recheck after winning CAS: the previous worker may have committed meanwhile.
    expense = db.get_expense_by_file_hash(user_id, row["file_hash"])
    if _saved_confirmation_matches(expense, row, receipt, prediction):
        return _finish_confirmation(user_id, pending_id, claim_json, receipt, prediction, duplicate)
    try:
        confirmation = receipt_service.confirm_receipt(
            user_id, row["filename"], row["file_hash"], receipt, prediction,
            **({"receipt_identity": analysis_data["receipt_identity"]} if analysis_data.get("receipt_identity") else {}),
            **({"confirm_duplicate": True} if confirm_duplicate else {}),
            **({"item_source": analysis_data["item_source"]} if analysis_data.get("item_source") else {}))
        duplicate = confirmation.duplicate_purchase
    except db.ExactReceiptDuplicateError as exc:
        if not db.reset_api_pending_confirmation(user_id, pending_id, claim_json):
            raise ReceiptConfirmationJournalError()
        return {"status": "exact_duplicate", "duplicate_purchase": True,
                "receipt": asdict(receipt), "duplicate_reason": exc.reason}
    except db.DuplicatePurchaseCandidateError as exc:
        if not db.reset_api_pending_confirmation(user_id, pending_id, claim_json):
            raise ReceiptConfirmationJournalError()
        return {"status": "duplicate_candidate", "duplicate_purchase": True,
                "receipt": asdict(receipt), "duplicate_reason": exc.reason}
    except Exception:
        expense = db.get_expense_by_file_hash(user_id, row["file_hash"])
        if not _saved_confirmation_matches(expense, row, receipt, prediction):
            db.reset_api_pending_confirmation(user_id, pending_id, claim_json)
            raise
        return _finish_confirmation(user_id, pending_id, claim_json, receipt, prediction, duplicate)
    return _complete_confirmation(user_id, pending_id, claim_json, receipt, duplicate)


def _finish_confirmation(user_id, pending_id, claim_json, receipt, prediction, duplicate):
    receipt_service.update_receipt_merchant_memory(user_id, prediction, receipt)
    return _complete_confirmation(user_id, pending_id, claim_json, receipt, duplicate)


def _complete_confirmation(user_id, pending_id, claim_json, receipt, duplicate):
    result = {"status": "ok", "duplicate_purchase": duplicate, "receipt": asdict(receipt)}
    if not db.complete_api_pending_confirmation(user_id, pending_id, claim_json, _confirmation_json(result)):
        raise ReceiptConfirmationJournalError()
    return result


def list_api_pending_receipts(user_id) -> list[ApiPendingReceipt]:
    snapshots = (_active_pending_snapshot(row)
                 for row in db.list_user_api_pending_receipts(user_id))
    return [snapshot for snapshot in snapshots if snapshot is not None]


@dataclass(frozen=True)
class PendingCleanupResult:
    cleaned: int
    failed: int


def cleanup_expired_api_pending_receipts(user_id, storage_root) -> PendingCleanupResult:
    rows = db.list_expired_api_pending_receipts(user_id, datetime.now(timezone.utc).isoformat())
    cleaned = failed = 0
    for row in rows:
        try:
            root = Path(storage_root).resolve()
            relative = Path(row['relative_path'])
            path = (root / relative).resolve()
            path.relative_to(root)
            if relative.is_absolute() or path == root:
                raise ValueError('Invalid pending receipt path')
            # CAS prevents cleaning a pending concurrently claimed for confirmation.
            # A cancelling row can be retried; unlink(missing_ok=True) tolerates retries.
            if not db.transition_api_pending_receipt(user_id, row['id'], row['state'], 'cancelling'):
                failed += 1
                continue
            receipt_service.cancel_receipt(user_id, path, row['filename'])
            db.delete_api_pending_receipt(user_id, row['id'])
            cleaned += 1
        except Exception:
            # Keep failed rows for diagnostics/retry and continue the batch.
            failed += 1
    return PendingCleanupResult(cleaned, failed)
