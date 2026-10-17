"""Application default is a denomination assumption, never OCR verification."""
import os
import re

from account_currency import validate_currency


def denomination(field, *, allow_default=True):
    if field.status == 'VERIFIED':
        if not isinstance(field.value, str) or not re.fullmatch('[A-Z]{3}', field.value):
            raise ValueError('invalid_verified_currency')
        return field.value, 'VERIFIED', 'verified_evidence'
    # An explicit unverified label is NOT absence: do not overwrite it.
    if field.value is not None:
        return None, 'UNKNOWN', 'unknown'
    if not allow_default:
        return None, 'UNKNOWN', 'unknown'
    configured = os.environ.get('QINNDY_DEFAULT_CURRENCY', '')
    if configured:
        if not re.fullmatch('[A-Z]{3}', configured):
            raise ValueError('invalid_default_currency_configuration')
        return configured, 'CONFIGURED_DEFAULT', 'configured_default'
    return None, 'UNKNOWN', 'unknown'


def expense_denomination(field):
    """Expense snapshots are application records; legacy absence never uses env."""
    if field.status == 'APPLICATION_RECORD' and field.stored_status == 'ACCOUNT_PRIMARY':
        try:
            currency = validate_currency(field.value)
        except ValueError:
            raise ValueError('invalid_expense_currency') from None
        return currency, 'APPLICATION_RECORD', 'ACCOUNT_PRIMARY'
    return denomination(field, allow_default=False)
