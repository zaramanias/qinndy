"""Durable encrypted SQLite mail queue. HTTP handlers never call a provider.

Only the worker resolves reset recipients. Retries keep the exact message and
idempotency key; credentials and provider exception text are never logged.
"""
import base64
from contextlib import closing
from datetime import datetime
import json
import logging
import os
import secrets
import threading
import time

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

import db
import email_links
import resend_mailer
from email_templates import render_email

MAX_ATTEMPTS = 8
LEASE_SECONDS = 120
logger = logging.getLogger(__name__)


def cipher():
    explicit = os.getenv('QINNDY_MAIL_QUEUE_KEY')
    if explicit:
        return Fernet(explicit.encode())
    secret = os.getenv('RESEND_API_KEY')
    if not secret:
        raise ValueError('Mail queue encryption is not configured')
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
               info=b'qinndy/email-outbox/v1').derive(secret.encode())
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt(payload):
    return cipher().encrypt(json.dumps(payload, ensure_ascii=False).encode()).decode()


def prepare(kind, email, code, challenge_id):
    token = secrets.token_urlsafe(32)
    via_resend = resend_mailer.is_configured()
    url = (f'{email_links.public_origin()}/auth/email/{kind}#{token}'
           if via_resend else None)
    message = render_email(kind, url=url, code=code)
    payload = {'to': email, 'message': message, 'code': code,
               'transport': 'resend' if via_resend else 'smtp',
               'from': f"qinndy <{os.getenv('RESEND_FROM_EMAIL', 'support@qinndy.com')}>"}
    return {'payload': encrypt(payload), 'token_hash': email_links.digest(token) if url else None}


def insert(conn, kind, challenge_id, code_hash, expires_at, delivery):
    """Called inside the same transaction that writes the challenge."""
    expiry = datetime.fromisoformat(expires_at).timestamp()
    if delivery['token_hash']:
        conn.execute('INSERT INTO email_links VALUES (?,?,?,?,?)',
                     (delivery['token_hash'], kind, challenge_id, code_hash, expiry))
    conn.execute('''INSERT INTO email_outbox
        (id,kind,challenge_id,payload,expires_at,available_at) VALUES (?,?,?,?,?,?)''',
        (f'{kind}/{challenge_id}', kind, challenge_id, delivery['payload'], expiry, time.time()))


def enqueue_welcome(conn, user_id, email):
    """Welcome creation is atomic with user creation, once per verified account."""
    claimed = conn.execute('UPDATE welcome_deliveries SET claimed=1 WHERE user_id=? AND claimed=0',
                           (user_id,)).rowcount
    if not claimed:
        return
    payload = encrypt({'to': email, 'message': render_email('welcome'), 'transport': 'resend',
                       'from': f"qinndy <{os.getenv('RESEND_FROM_EMAIL', 'support@qinndy.com')}>"})
    now = time.time()
    # Resend retains idempotency keys for 24 hours. Never retry beyond that window.
    conn.execute('''INSERT OR IGNORE INTO email_outbox
        (id,kind,user_id,payload,expires_at,available_at) VALUES (?,?,?,?,?,?)''',
        (f'welcome/{user_id}', 'welcome', user_id, payload, now + 23*3600, now))


def _claim():
    now = time.time()
    with closing(db.get_connection()) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        conn.execute("""UPDATE email_outbox SET state='expired',payload=NULL,lease=NULL
            WHERE state IN ('pending','sending') AND expires_at<=?""", (now,))
        conn.execute("DELETE FROM email_outbox WHERE expires_at<?", (now - 86400,))
        conn.execute('DELETE FROM email_links WHERE expires_at<=?', (now,))
        # A worker killed during its last attempt must not leave an eternal lease.
        conn.execute("""UPDATE email_outbox SET state='failed',payload=NULL,lease=NULL
            WHERE state='sending' AND lease_until<=? AND attempts>=?""", (now, MAX_ATTEMPTS))
        row = conn.execute("""SELECT * FROM email_outbox WHERE expires_at>? AND attempts<?
            AND ((state='pending' AND available_at<=?) OR (state='sending' AND lease_until<=?))
            ORDER BY available_at,id LIMIT 1""", (now, MAX_ATTEMPTS, now, now)).fetchone()
        if row is None:
            return None
        job = dict(row)
        job['lease'] = secrets.token_urlsafe(24)
        job['attempts'] += 1
        conn.execute("""UPDATE email_outbox SET state='sending',lease=?,lease_until=?,attempts=?
            WHERE id=?""", (job['lease'], now + LEASE_SECONDS, job['attempts'], job['id']))
        return job


