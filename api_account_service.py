"""Current-account erasure: primary transaction + private durable cleanup intents."""
from contextlib import closing
from pathlib import Path
import logging
import os
import re
import shutil
import sqlite3
import threading

from fastapi import HTTPException
import db

_LOCK = threading.Lock()
log = logging.getLogger(__name__)


def _queue_root():
    root = Path(db.DB_PATH).parent / '.account-deletions'
    if root.is_symlink(): raise ValueError('Unsafe cleanup directory')
    root.mkdir(mode=0o700, exist_ok=True)
    if not root.is_dir() or root.stat().st_mode & 0o077:
        raise ValueError('Unsafe cleanup directory')
    return root


def _erase_files(user_id, storage_root):
    # Stored filenames/relative paths never participate in deletion.
    root = Path(storage_root)
    if root.is_symlink() or any(p.is_symlink() for p in root.parents):
        raise ValueError('Unsafe storage root')
    path = root / str(user_id)
    if path.is_symlink():
        path.unlink()  # Remove user's link, never its target.
    elif path.exists():
        if not shutil.rmtree.avoids_symlink_attacks:
            raise ValueError('Safe filesystem deletion unavailable')
        shutil.rmtree(path)


def _erase_personal_memory(user_id):
    path = Path(db.DB_PATH).parent / 'merchant_memory.db'
    if path.is_symlink(): raise ValueError('Unsafe memory path')
    if not path.exists(): return
    with closing(sqlite3.connect(f'{path.resolve().as_uri()}?mode=rw', uri=True)) as conn, conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if 'merchant_rules' in tables:
            conn.execute("DELETE FROM merchant_rules WHERE scope='personal' AND user_id=?", (user_id,))


def _cleanup(marker, storage_root):
    user_id = int(marker.stem)
    if marker.is_symlink(): raise ValueError('Unsafe cleanup marker')
    with closing(db.get_connection()) as conn:
        exists = conn.execute('SELECT 1 FROM users WHERE id=?', (user_id,)).fetchone()
    if not exists:
        _erase_personal_memory(user_id)
        _erase_files(user_id, storage_root)
    # Existing user means failed/rolled-back DB deletion; do not erase their data.
    marker.unlink(missing_ok=True)


def cleanup_deletions(storage_root):
    """At most ten durable intents/tick; no provider IO or arbitrary paths."""
    if not _LOCK.acquire(blocking=False): return
    try:
        root = _queue_root()
        with os.scandir(root) as entries:
            count = 0
            for entry in entries:
                if not re.fullmatch(r'[1-9][0-9]*\.json', entry.name): continue
                try: _cleanup(Path(entry.path), storage_root)
                except Exception: log.warning('Account data cleanup deferred')
                count += 1
                if count >= 10: break
    finally:
        _LOCK.release()


def delete_current_account(user_id, storage_root):
    from api_admission import _RECEIPT_SLOT
    if not _LOCK.acquire(blocking=False):
        raise HTTPException(409, 'Account deletion busy; try again', headers={'Retry-After': '5'})
    if not _RECEIPT_SLOT.acquire(blocking=False):
        _LOCK.release()
        raise HTTPException(409, 'Receipt preparation in progress; try again', headers={'Retry-After': '5'})
    marker = None
    try:
        if not isinstance(user_id, int) or user_id <= 0: raise ValueError()
        marker = _queue_root() / f'{user_id}.json'
        try:
            fd = os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, 'wb') as stream:
                stream.write(b'{}'); stream.flush(); os.fsync(stream.fileno())
            directory = os.open(marker.parent, os.O_RDONLY)
            try: os.fsync(directory)
            finally: os.close(directory)
        except FileExistsError:
            if marker.is_symlink(): raise ValueError()
        with closing(db.get_connection()) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            user = conn.execute('SELECT email,username FROM users WHERE id=?', (user_id,)).fetchone()
            if user is None: raise HTTPException(401, 'Invalid or expired authentication')
            # Confirm's CAS spans primary writes and secondary memory update.
            if conn.execute("SELECT 1 FROM api_pending_receipts WHERE user_id=? AND state IN ('confirming','cancelling') LIMIT 1", (user_id,)).fetchone():
                raise HTTPException(409, 'Receipt operation in progress; try again', headers={'Retry-After': '5'})
            email = (user['email'] or user['username'] or '').strip().lower()
            # Legacy duplicate emails are not ownership proof for NULL-owner challenges.
            if conn.execute('SELECT 1 FROM users WHERE id<>? AND lower(trim(email))=? LIMIT 1', (user_id, email)).fetchone():
                email = ''
            registrations = [r[0] for r in conn.execute('SELECT id FROM registration_challenges WHERE completed_user_id=? OR (completed_user_id IS NULL AND lower(trim(email))=?)', (user_id, email))]
            resets = [r[0] for r in conn.execute('SELECT id FROM password_reset_challenges WHERE user_id=? OR (user_id IS NULL AND lower(trim(email))=?)', (user_id, email))]
            # Never erase an in-flight delivery while it holds plaintext in memory.
            jobs = [r['id'] for r in conn.execute('SELECT id FROM email_outbox WHERE user_id=?', (user_id,))]
            for kind, ids in (('registration', registrations), ('reset', resets)):
                for identity in ids:
                    jobs.extend(r[0] for r in conn.execute('SELECT id FROM email_outbox WHERE kind=? AND challenge_id=?', (kind, identity)))
            for job in jobs:
                if conn.execute("SELECT 1 FROM email_outbox WHERE id=? AND state='sending'", (job,)).fetchone():
                    raise HTTPException(409, 'Email operation in progress; try again', headers={'Retry-After': '5'})
                conn.execute('DELETE FROM email_outbox WHERE id=?', (job,))
            for kind, table, ids in (('registration','registration_challenges',registrations),('reset','password_reset_challenges',resets)):
                for identity in ids:
                    conn.execute('DELETE FROM email_links WHERE kind=? AND challenge_id=?', (kind, identity))
                    conn.execute(f'DELETE FROM {table} WHERE id=?', (identity,))
            conn.execute('DELETE FROM cookie_tickets WHERE session_token IN (SELECT session_token FROM user_sessions WHERE user_id=?)', (user_id,))
            for table in ('password_reset_codes','user_sessions','api_sessions','api_pending_receipts','expense_feedback','expenses','welcome_deliveries'):
                conn.execute(f'DELETE FROM {table} WHERE user_id=?', (user_id,))
            # Receipt source/items/quantities/identity cascade from expenses/items.
            conn.execute('DELETE FROM users WHERE id=?', (user_id,))
        try:
            _cleanup(marker, storage_root)
            pending = False
        except Exception:
            log.warning('Account data cleanup deferred')
            pending = True
        return {'status': 'ok', 'account_deleted': True, 'cleanup_pending': pending}
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(503, 'Account could not be deleted; try again', headers={'Retry-After': '5'}) from None
    finally:
        # Preserve the intent even on uncertain commit/DB failure. Recovery checks
        # live ownership: existing account means rollback, never erase its files.
        _RECEIPT_SLOT.release()
        _LOCK.release()


class AccountCleanupWorker:
    def __init__(self, storage_root):
        self.root = storage_root
        self.event = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True, name='account-cleanup')

    def run(self):
        while not self.event.is_set():
            try: cleanup_deletions(self.root)
            except Exception: log.warning('Account data cleanup deferred')
            self.event.wait(60)

    def start(self): self.thread.start()
    def stop(self): self.event.set(); self.thread.join(timeout=5)
