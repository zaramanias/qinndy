import unittest
from receipt_models import ReceiptContext, ReceiptResult
from receipt_parser import parse_receipt


class ReceiptResultTests(unittest.TestCase):
    def test_named_result_fields(self):
        result = parse_receipt(["Mercadona", "20/09/2026", "TOTAL 12,50"])
        self.assertIsInstance(result, ReceiptResult)
        self.assertEqual(result.merchant, "Mercadona")
        self.assertEqual(result.category, "groceries")
        self.assertEqual(result.total, 12.5)
        self.assertEqual(result.date, "2026-09-20")

    def test_empty_lines_preserve_fallback(self):
        for fallback in (None, "2026-09-20", "unchanged fallback"):
            with self.subTest(fallback=fallback):
                result = parse_receipt([], fallback_date=fallback)
                self.assertIsInstance(result, ReceiptResult)
                self.assertEqual(result.merchant, "Не найдено")
                self.assertEqual(result.category, "other")
                self.assertEqual(result.total, 0.0)
                self.assertEqual(result.date, fallback)

    def test_receipt_context(self):
        context = ReceiptContext(language='es', country='ES')

        self.assertEqual(context.language, 'es')
        self.assertEqual(context.country, 'ES')

        empty = ReceiptContext()
        self.assertIsNone(empty.language)
        self.assertIsNone(empty.country)