def _eligible(job):
    """No network inside this transaction; suppress superseded/used jobs."""
    with closing(db.get_connection()) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        current = conn.execute('SELECT state,lease,expires_at FROM email_outbox WHERE id=?',
                               (job['id'],)).fetchone()
        if (current is None or current['state'] != 'sending' or current['lease'] != job['lease']
                or current['expires_at'] <= time.time()):
            return False
        if job['kind'] == 'welcome':
            return conn.execute('SELECT 1 FROM users WHERE id=?', (job['user_id'],)).fetchone() is not None
        table = 'registration_challenges' if job['kind'] == 'registration' else 'password_reset_challenges'
        row = conn.execute(f'SELECT * FROM {table} WHERE id=?', (job['challenge_id'],)).fetchone()
        if (row is None or row['state'] != 'pending' or row['attempts'] >= 5
                or datetime.fromisoformat(row['expires_at']).timestamp() <= time.time()):
            return False
        if job['kind'] == 'reset':
            # Same HTTP work for all emails; account existence is consulted only here.
            if not job['resolved']:
                users = conn.execute('SELECT id FROM users WHERE lower(trim(email))=? LIMIT 2',
                                     (row['email'],)).fetchall()
                uid = users[0]['id'] if len(users) == 1 else None
                conn.execute('UPDATE password_reset_challenges SET user_id=? WHERE id=?',
                             (uid, job['challenge_id']))
                conn.execute('UPDATE email_outbox SET resolved=1 WHERE id=?', (job['id'],))
            else:
                uid = row['user_id']
            if uid is None:
                return False
            return conn.execute('SELECT 1 FROM users WHERE id=? AND lower(trim(email))=?',
                                (uid, row['email'])).fetchone() is not None
        return True


def _finish(job, state):
    with closing(db.get_connection()) as conn, conn:
        if state == 'pending':
            delay = min(5 * 2 ** (job['attempts'] - 1), 300)
            conn.execute("""UPDATE email_outbox SET state='pending',lease=NULL,available_at=?
                WHERE id=? AND lease=?""", (time.time() + delay, job['id'], job['lease']))
        else:
            conn.execute('''UPDATE email_outbox SET state=?,payload=NULL,lease=NULL
                WHERE id=? AND lease=?''', (state, job['id'], job['lease']))


def process_one():
    job = _claim()
    if job is None:
        return False
    try:
        if not _eligible(job):
            _finish(job, 'cancelled')
            return True
        payload = json.loads(cipher().decrypt(job['payload'].encode()))
        if payload['transport'] == 'resend':
            sent = resend_mailer.send_email(payload['to'], payload['message'],
                        idempotency_key=job['id'], from_email=payload['from'])
        else:
            import mailer
            sent, _ = mailer._send_code(payload['to'], payload['code'],
                                        payload['message']['subject'], '')
        state = 'sent' if sent else ('failed' if job['attempts'] >= MAX_ATTEMPTS else 'pending')
    except Exception:
        # Do not serialize exception text, headers, email addresses or message bodies.
        state = 'failed' if job['attempts'] >= MAX_ATTEMPTS else 'pending'
    if state != 'sent':
        logger.warning('Email delivery deferred or exhausted')
    _finish(job, state)
    # Delivery failures never alter the externally verifiable challenge state.
    return True


class MailWorker:
    def __init__(self):
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self._run, name='qinndy-mail', daemon=True)

    def start(self):
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.thread.is_alive():
            self.thread.join(timeout=20)
        # A terminated process leaves its lease for recovery by the next worker.

    def _run(self):
        while not self.stop_event.is_set():
            try:
                worked = process_one()
            except Exception:
                logger.warning('Email worker temporarily unavailable')
                worked = False
            self.stop_event.wait(0.1 if worked else 1.0)
