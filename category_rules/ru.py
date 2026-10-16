"""Existing Russian category signals, with unchanged priorities."""
RULES = (
    (1, '\\b(?:ресторан|кафе)\\b', 'restaurants'),
    (2, '\\b(?:супермаркет|продукты)\\b', 'groceries'),
    (3, '\\b(?:аптека|косметика)\\b', 'beauty'),
    (4, '\\b(?:книги|канцтовары)\\b', 'books'),
    (6, '\\b(?:одежда|обувь)\\b', 'clothing'),
    (8, '\\b(?:такси|парковка)\\b', 'transport'),
)
