import unittest

from receipt_parser import parse_receipt


class DateCandidateScoringTests(unittest.TestCase):
    def test_expiry_labels_with_split_layout(self):
        for label in ('caducar', 'caduca', 'caducidad', 'vencimiento', 'vence',
                      'válido hasta', 'valido hasta', 'Promocion valida hasta',
                      'Puntos fidelidad validos hasta'):
            for split in (False, True):
                with self.subTest(label=label, split=split):
                    expiry = [label, '15/04/2028'] if split else [label + ' 15/04/2028']
                    lines = ['SHOP', *expiry, 'TOTAL 8,20',
                             '18:42 CAJA 03 TICKET 456', '08/11/26 CIF B12345678']
                    self.assertEqual(parse_receipt(lines).date, '2026-11-08')

    def test_two_dates_in_one_line_have_separate_context(self):
        for line in ('Caduca 15/04/2028 Fecha 08/11/26 18:42',
                     'Fecha 08/11/26 18:42 Caduca 15/04/2028'):
            with self.subTest(line=line):
                self.assertEqual(parse_receipt(['SHOP', line]).date, '2026-11-08')

    def test_invalid_candidate_does_not_hide_valid_date_on_same_line(self):
        self.assertEqual(parse_receipt(['SHOP', '31/02/2026 Fecha 08/11/26 18:42']).date,
                         '2026-11-08')

    def test_future_transaction_is_allowed(self):
        self.assertEqual(parse_receipt(['SHOP', 'Fecha 08/11/2035 18:42']).date, '2035-11-08')

    def test_loyalty_without_expiry_does_not_disqualify_transaction(self):
        self.assertEqual(parse_receipt(['SHOP', '01/10/26', 'TOTAL 8,20',
                                       'Tarjeta fidelidad', '08/11/26 18:42']).date,
                         '2026-11-08')
