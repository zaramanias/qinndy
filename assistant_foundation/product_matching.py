"""Small reviewed whole-description grammar; no substring product assignment."""
import re
from assistant_foundation.quantities import _SIZE


def product_key(name):
    text=(name or '').casefold().strip()
    # Receipt abbreviations accepted only as complete known descriptions.
    if re.fullmatch(r'lech\.ent\.consum\s*\d+(?:[.,]\d+)?\s*l',text):
        return 'milk'
    text=_SIZE.sub(' ',text)
    text=' '.join(text.split())
    if text in {'milk','молоко','leche','llet','leche entera','leche semidesnatada','llet sencera'}:
        return 'milk'
    return None
