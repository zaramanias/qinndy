"""Opaque API tokens backed by hashed DB sessions, independent of Streamlit."""
import hashlib
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import Depends, Header, HTTPException

import db

API_SESSION_TTL_SECONDS = 24 * 60 * 60


def hash_api_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def issue_api_token(user_id: int) -> dict[str, str | int]:
    token = secrets.token_urlsafe(32)
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=API_SESSION_TTL_SECONDS)
    db.create_api_session(user_id, hash_api_token(token), expires_at.isoformat())
    return {"access_token": token, "expires_in": API_SESSION_TTL_SECONDS}


def resolve_api_token(token: str) -> int | None:
    if not isinstance(token, str) or not token:
        return None
    return db.get_api_session_user_id(hash_api_token(token))


def revoke_api_token(token: str) -> None:
    db.delete_api_session(hash_api_token(token))


def get_current_user_id(
    authorization: Annotated[str | None, Header()] = None,
) -> int:
    match = re.fullmatch(r"Bearer +([A-Za-z0-9._~+/-]+=*)", authorization or "", re.IGNORECASE)
    user_id = resolve_api_token(match.group(1)) if match else None
    if user_id is None:
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired authentication",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user_id


def require_account_currency(user_id: Annotated[int, Depends(get_current_user_id)]) -> int:
    """HTTP preflight only; expense persistence owns the transactional snapshot."""
    from account_currency import validate_currency
    try:
        user = db.get_user_by_id(user_id)
        if user is not None and user['primary_currency'] is not None:
            validate_currency(user['primary_currency'])
    except Exception:
        raise HTTPException(503, detail="Account settings temporarily unavailable") from None
    if user is None:
        raise HTTPException(401, detail="Invalid or expired authentication",
                            headers={"WWW-Authenticate": "Bearer"})
    if user['primary_currency'] is None:
        raise HTTPException(403, detail={
            "code": "CURRENCY_SELECTION_REQUIRED",
            "message": "Select a primary currency to continue.",
        })
    return user_id


def issue_api_token_for_login(user_id: int, expected_password_hash: str):
    token = secrets.token_urlsafe(32)
    expires_at = datetime.now(timezone.utc) + timedelta(seconds=API_SESSION_TTL_SECONDS)
    if not db.create_api_session_if_password_unchanged(
            user_id, expected_password_hash, hash_api_token(token), expires_at.isoformat()):
        return None
    return {"access_token": token, "expires_in": API_SESSION_TTL_SECONDS}


def limit_registration_source(request):
    """Limit enumeration before any account lookup; never trust raw proxy headers."""
    import ipaddress
    peer = request.client.host if request.client else 'unknown'
    try:
        address = ipaddress.ip_address(peer)
        peer = str(ipaddress.ip_network(f'{address}/64', strict=False)) if address.version == 6 else str(address)
    except ValueError:
        pass
    identity = hashlib.sha256(peer.encode()).hexdigest()
    if (not db.allow_auth_attempt('registration_source', identity, 10, 900)
            or not db.allow_auth_attempt('registration_global', 'all', 100, 900)):
        raise HTTPException(429, 'Too many registration attempts')


def admit_public_auth(request):
    """Charge all attempts, including successful/malformed ones; ignore raw headers."""
    import ipaddress
    from api_admission import _setting, _reject
    path = request.url.path
    kind = ('login' if path == '/auth/login' else
            'send' if path in ('/auth/register/start', '/auth/password-reset/start') else 'verify')
    peer = request.client.host if request.client else 'unknown'
    try:
        address = ipaddress.ip_address(peer)
        peer = str(ipaddress.ip_network(f'{address}/64', strict=False)) if address.version == 6 else str(address)
    except ValueError:
        # Missing/unparseable peer stays one fail-safe bucket, never a header identity.
        peer = 'unknown'
    identity = hashlib.sha256(peer.encode()).hexdigest()
    defaults = {'login': (10, 50, 100, 1000, 10000),
                'send': (5, 10, 30, 100, 500),
                'verify': (10, 30, 100, 300, 3000)}
    burst, source, global_limit, daily_source, daily_global = defaults[kind]
    rules = [('source_burst', identity, burst, 60), ('source', identity, source, 900),
             ('global', 'all', global_limit, 900), ('source_daily', identity, daily_source, 86400),
             ('global_daily', 'all', daily_global, 86400)]
    try:
        for scope, key, default, window in rules:
            limit = _setting('AUTH_' + kind.upper() + '_' + scope.upper() + '_LIMIT', default)
            if not db.allow_auth_attempt('public_auth_' + kind + '_' + scope, key, limit, window):
                _reject(429, 'Too many authentication attempts', window)
    except HTTPException:
        raise
    except Exception:
        _reject(503, 'Authentication temporarily unavailable', 5)


def admit_auth_account(kind, email):
    """Additional API email limits; normalized hashed key, existing service quotas stay."""
    from api_admission import _setting, _reject
    normalized = email.strip().lower()
    if not db.is_valid_email(normalized):
        return  # Service validation rejects; source/global was already charged.
    identity = hashlib.sha256(normalized.encode()).hexdigest()
    rules = [('daily', 100 if kind == 'login' else 5, 86400)]
    if kind == 'login': rules.insert(0, ('burst', 5, 60))
    if kind == 'reset': rules.insert(0, ('cooldown', 1, 60))
    try:
        for scope, default, window in rules:
            limit = _setting('AUTH_' + kind.upper() + '_ACCOUNT_' + scope.upper() + '_LIMIT', default)
            if not db.allow_auth_attempt('public_auth_' + kind + '_account_' + scope, identity, limit, window):
                _reject(429, 'Too many authentication attempts', window)
    except HTTPException:
        raise
    except Exception:
        _reject(503, 'Authentication temporarily unavailable', 5)
