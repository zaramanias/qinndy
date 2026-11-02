"""Single-instance beta admission; fixed scopes, SQLite counters, no provider IO."""
from contextlib import contextmanager
from pathlib import Path
import hashlib
import os
from shutil import disk_usage
import threading

from fastapi import HTTPException
import db


def _setting(name, default, minimum=1, maximum=1_000_000):
    try:
        value = int(os.environ.get('QINNDY_' + name, default))
    except ValueError:
        raise ValueError('Invalid admission setting: QINNDY_' + name) from None
    if not minimum <= value <= maximum:
        raise ValueError('Invalid admission setting: QINNDY_' + name)
    return value


ASSISTANT_WINDOW_SECONDS = _setting('ASSISTANT_WINDOW_SECONDS', 3600, maximum=86400)
ASSISTANT_USER_LIMIT = _setting('ASSISTANT_USER_LIMIT', 10)
ASSISTANT_GLOBAL_LIMIT = _setting('ASSISTANT_GLOBAL_LIMIT', 100)
ASSISTANT_USER_DAILY_LIMIT = _setting('ASSISTANT_USER_DAILY_LIMIT', 30)
ASSISTANT_GLOBAL_DAILY_LIMIT = _setting('ASSISTANT_GLOBAL_DAILY_LIMIT', 300)
ASSISTANT_MAX_CONCURRENT = _setting('ASSISTANT_MAX_CONCURRENT', 2, maximum=8)
PREPARE_WINDOW_SECONDS = _setting('PREPARE_WINDOW_SECONDS', 3600, maximum=86400)
PREPARE_USER_LIMIT = _setting('PREPARE_USER_LIMIT', 30)
PREPARE_GLOBAL_LIMIT = _setting('PREPARE_GLOBAL_LIMIT', 100)
PREPARE_USER_DAILY_LIMIT = _setting('PREPARE_USER_DAILY_LIMIT', 100)
PREPARE_GLOBAL_DAILY_LIMIT = _setting('PREPARE_GLOBAL_DAILY_LIMIT', 300)
MAX_ACTIVE_PENDING = _setting('MAX_ACTIVE_PENDING', 5, maximum=50)
MIN_FREE_DISK_BYTES = _setting('MIN_FREE_DISK_BYTES', 1024**3, minimum=64*1024**2, maximum=1024**4)
MIN_FREE_DISK_PERCENT = _setting('MIN_FREE_DISK_PERCENT', 10, maximum=50)
# One receipt admission/preparation at a time: no check/write race on pending/disk.
_RECEIPT_SLOT = threading.BoundedSemaphore(1)
_ASSISTANT_SLOTS = threading.BoundedSemaphore(ASSISTANT_MAX_CONCURRENT)


def _reject(status, detail, retry):
    raise HTTPException(status, detail, headers={'Retry-After': str(retry)})


def _quota(kind, user_id, user_limit, global_limit, window, daily_user, daily_global):
    try:
        for scope, identity, limit, seconds in (
            (kind+'_user', str(user_id), user_limit, window),
            (kind+'_global', 'all', global_limit, window),
            (kind+'_user_daily', str(user_id), daily_user, 86400),
            (kind+'_global_daily', 'all', daily_global, 86400),
        ):
            if not db.allow_auth_attempt(scope, identity, limit, seconds):
                _reject(429, 'Request quota exceeded', seconds)
    except HTTPException:
        raise
    except Exception:
        _reject(503, 'Admission temporarily unavailable', 5)


class AssistantLease:
    """Worker owns a slot until it actually exits, including abandoned calls.

    A request cancelled before its worker starts cancels the reservation safely;
    a late worker then does no provider work. No unbounded admission queue.
    """
    def __init__(self):
        self._slots = _ASSISTANT_SLOTS
        self._lock = threading.Lock()
        self._state = 'reserved'

    def cancel_pending(self):
        with self._lock:
            if self._state == 'reserved':
                self._state = 'cancelled'
                self._slots.release()

    def run(self, operation):
        with self._lock:
            if self._state != 'reserved':
                raise RuntimeError('Cancelled admission')
            self._state = 'running'
        try:
            return operation()
        finally:
            with self._lock:
                self._state = 'finished'
                self._slots.release()


def admit_assistant(user_id):
    if not _ASSISTANT_SLOTS.acquire(blocking=False):
        _reject(429, 'Assistant busy; try again shortly', 5)
    lease = AssistantLease()
    try:
        _quota('assistant', user_id, ASSISTANT_USER_LIMIT, ASSISTANT_GLOBAL_LIMIT,
               ASSISTANT_WINDOW_SECONDS, ASSISTANT_USER_DAILY_LIMIT, ASSISTANT_GLOBAL_DAILY_LIMIT)
        return lease
    except BaseException:
        lease.cancel_pending()
        raise


def _disk_check(path, incoming_bytes):
    path = Path(path).resolve()
    while not path.exists():
        path = path.parent
    usage = disk_usage(path)
    reserve = max(MIN_FREE_DISK_BYTES, (usage.total * MIN_FREE_DISK_PERCENT + 99) // 100)
    # Reserve for bounded OCR/DB/WAL writes too, beyond original image bytes.
    if usage.free - incoming_bytes - 32*1024**2 < reserve:
        _reject(503, 'Receipt storage temporarily unavailable', 60)


def charge_receipt(user_id):
    _quota('receipt_prepare', user_id, PREPARE_USER_LIMIT, PREPARE_GLOBAL_LIMIT,
           PREPARE_WINDOW_SECONDS, PREPARE_USER_DAILY_LIMIT, PREPARE_GLOBAL_DAILY_LIMIT)


@contextmanager
def admit_receipt(user_id, storage_root, content, *, quota_charged=False):
    if not _RECEIPT_SLOT.acquire(blocking=False):
        _reject(429, 'Receipt preparation busy; try again shortly', 5)
    try:
        if not quota_charged:
            charge_receipt(user_id)
        try:
            pending_hashes = db.get_user_api_pending_hashes(user_id)
            file_hash = hashlib.sha256(content).hexdigest()
            if file_hash in pending_hashes or db.has_receipt_hash(user_id, file_hash):
                from receipt_service import DuplicateReceiptFileError
                raise DuplicateReceiptFileError()
            if len(pending_hashes) >= MAX_ACTIVE_PENDING:
                _reject(429, 'Too many active pending receipts; confirm or cancel first', 60)
            _disk_check(storage_root, len(content))
            _disk_check(Path(db.DB_PATH).parent, len(content))
        except HTTPException:
            raise
        except Exception as exc:
            from receipt_service import DuplicateReceiptFileError
            if isinstance(exc, DuplicateReceiptFileError):
                raise
            _reject(503, 'Admission temporarily unavailable', 5)
        yield
    finally:
        _RECEIPT_SLOT.release()
