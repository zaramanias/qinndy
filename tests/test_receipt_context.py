import unittest

from receipt_context import detect_receipt_context
from receipt_models import ReceiptContext


class ReceiptContextTests(unittest.TestCase):
    def test_clear_languages_and_input_unchanged(self):
        examples = {
            'es': ['TIENDA SOL', 'Fecha: 21/09/2026', 'EFECTIVO 20,00 EUR', 'Cambio 10,00', 'Gracias', 'TOTAL 10.00'],
            'en': ['SOME STORE', 'DATE: 2026-09-21', 'Cash $20.00', 'Change 10.00', 'Thank you!', 'TOTAL 10.00'],
            'ru': ['МАГАЗИН', 'Дата: 21.09.2026', 'Наличные 20,00', 'Сдача 10,00', 'Итого 10,00'],
        }
        for language, lines in examples.items():
            with self.subTest(language=language):
                original = list(lines)
                self.assertEqual(detect_receipt_context(lines), ReceiptContext(language, None))
                self.assertEqual(lines, original)

    def test_shared_total_is_not_evidence(self):
        self.assertEqual(detect_receipt_context(['TOTAL 10.00']), ReceiptContext())

    def test_ambiguous_languages(self):
        for lines in [
            ['Fecha 21/09/2026', 'Efectivo 10.00', 'Cash 10.00', 'Change 0.00'],
            ['Fecha 21/09/2026', 'Efectivo 10.00', 'Gracias', 'Cash 10.00', 'Thank you'],
        ]:
            with self.subTest(lines=lines):
                self.assertEqual(detect_receipt_context(lines), ReceiptContext())

    def test_merchant_names_are_not_evidence(self):
        for name in ['Mercadona', 'LIDL', 'THANK YOU SHOP', 'CASH CHANGE RECEIPT',
                     'FECHA CAJA FACTURA SL', 'МАГАЗИН ЧЕК ДАТА КАССА', 'Cash']:
            with self.subTest(name=name):
                self.assertEqual(detect_receipt_context([name]), ReceiptContext())

    def test_weak_repeated_and_empty_evidence(self):
        for lines in [[], [''], ['Gracias'], ['Cash 10.00'] * 5,
                      ['Cash 10.00', 'Thank you'], ['parking', 'confecciones', 'farmacia']]:
            with self.subTest(lines=lines):
                self.assertEqual(detect_receipt_context(lines), ReceiptContext())


class ReceiptCountryTests(unittest.TestCase):
    def test_explicit_country_and_unchanged_input(self):
        lines = ['TIENDA SOL', 'España', 'Fecha 21/09/2026', 'Efectivo 20.00', 'Cambio 10.00']
        original = list(lines)
        self.assertEqual(detect_receipt_context(lines), ReceiptContext('es', 'ES'))
        self.assertEqual(lines, original)

    def test_independent_spanish_signals(self):
        lines = ['SOL', 'Tel: +34 912 345 678', 'VAT: ESB12345678']
        self.assertEqual(detect_receipt_context(lines), ReceiptContext(None, 'ES'))
        for field in lines[1:]:
            self.assertIsNone(detect_receipt_context(['SOL', field]).country)

    def test_russian_fiscal_evidence(self):
        lines = ['МАГАЗИН', 'ИНН 1234567890', 'ФН 1234567890123456', 'Итого 100.00 руб.']
        self.assertEqual(detect_receipt_context(lines), ReceiptContext(None, 'RU'))
        self.assertIsNone(detect_receipt_context(['ИНН 1234567890', '100 руб.']).country)
        self.assertIsNone(detect_receipt_context(lines[:-1]).country)

    def test_country_is_independent_of_language(self):
        lines = ['SHOP', 'Country: Spain', 'Date 21/09/2026', 'Cash 20.00', 'Change 10.00']
        self.assertEqual(detect_receipt_context(lines), ReceiptContext('en', 'ES'))
        for name, country in [('Spain', 'ES'), ('Россия', 'RU'), ('Russia', 'RU'),
                              ('United Kingdom', 'GB'), ('United States', 'US'), ('USA', 'US')]:
            with self.subTest(name=name):
                self.assertEqual(detect_receipt_context(['Country: ' + name]), ReceiptContext(None, country))

    def test_currency_alone_is_insufficient(self):
        for currency in ['USD', 'GBP', 'EUR', '€', '$', '£', '₽', 'руб']:
            with self.subTest(currency=currency):
                self.assertIsNone(detect_receipt_context(['TOTAL 10.00 ' + currency]).country)

    def test_conflicting_strong_evidence(self):
        for lines in [['SHOP', 'Country: Spain', 'Country: USA'],
                      ['SHOP', 'España', 'ИНН 1234567890', 'ФН 1234567890123456', '100 ₽'],
                      ['Country: United Kingdom', 'Tel: +34 912345678', 'NIF: ESB12345678']]:
            with self.subTest(lines=lines):
                self.assertIsNone(detect_receipt_context(lines).country)

    def test_merchant_names_are_not_country_evidence(self):
        for name in ['España', 'Spain', 'USA', 'United Kingdom', 'Russia',
                     'España Market', 'Bank of Russia', 'USA SHOP', 'Россия Торг']:
            with self.subTest(name=name):
                self.assertIsNone(detect_receipt_context([name, 'TOTAL 10.00']).country)
        self.assertIsNone(detect_receipt_context(['SHOP', 'Made in Spain']).country)

    def test_explicit_address(self):
        self.assertEqual(detect_receipt_context(['SHOP', 'Address: 10 Main Street, United Kingdom']).country, 'GB')
