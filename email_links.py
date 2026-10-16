"""Hashed 256-bit capabilities bound to existing, expiring auth challenges."""
from contextlib import closing
import hashlib
import ipaddress
import os
import re
import secrets
import time
from urllib.parse import urlsplit

import db


def public_origin():
    origin = os.getenv('QINNDY_PUBLIC_API_ORIGIN', '').rstrip('/')
    parsed = urlsplit(origin)
    host = parsed.hostname or ''
    if (parsed.scheme != 'https' or not host or parsed.username or parsed.password
            or parsed.path or parsed.query or parsed.fragment or parsed.port not in (None, 443)
            or any(c.isspace() for c in origin) or host == 'localhost'
            or host.endswith(('.localhost', '.local', '.internal')) or '.' not in host):
        raise ValueError('Configure a public HTTPS QINNDY_PUBLIC_API_ORIGIN')
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        if not address.is_global:
            raise ValueError('Public HTTPS origin required')
    return origin


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def create_link(kind, challenge_id):
    origin = public_origin()
    challenge = (db.get_registration_challenge(challenge_id) if kind == 'registration'
                 else db.get_password_reset_challenge(challenge_id))
    if not challenge or challenge['state'] != 'pending':
        raise ValueError('Unavailable challenge')
    from datetime import datetime
    token = secrets.token_urlsafe(32)
    with closing(db.get_connection()) as conn, conn:
        conn.execute('DELETE FROM email_links WHERE expires_at<=?', (time.time(),))
        conn.execute('INSERT OR REPLACE INTO email_links VALUES (?,?,?,?,?)',
                     (digest(token), kind, challenge_id, challenge['code_hash'],
                      datetime.fromisoformat(challenge['expires_at']).timestamp()))
    # Fragment never reaches HTTP access logs or the Referer header.
    return f'{origin}/auth/email/{kind}#{token}'


def resolve_link(kind, token):
    if not isinstance(token, str) or not re.fullmatch(r'[A-Za-z0-9_-]{43}', token):
        return None
    with closing(db.get_connection()) as conn:
        row = conn.execute('SELECT * FROM email_links WHERE token_hash=? AND kind=? AND expires_at>?',
                           (digest(token), kind, time.time())).fetchone()
    return dict(row) if row else None


def matches(kind, token, challenge):
    link = resolve_link(kind, token)
    return bool(link and link['challenge_id'] == challenge['id']
                and link['code_hash'] == challenge['code_hash'])


def send_welcome(user_id):
    """Compatibility helper: enqueue only; delivery belongs to the worker."""
    import email_outbox
    with closing(db.get_connection()) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        user = conn.execute('SELECT email FROM users WHERE id=?', (user_id,)).fetchone()
        if user is not None:
            email_outbox.enqueue_welcome(conn, user_id, user['email'])
