import unittest
from receipt_parser import parse_receipt


class TotalCandidateTests(unittest.TestCase):
    def test_non_purchase_contexts_are_excluded(self):
        for label in ('TOTAL ahorrado', 'TOTAL ahorrada', 'TOTAL ahorro',
                      'TOTAL saldo descontado', 'TOTAL descuento', 'TOTAL acumulado',
                      'TOTAL fidelidad', 'TOTAL loyalty', 'TOTAL cambio',
                      'TOTAL EFECTIVO', 'TOTAL TARJETA', 'TOTAL VISA'):
            with self.subTest(label=label):
                self.assertEqual(parse_receipt(['SHOP', label + ' 4,20']).total, 0)
                self.assertEqual(parse_receipt(['SHOP', 'TOT 23,40', label + ' 4,20']).total, 23.4)

    def test_article_counts_do_not_borrow_money(self):
        for label in ('NUM TOTAL ART 12', 'TOTAL ART 12', 'TOTAL ARTICULOS 12',
                      'TOTAL PRODUCTOS 12', 'TOTAL UNIDADES 12'):
            with self.subTest(label=label):
                self.assertEqual(parse_receipt(['SHOP', label, '3,20']).total, 0)

    def test_tot_requires_money_and_word_boundary(self):
        for line in ('TOT 12', 'TOT', 'TOT 108,', 'TOTALIZADOR 23,40'):
            with self.subTest(line=line):
                self.assertEqual(parse_receipt(['SHOP', line, '3,20']).total, 0)

    def test_explicit_total_wins_over_payment_and_savings(self):
        for merchant in ('SHOP', 'Primaprix', "McDonald's"):
            with self.subTest(merchant=merchant):
                lines = [merchant, 'EFECTIVO 30,00', 'CAMBIO 6,60',
                         'TOT 23,40', 'En esta compra has ahorrado 3,20']
                self.assertEqual(parse_receipt(lines).total, 23.4)

    def test_payment_arithmetic_alone_does_not_create_total(self):
        self.assertEqual(parse_receipt(['SHOP', 'EFECTIVO 30,00', 'CAMBIO 6,60']).total, 0)

    def test_detached_payment_and_loyalty_amounts_are_excluded(self):
        for label in ('EFECTIVO', 'TARJETA', 'SALDO FIDELIDAD', 'CAMBIO'):
            with self.subTest(label=label):
                self.assertEqual(parse_receipt(['SHOP', 'TOTAL', label, '30,00 EUR']).total, 0)

    def test_existing_total_variants_and_tax_inclusive_total(self):
        for label in ('TOTAL', 'TOTAL A PAGAR', 'A PAGAR', 'IMPORTE TOTAL',
                      'TOTAL FACTURA', 'TOTAL (IVA incluido)'):
            with self.subTest(label=label):
                self.assertEqual(parse_receipt(['SHOP', label + ' 23,40']).total, 23.4)
        self.assertEqual(parse_receipt(['SHOP', 'TOTAL', '23,40']).total, 23.4)
