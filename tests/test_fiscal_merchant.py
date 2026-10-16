import unittest

from ocr_layout import ReceiptLines
from receipt_parser import parse_receipt


class FiscalMerchantTests(unittest.TestCase):
    def test_legal_forms_preserve_original_name(self):
        for legal in ('SA', 'SL', 'S.L.', 'S.A.', 'SLU', 'S.L.U.'):
            with self.subTest(legal=legal):
                name = 'MERCADO LUNA ' + legal
                lines = ReceiptLines(['DESCRIPCION PRECIO', 'LECHE 1L', 'TOTAL 8,20',
                                      name + ' CIF B12345678 TLF 912345678'], ['LECHE'])
                self.assertEqual(parse_receipt(lines).merchant, name)

    def test_detached_fiscal_name_with_address(self):
        lines = ReceiptLines(['DESCRIPCION PRECIO', 'LECHE 1L', 'TOTAL 8,20',
                              '08/11/26 S.A. CIF B12345678 TLF 912345678',
                              'MERCADO LUNA Calle Mayor 12'], ['LECHE'])
        self.assertEqual(parse_receipt(lines).merchant, 'MERCADO LUNA')

    def test_clear_header_logo_remains_stronger_than_legal_operator(self):
        lines = ReceiptLines(['LUNA AZUL', 'DESCRIPCION PRECIO', 'TOTAL 8,20',
                              'OPERADORA SL CIF B12345678 TLF 912345678',
                              'Calle Mayor 12'], ['LUNA AZUL'])
        self.assertEqual(parse_receipt(lines).merchant, 'LUNA AZUL')

    def test_tax_id_alone_does_not_promote_adjacent_product(self):
        lines = ReceiptLines(['DESCRIPCION PRECIO', 'LIDL PRODUCTO',
                              'CIF B12345678', 'TOTAL 8,20'], ['LUNA AZUL'])
        self.assertEqual(parse_receipt(lines).merchant, 'LUNA AZUL')

    def test_brand_in_product_does_not_override_fiscal_name(self):
        lines = ReceiptLines(['DESCRIPCION PRECIO', 'LIDL PRODUCTO 2,00',
                              'TOTAL 8,20', 'MERCADO LUNA SL CIF B12345678 TLF 912345678'])
        self.assertEqual(parse_receipt(lines).merchant, 'MERCADO LUNA SL')
