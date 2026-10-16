"""Persistent registration-code delivery, independent of HTTP and Streamlit."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import secrets

import db
import email_outbox

REGISTRATION_TTL_SECONDS = 900
REGISTRATION_RESEND_SECONDS = 60


class RegistrationValidationError(ValueError):
    pass


class RegistrationEmailExistsError(Exception):
    pass


class RegistrationRateLimitError(Exception):
    pass


class RegistrationDeliveryError(Exception):
    pass


@dataclass(frozen=True)
class RegistrationStartResult:
    challenge_id: str
    expires_in: int
    resend_after: int


def start_registration(email) -> RegistrationStartResult:
    if not isinstance(email, str):
        raise RegistrationValidationError()
    email = email.strip().lower()
    if not db.is_valid_email(email):
        raise RegistrationValidationError()
    # Share registration quotas with Streamlit; login/reset scopes stay separate.
    if not db.allow_auth_attempt('registration_resend', email, 1, REGISTRATION_RESEND_SECONDS):
        raise RegistrationRateLimitError()
    if not db.allow_auth_attempt('registration', email, 3, REGISTRATION_TTL_SECONDS):
        raise RegistrationRateLimitError()
    code = db.generate_reset_code()
    code_hash = db.hash_password(code)
    challenge_id = secrets.token_urlsafe(32)
    if db.email_exists(email):
        # Same public shape and password-hash work; no email or challenge for an existing account.
        return RegistrationStartResult(challenge_id, REGISTRATION_TTL_SECONDS, REGISTRATION_RESEND_SECONDS)
    now = datetime.now(timezone.utc)
    try:
        delivery = email_outbox.prepare('registration', email, code, challenge_id)
    except Exception:
        raise RegistrationDeliveryError() from None
    db.create_or_replace_registration_challenge(
        challenge_id, email, code_hash, now.isoformat(),
        (now + timedelta(seconds=REGISTRATION_TTL_SECONDS)).isoformat(),
        (now + timedelta(seconds=REGISTRATION_RESEND_SECONDS)).isoformat(),
        delivery=delivery,
    )
    return RegistrationStartResult(challenge_id, REGISTRATION_TTL_SECONDS, REGISTRATION_RESEND_SECONDS)


class RegistrationChallengeError(Exception):
    pass


class RegistrationCodeError(Exception):
    pass


@dataclass(frozen=True)
class RegistrationVerifyResult:
    status: str = "ok"


def verify_registration(challenge_id, code, name, password, *, link_token=None) -> RegistrationVerifyResult:
    if (not isinstance(challenge_id, str) or not challenge_id.strip()
            or not isinstance(code, str) or len(code) != 6
            or any(char not in "0123456789" for char in code)
            or not isinstance(name, str) or not name.strip()
            or not isinstance(password, str) or db.validate_password(password)):
        raise RegistrationValidationError()
    challenge = db.get_registration_challenge(challenge_id)
    if challenge is not None and challenge['state'] == 'used':
        return RegistrationVerifyResult()
    if (challenge is None or challenge['state'] != 'pending'
            or challenge['attempts'] >= 5
            or datetime.fromisoformat(challenge['expires_at']) <= datetime.now(timezone.utc)):
        raise RegistrationChallengeError()
    import email_links
    valid = (email_links.matches('registration', link_token, challenge) if link_token is not None
             else db.verify_password(code, challenge['code_hash']))
    if not valid:
        db.increment_registration_challenge_attempts(challenge_id, max_attempts=5)
        raise RegistrationCodeError()
    password_hash = db.hash_password(password)
    try:
        db.complete_registration_with_user(
            challenge_id, challenge['code_hash'], name.strip(), password_hash,
            datetime.now(timezone.utc),
        )
    except db.RegistrationUserExistsError:
        raise RegistrationEmailExistsError() from None
    except db.RegistrationUnavailableError:
        raise RegistrationChallengeError() from None
    return RegistrationVerifyResult()
