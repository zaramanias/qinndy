"""Canonical category names; unknown user categories are preserved."""
import re

CANONICAL_CATEGORIES = ('groceries', 'restaurants', 'beauty', 'sports', 'books', 'home', 'clothing', 'transport', 'housing', 'subscriptions', 'travel', 'education', 'school', 'child', 'gifts', 'work', 'health', 'other', 'pets', 'electronics')

CATEGORY_LABELS_RU = {'groceries': 'Продукты / Супермаркет', 'restaurants': 'Кафе / Бары / Рестораны', 'beauty': 'Красота / Уход', 'sports': 'Спорт', 'books': 'Книги / Канцелярия', 'home': 'Товары для дома', 'clothing': 'Одежда', 'transport': 'Транспорт / Авто', 'housing': 'Жилье / Коммуналка', 'subscriptions': 'Подписки / Связь', 'travel': 'Путешествия', 'education': 'Образование', 'school': 'Школа', 'child': 'Ребенок', 'gifts': 'Подарки', 'work': 'Работа', 'health': 'Здоровье', 'other': 'Разное', 'pets': 'Домашние питомцы', 'electronics': 'Электроника'}


def _category_key(value):
    return re.sub(r"\s*/\s*", "/", re.sub(r"\s+", " ", value.strip().casefold()))


# Only explicit historical application labels are aliases.
LEGACY_CATEGORY_ALIASES = {
    'Продукты и супермаркет': 'groceries',
    'Кафе и рестораны': 'restaurants',
    'Красота и уход': 'beauty',
    'Красота и бытовая химия': 'beauty',
    'Книги и канцелярия': 'books',
    'Книги и канцтовары': 'books',
    'Универмаг / Одежда': 'clothing',
    'Транспорт и авто': 'transport',
    'Жилье и коммуналка': 'housing',
    'Подписки и связь': 'subscriptions',
    'Товары для дома / Разное': 'home',
}
_CATEGORY_LOOKUP = {_category_key(name): name for name in CANONICAL_CATEGORIES}
_CATEGORY_LOOKUP.update({_category_key(label): key for key, label in CATEGORY_LABELS_RU.items()})
_CATEGORY_LOOKUP.update({_category_key(old): new for old, new in LEGACY_CATEGORY_ALIASES.items()})


def normalize_category(value):
    text = str(value)
    return _CATEGORY_LOOKUP.get(_category_key(text), text)


def migrate_category_columns(conn, table, columns):
    """Idempotently convert known labels; preserve custom values and NULLs.

    Table and column names are internal constants supplied by DB initializers.
    The caller owns the transaction.
    """
    for column in columns:
        values = conn.execute(f'SELECT DISTINCT {column} FROM {table} WHERE {column} IS NOT NULL').fetchall()
        for (value,) in values:
            canonical = normalize_category(value)
            if canonical != value:
                conn.execute(f'UPDATE {table} SET {column}=? WHERE {column}=?', (canonical, value))
