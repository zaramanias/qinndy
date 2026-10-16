import unittest

from category_rules import match_categories
from receipt_models import ReceiptContext
from receipt_parser import parse_receipt


class SpanishServiceStationTests(unittest.TestCase):
    def test_spanish_station_names_preserve_merchant(self):
        for name in ('E.S. SHELL SERRERIA', 'E.S SHELL SERRERIA',
                     'E S SHELL SERRERIA', 'E. S. LUNA',
                     'E.S. RUTA NORTE', 'ESTACION DE SERVICIO LUNA',
                     'ESTACIÓN DE SERVICIO RUTA NORTE'):
            with self.subTest(name=name):
                receipt = parse_receipt([name, '03/10/26 12:30', 'TOTAL 24,50'],
                                        context=ReceiptContext(language='es', country='ES'))
                self.assertEqual(receipt.merchant, name)
                self.assertEqual(receipt.category, 'transport')
                self.assertEqual(receipt.date, '2026-10-03')
                self.assertEqual(receipt.total, 24.5)

    def test_abbreviation_requires_spanish_language_context(self):
        for language in (None, 'en', 'ru'):
            for name in ('E.S. LUNA', 'E.S LUNA', 'E S LUNA'):
                with self.subTest(language=language, name=name):
                    self.assertNotIn('transport', match_categories(name, language=language))

    def test_unrelated_prefixes_and_embedded_abbreviation_do_not_match(self):
        for name in ('ES LUNA', 'ESPACIO LUNA', 'ESTILO LUNA', 'ESPECIAL LUNA',
                     'E.S.LUNA', 'E SOMBRA', 'TIENDA E.S. LUNA', 'ESTACION DE SERVICIOS DIGITALES'):
            with self.subTest(name=name):
                self.assertNotIn('transport', match_categories(name, language='es'))

    def test_full_spanish_phrase_is_evidence_with_unknown_language(self):
        self.assertEqual(match_categories('ESTACIÓN DE SERVICIO LUNA'), {'transport'})
        self.assertNotIn('transport', match_categories('ESTACION DE SERVICIO LUNA', language='en'))
