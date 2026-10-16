"""Application default is a denomination assumption, never OCR verification."""
import os
import re


def denomination(field):
    if field.status == 'VERIFIED':
        if not isinstance(field.value, str) or not re.fullmatch('[A-Z]{3}', field.value):
            raise ValueError('invalid_verified_currency')
        return field.value, 'VERIFIED', 'verified_evidence'
    # An explicit unverified label is NOT absence: do not overwrite it.
    if field.value is not None:
        return None, 'UNKNOWN', 'unknown'
    configured = os.environ.get('QINNDY_DEFAULT_CURRENCY', '')
    if configured:
        if not re.fullmatch('[A-Z]{3}', configured):
            raise ValueError('invalid_default_currency_configuration')
        return configured, 'CONFIGURED_DEFAULT', 'configured_default'
    return None, 'UNKNOWN', 'unknown'
