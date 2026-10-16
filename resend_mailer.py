"""Server-only Resend REST transport. Never log requests, responses or exceptions."""
import json
import logging
import os
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")
logger = logging.getLogger(__name__)


def _delivery_failed(category, status=None):
    # Only fixed categories and numeric HTTP status; never exception/body/header data.
    safe_status = status if type(status) is int and 100 <= status <= 599 else "unavailable"
    logger.warning("Resend delivery failed: category=%s http_status=%s", category, safe_status)
    return False


def is_configured():
    return bool(os.getenv('RESEND_API_KEY'))


def send_email(to_email, message, *, idempotency_key=None, from_email=None):
    # Resend POST /emails has no per-message tracking controls. Keep both
    # click_tracking and open_tracking disabled on the sending domain instead;
    # these are PATCH /domains/{id} fields, not supported email payload fields.
    payload = dict(message, to=[to_email],
                   **{'from': from_email or f"qinndy <{os.getenv('RESEND_FROM_EMAIL', 'support@qinndy.com')}>",
                      'reply_to': 'support@qinndy.com'})
    headers = {'Authorization': 'Bearer ' + os.getenv('RESEND_API_KEY', ''),
               'Content-Type': 'application/json',
               'User-Agent': 'qinndy/1.0'}
    if idempotency_key:
        headers['Idempotency-Key'] = idempotency_key
    try:
        request = Request('https://api.resend.com/emails', data=json.dumps(payload).encode(),
                          headers=headers, method='POST')
        with urlopen(request, timeout=15) as response:
            if 200 <= response.status < 300:
                return True
            return _delivery_failed('provider_rejected', response.status)
    except HTTPError as error:
        return _delivery_failed('provider_rejected', error.code)
    except TimeoutError:
        return _delivery_failed('timeout')
    except URLError as error:
        return _delivery_failed('timeout' if isinstance(error.reason, TimeoutError) else 'network_error')
    except OSError:
        return _delivery_failed('network_error')
    except Exception:
        # Provider bodies and exception strings can contain credentials or email content.
        return _delivery_failed('unexpected_error')
