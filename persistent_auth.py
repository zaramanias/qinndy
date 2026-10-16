"""HttpOnly cookie exchange for the Streamlit host (see run_app.py)."""
import ipaddress
import hashlib
import secrets
import time
from contextlib import closing
from urllib.parse import urlsplit

import db

COOKIE_NAME = 'docagent_session'
CONSENT_COOKIE = 'docagent_cookie_consent'
CONSENT_VERSION = '1'
COOKIE_TTL = 7 * 24 * 3600
ENDPOINT = '/_docagent/session'
ENABLED = False


def is_enabled():
    """The server capability survives Streamlit re-importing this module."""
    if ENABLED:
        return True
    from streamlit import runtime
    return runtime.exists() and getattr(runtime.get_instance(), '_docagent_cookie_enabled', False)



def issue_ticket(token):
    ticket = secrets.token_urlsafe(32)
    with closing(db.get_connection()) as conn, conn:
        conn.execute('DELETE FROM cookie_tickets WHERE expires_at < ?', (time.time(),))
        conn.execute('INSERT INTO cookie_tickets VALUES (?, ?, ?)',
                     (hashlib.sha256(ticket.encode()).hexdigest(), token, time.time() + 60))
    return ticket


def consume_ticket(ticket):
    if not isinstance(ticket, str) or len(ticket) > 100:
        return None
    with closing(db.get_connection()) as conn, conn:
        conn.execute('BEGIN IMMEDIATE')
        digest = hashlib.sha256(ticket.encode()).hexdigest()
        row = conn.execute('SELECT session_token FROM cookie_tickets WHERE ticket_hash=? AND expires_at>?',
                           (digest, time.time())).fetchone()
        conn.execute('DELETE FROM cookie_tickets WHERE ticket_hash=?', (digest,))
        if row and conn.execute('SELECT 1 FROM user_sessions WHERE session_token=? AND expires_at>?',
                                (row[0], time.time())).fetchone():
            return row[0]
    return None


def with_local_proxy(app):
    """Trust forwarded HTTPS only from the local tunnel, including IPv6."""
    from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware
    return ProxyHeadersMiddleware(CookieMiddleware(app), trusted_hosts=['127.0.0.1', '::1'])


class CookieMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http' or scope['path'] != ENDPOINT:
            return await self.app(scope, receive, send)
        from starlette.requests import Request
        from starlette.responses import JSONResponse
        from starlette.concurrency import run_in_threadpool
        request = Request(scope, receive)
        origin = urlsplit(request.headers.get('origin', ''))
        secure = request.url.scheme == 'https'
        local = request.url.hostname in ('localhost', '127.0.0.1', '::1')
        valid_origin = origin.scheme == request.url.scheme and origin.netloc == request.url.netloc
        if request.method != 'POST' or not valid_origin or request.headers.get('x-docagent-request') != '1':
            return await JSONResponse({'ok': False}, status_code=403)(scope, receive, send)
        try:
            # Small bounded body; never accept credentials or tokens in the URL.
            body = b''
            async for chunk in request.stream():
                body += chunk
                if len(body) > 1024:
                    raise ValueError('request too large')
            import json
            data = json.loads(body)
            if not isinstance(data, dict):
                raise ValueError('invalid request')
            # Consent contains no authentication secret. Permit only this preference
            # on RFC1918 LAN HTTP; session-token actions still require HTTPS/localhost.
            try:
                address = ipaddress.ip_address(request.url.hostname)
                private_lan = any(address in ipaddress.ip_network(network) for network in
                                  ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16'))
            except ValueError:
                private_lan = False
            if not secure and not local and not (
                private_lan and data.get('action') in ('consent', 'reject', 'verify_consent')
            ):
                return await JSONResponse({'ok': False}, status_code=403)(scope, receive, send)
            response = JSONResponse({'ok': True}, headers={'Cache-Control': 'no-store'})
            if data.get('action') == 'verify_consent':
                expected = {'consent': CONSENT_VERSION, 'reject': 'rejected'}.get(data.get('ticket'))
                return await JSONResponse(
                    {'ok': expected is not None and request.cookies.get(CONSENT_COOKIE) == expected},
                    headers={'Cache-Control': 'no-store'},
                )(scope, receive, send)
            if data.get('action') == 'language':
                choice = data.get('ticket')
                if choice not in ('ru', 'en', 'es'):
                    raise ValueError('invalid language')
                response.set_cookie('docagent_language', choice, max_age=180 * 24 * 3600, path='/', secure=secure, httponly=True, samesite='strict')
            elif data.get('action') == 'consent':
                response.set_cookie(CONSENT_COOKIE, CONSENT_VERSION, max_age=180 * 24 * 3600,
                                    path='/', secure=secure, httponly=True, samesite='strict')
            elif data.get('action') == 'reject':
                response.set_cookie(CONSENT_COOKIE, 'rejected', max_age=180 * 24 * 3600,
                                    path='/', secure=secure, httponly=True, samesite='strict')
                response.delete_cookie(COOKIE_NAME, path='/', secure=secure, httponly=True, samesite='strict')
            elif data.get('action') == 'clear':
                token = request.cookies.get(COOKIE_NAME)
                if token:
                    await run_in_threadpool(db.destroy_session, token)
                response.delete_cookie(COOKIE_NAME, path='/', secure=secure, httponly=True, samesite='strict')
            elif data.get('action') == 'set':
                token = await run_in_threadpool(consume_ticket, data.get('ticket'))
                if not token:
                    raise ValueError('expired ticket')
                response.set_cookie(COOKIE_NAME, token, max_age=COOKIE_TTL, path='/',
                                    secure=secure, httponly=True, samesite='strict')
            else:
                raise ValueError('invalid action')
        except (ValueError, TypeError):
            response = JSONResponse({'ok': False}, status_code=400, headers={'Cache-Control': 'no-store'})
        await response(scope, receive, send)
