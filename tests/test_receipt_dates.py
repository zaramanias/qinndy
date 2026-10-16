import unittest
from receipt_parser import parse_receipt


class ReceiptDateTests(unittest.TestCase):
    def test_invalid_date_above_valid_date(self):
        for invalid, valid in [
            ("31/02/2026", "20/09/2026"),
            ("31/feb/26", "20/sep/26"),
            ("2026-02-31", "2026-09-20"),
            ("31-02-2026", "20-09-2026"),
            ("31/02/26", "20/09/26"),
        ]:
            with self.subTest(invalid=invalid):
                self.assertEqual(parse_receipt(["LIDL", invalid, valid, "TOTAL 5,00"]).date,
                                 "2026-09-20")

    def test_leap_year(self):
        self.assertEqual(parse_receipt(["LIDL", "29/02/2024", "TOTAL 5,00"]).date,
                         "2024-02-29")

    def test_non_leap_year(self):
        self.assertIsNone(parse_receipt(["LIDL", "29/02/2026", "TOTAL 5,00"]).date)

    def test_fallback_after_invalid_date(self):
        lines = ["LIDL", "29/02/2026", "TOTAL 5,00"]
        self.assertEqual(parse_receipt(lines, fallback_date="2026-09-20").date, "2026-09-20")
        self.assertIsNone(parse_receipt(lines, fallback_date="2026-02-29").date)

    def test_rossmann_skips_invalid_footer_date(self):
        self.assertEqual(parse_receipt(["ROSSMANN", "20/09/2026", "TOTAL 5,00",
                                       "31/02/2026"]).date, "2026-09-20")


class TextMonthOCRDateTests(unittest.TestCase):
    def test_confirmed_ocr_month_token(self):
        for text, expected in [
            ('9 0010036 05557107 24/ju1/25 18:58 010300 00', '2025-07-24'),
            ('3 0010036 01663693 27/ju1/25 16:06 010100 00', '2025-07-27'),
            ('9 0010008 02979243 30/ju1/25 14:51 010412 00', '2025-07-30'),
            ('24/JU1/2025', '2025-07-24'),
            ('24/Ju1/25', '2025-07-24'),
            ('24 JUL 25', '2025-07-24'),
            ('24 jul 2025', '2025-07-24'),
            ('24/júl/25', '2025-07-24'),
            ('24/ene/25', '2025-01-24'),
        ]:
            with self.subTest(text=text):
                self.assertEqual(parse_receipt(['SHOP', text]).date, expected)

    def test_malformed_dates_fail_closed(self):
        for text in ('32/ju1/25', '00/ju1/25', '31/feb/25', '24/13/25',
                     '24/xyz/25', '24/ju1x/25', '24/xju1/25',
                     '124/ju1/25', '24/ju1/250', '24/ju1/25x',
                     'x24/ju1/25', '24/ju1/19', '24/ju1/40',
                     '24/ju1/2040', '24/ju1/', '24/ju1/2'):
            with self.subTest(text=text):
                self.assertIsNone(parse_receipt(['SHOP', text]).date)

    def test_numeric_formats_and_year_policy(self):
        for text in ('24/07/25', '24-07-2025', '2025-07-24'):
            with self.subTest(text=text):
                self.assertEqual(parse_receipt(['SHOP', text]).date, '2025-07-24')
        for year in ('20', '2020', '39', '2039'):
            with self.subTest(year=year):
                self.assertEqual(parse_receipt(['SHOP', '24/ju1/' + year]).date,
                                 ('20' + year if len(year) == 2 else year) + '-07-24')
