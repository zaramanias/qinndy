import unittest
from category_rules import match_categories, matching_categories, SUPPORTED_LANGUAGES
from merchant_parser import infer_merchant


class CategoryRuleTests(unittest.TestCase):
    def test_existing_signals(self):
        for text, category in [('prendas de vestir', 'clothing'),
                               ('CONFECCIONES', 'clothing'),
                               ('supermarket', 'groceries'),
                               ('pharmacy', 'beauty'),
                               ('bookshop', 'books'),
                               ('кафе', 'restaurants'),
                               ('parking', 'transport')]:
            with self.subTest(text=text):
                self.assertEqual(match_categories(text), {category})

    def test_vehicle_exclusion(self):
        self.assertNotIn('transport', match_categories(
            'Comercio al por menor, excepto de vehículos de motor y motocicletas'))
        self.assertEqual(match_categories('vehículos de motor'), {'transport'})
        self.assertEqual(match_categories('excepto de vehículos de motor y motocicletas; prendas de vestir'), {'clothing'})

    def test_priority_and_multiple_matches(self):
        self.assertEqual(match_categories('supermarket restaurant'), {'groceries', 'restaurants'})
        self.assertEqual(matching_categories('supermarket restaurant'), ('restaurants', 'groceries'))
        self.assertEqual(infer_merchant(['supermarket restaurant', 'TOTAL 10.00'])[1], 'restaurants')

    def test_none_keeps_all_languages(self):
        text = 'prendas de vestir pharmacy книги parking'
        expected = {'clothing', 'beauty', 'books', 'transport'}
        self.assertEqual(match_categories(text), expected)
        self.assertEqual(match_categories(text, language=None), expected)
        self.assertEqual(SUPPORTED_LANGUAGES, ('ru', 'es', 'en'))

    def test_spanish_includes_common_only_with_spanish(self):
        self.assertEqual(match_categories('confecciones parking pharmacy книги', language='es'),
                         {'clothing', 'transport'})
        self.assertEqual(match_categories('excepto de vehículos de motor y motocicletas', language='es'), set())

    def test_english_does_not_apply_spanish_signals(self):
        self.assertEqual(match_categories('prendas de vestir confecciones', language='en'), set())
        self.assertEqual(match_categories('pharmacy parking', language='en'), {'beauty', 'transport'})

    def test_russian_includes_common_only_with_russian(self):
        self.assertEqual(match_categories('книги parking pharmacy confecciones', language='ru'),
                         {'books', 'transport'})

    def test_unsupported_language_is_explicit(self):
        for language in ('fr', '', 'ES'):
            with self.subTest(language=language), self.assertRaisesRegex(ValueError, 'Unsupported category language'):
                match_categories('parking confecciones', language=language)
