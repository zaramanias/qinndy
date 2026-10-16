import unittest
from unittest.mock import patch
from categories import CANONICAL_CATEGORIES, normalize_category
from i18n import canonical_category, tr


class CategoryTests(unittest.TestCase):
    def test_all_canonical_categories_and_spacing(self):
        self.assertEqual(len(CANONICAL_CATEGORIES), 20)
        self.assertEqual(len(set(CANONICAL_CATEGORIES)), 20)
        for name in CANONICAL_CATEGORIES:
            self.assertEqual(normalize_category("  " + name.upper().replace(" / ", " /  ") + " "), name)

    def test_legacy_and_custom_values(self):
        self.assertEqual(
            normalize_category("Продукты/супермаркет"),
            "groceries"
        )

    def test_only_category_translations_round_trip(self):
        for lang in ("ru", "en", "es"):
            with patch("i18n.language", return_value=lang):
                for category in CANONICAL_CATEGORIES:
                    self.assertEqual(canonical_category(tr(category)), category)
        with patch("i18n.language", return_value="ru"):
            self.assertEqual(tr("groceries"), "Продукты / Супермаркет")
            self.assertEqual(tr("clothing"), "Одежда")
        with patch("i18n.language", return_value="es"):
            self.assertEqual(tr("transport"), "Transporte y coche")
