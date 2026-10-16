"""Authoritative beta currency/source vocabulary; no detection or FX conversion."""
from enum import Enum
SUPPORTED_CURRENCIES = (
    'EUR', 'USD', 'GBP', 'CHF', 'PLN', 'SEK', 'NOK', 'DKK', 'ISK', 'CZK',
    'HUF', 'RON', 'ALL', 'BAM', 'MKD', 'RSD', 'MDL', 'UAH', 'BYN', 'RUB',
    'TRY', 'GEL', 'AMD', 'AZN',
)


def validate_currency(value):
    if type(value) is not str or value not in SUPPORTED_CURRENCIES:
        raise ValueError('Unsupported currency')
    return value


class ExpenseCurrencySource(str, Enum):
    ACCOUNT_PRIMARY = 'ACCOUNT_PRIMARY'
