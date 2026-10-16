import unittest

from ocr_layout import ReceiptLines
from receipt_parser import parse_receipt


class ReceiptCandidateContextTests(unittest.TestCase):
    def test_expiry_context_loses_to_transaction_date_and_time(self):
        for label in ('Saldo a caducar', 'Caduca', 'Vencimiento'):
            for separate in (False, True):
                with self.subTest(label=label, separate=separate):
                    expiry = [label, '15/04/2028'] if separate else [label + ' 15/04/2028']
                    lines = ['TIENDA LUNA', *expiry, 'TOTAL 23,40',
                             '08/11/26 18:42 CAJA 03 TICKET 456']
                    self.assertEqual(parse_receipt(lines).date, '2026-11-08')

    def test_transaction_date_uses_time_on_neighboring_line(self):
        lines = ['TIENDA LUNA', 'Caduca 12/05/2029', 'TOTAL 23,40',
                 '18:42 CAJA 03 TICKET 456', '08/11/26 CIF B12345678']
        self.assertEqual(parse_receipt(lines).date, '2026-11-08')

    def test_tot_is_a_monetary_total_label(self):
        for amount, expected in [('107,51', 107.51), ('23,40', 23.40), ('8.75', 8.75)]:
            with self.subTest(amount=amount):
                self.assertEqual(parse_receipt(['TIENDA LUNA', 'TOT ' + amount]).total, expected)

    def test_savings_next_to_article_count_are_not_total(self):
        lines = ['TIENDA LUNA', 'NUM TOTAL ART 12',
                 'En esta compra has ahorrado 3,20', 'TOTAL A PAGAR 23,40']
        self.assertEqual(parse_receipt(lines).total, 23.40)

    def test_savings_without_purchase_total_are_not_used(self):
        lines = ['TIENDA LUNA', 'NUM TOTAL ART 12', 'En esta compra has ahorrado 3,20']
        self.assertEqual(parse_receipt(lines).total, 0.0)

    def test_cash_and_change_do_not_override_purchase_total(self):
        lines = ['TIENDA LUNA', 'TOTAL 23,40', 'EFECTIVO 30,00', 'CAMBIO 6,60']
        self.assertEqual(parse_receipt(lines).total, 23.40)

    def test_payment_amount_is_not_borrowed_by_article_count(self):
        for payment in ('EFECTIVO 30,00', 'CAMBIO 6,60'):
            with self.subTest(payment=payment):
                lines = ['TIENDA LUNA', 'NUM TOTAL ART 12', payment]
                self.assertEqual(parse_receipt(lines).total, 0.0)

    def test_product_logo_loses_to_fiscal_merchant(self):
        for product in ('LECHE', 'GALLETAS'):
            for fiscal in ('MERCADO LUNA SL CIF B12345678 TLF 912345678',
                           'MERCADO LUNA SL NIF B12345678 TEL 912345678'):
                with self.subTest(product=product, fiscal=fiscal):
                    lines = ReceiptLines([
                        'DESCRIPCION PRECIO', product + ' 1L', 'PAN 1,20',
                        'TOTAL 23,40', '08/11/26 18:42 CAJA 03', fiscal,
                    ], logo_candidates=[product])
                    self.assertEqual(parse_receipt(lines).merchant, 'MERCADO LUNA SL')
