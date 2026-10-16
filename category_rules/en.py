"""Existing category signals; priority preserves the original rule order."""
RULES = (
    (0, '\\b(?:vehicles)\\b', 'transport'),
    (1, '\\b(?:restaurant)\\b', 'restaurants'),
    (2, '\\b(?:supermarket)\\b', 'groceries'),
    (3, '\\b(?:pharmacy)\\b', 'beauty'),
    (4, '\\b(?:bookshop|bookstore)\\b', 'books'),
    (6, '\\b(?:clothing)\\b', 'clothing'),
    (7, '\\b(?:hardware)\\b', 'home'),
)
