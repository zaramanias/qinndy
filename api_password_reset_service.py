"""Persistent reset-code delivery, independent of HTTP and Streamlit."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import secrets

import db
import email_outbox

PASSWORD_RESET_TTL_SECONDS = 900


class PasswordResetValidationError(ValueError):
    pass


class PasswordResetRateLimitError(Exception):
    pass


@dataclass(frozen=True)
class PasswordResetStartResult:
    challenge_id: str
    expires_in: int


def start_password_reset(email) -> PasswordResetStartResult:
    if not isinstance(email, str):
        raise PasswordResetValidationError()
    email = email.strip().lower()
    if not db.is_valid_email(email):
        raise PasswordResetValidationError()
    if not db.allow_auth_attempt('reset_send', email, 3, PASSWORD_RESET_TTL_SECONDS):
        raise PasswordResetRateLimitError()
    # Recipient lookup is performed only by the worker, never on the HTTP path.
    user_id = None
    code = db.generate_reset_code()
    code_hash = db.hash_password(code)
    challenge_id = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    delivery = email_outbox.prepare('reset', email, code, challenge_id)
    db.create_or_replace_password_reset_challenge(
        challenge_id, email, user_id, code_hash, now.isoformat(),
        (now + timedelta(seconds=PASSWORD_RESET_TTL_SECONDS)).isoformat(),
        delivery=delivery,
    )
    # Neither account existence nor delivery outcome is exposed in the result.
    return PasswordResetStartResult(challenge_id, PASSWORD_RESET_TTL_SECONDS)


class PasswordResetChallengeError(Exception):
    pass


class PasswordResetCodeError(Exception):
    pass


@dataclass(frozen=True)
class PasswordResetVerifyResult:
    status: str = "ok"


def verify_password_reset(challenge_id, code, new_password, *, link_token=None) -> PasswordResetVerifyResult:
    if (not isinstance(challenge_id, str) or not challenge_id.strip()
            or not isinstance(new_password, str) or db.validate_password(new_password)):
        raise PasswordResetValidationError()
    challenge = db.get_password_reset_challenge(challenge_id)
    if (challenge is None or challenge['state'] != 'pending' or challenge['attempts'] >= 5
            or datetime.fromisoformat(challenge['expires_at']) <= datetime.now(timezone.utc)):
        raise PasswordResetChallengeError()
    if not db.allow_auth_attempt('reset_verify', challenge['email'], 5, PASSWORD_RESET_TTL_SECONDS):
        raise PasswordResetRateLimitError()
    import email_links
    valid = (email_links.matches('reset', link_token, challenge) if link_token is not None
             else isinstance(code, str) and len(code) == 6
             and all(c in '0123456789' for c in code)
             and db.verify_password(code, challenge['code_hash']))
    if not valid:
        db.increment_password_reset_challenge_attempts(challenge_id, max_attempts=5)
        raise PasswordResetCodeError()
    password_hash = db.hash_password(new_password)
    try:
        db.complete_password_reset_with_challenge(
            challenge_id, challenge['code_hash'], password_hash, datetime.now(timezone.utc).isoformat(),
            link_token_hash=email_links.digest(link_token) if link_token is not None else None)
    except db.PasswordResetUnavailableError:
        raise PasswordResetChallengeError() from None
    return PasswordResetVerifyResult()
