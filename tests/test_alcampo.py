import unittest

from ocr_layout import ReceiptLines
from receipt_parser import parse_receipt


class AlcampoTests(unittest.TestCase):
    def test_synthetic_grouped_ocr_receipt(self):
        # Invented grouped OCR; Alcampo is a public parser vocabulary entry.
        # No historical receipt text, identifiers, or private fixture is used.
        lines = ReceiptLines(
            [
                'ALCAMPO',
                'FECHA 04/02/2030',
                'ARROZ SINTETICO 2,00',
                'PAN SINTETICO 3,00',
                'TOTAL 5,00',
                'EFECTIVO 10,00',
                'CAMBIO 5,00',
            ],
            logo_candidates=['ALCAMPO'],
        )
        receipt = parse_receipt(lines)
        expected_fields = {
            'merchant': 'Alcampo',
            'category': 'groceries',
            'date': '2030-02-04',
            'total': 5.0,
        }
        for field, expected in expected_fields.items():
            with self.subTest(field=field):
                self.assertEqual(getattr(receipt, field), expected)
