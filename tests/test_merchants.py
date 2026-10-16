import unittest
from receipt_parser import parse_receipt

class MerchantTests(unittest.TestCase):
    def merchant(self, lines):
        receipt = parse_receipt(lines + ['11/09/2026', 'TOTAL 12,50'])
        return (receipt.merchant, receipt.category)

    def test_mall_name_has_lower_priority(self):
        for mall in ('CENTRO COMERCIAL EL SALER', 'VALENCIA SHOPPING CENTER'):
            with self.subTest(mall=mall):
                receipt = parse_receipt([mall, 'CSA Modes SLU', 'TOTAL 12,50'])
                self.assertEqual(receipt.merchant, 'CSA Modes SLU')

    def test_mall_name_remains_valid_without_alternative(self):
        receipt = parse_receipt(['VALENCIA SHOPPING CENTER', 'CIF B12345678',
                                 'Calle Mayor 10', 'TOTAL 12,50'])
        self.assertEqual(receipt.merchant, 'VALENCIA SHOPPING CENTER')

    def test_unknown_uppercase_name(self):
        self.assertEqual(self.merchant(['BIENVENIDOS', 'SUPERMERCADO AURORA', 'CIF B12345678']), ('SUPERMERCADO AURORA', 'groceries'))

    def test_city_in_name_and_accent(self):
        self.assertEqual(self.merchant(['CAFÉ VALENCIA', 'Calle Mayor 10']), ('CAFÉ VALENCIA', 'restaurants'))

    def test_subtitle(self):
        self.assertEqual(self.merchant(['LUNA AZUL', 'MODA Y COMPLEMENTOS']), ('LUNA AZUL', 'clothing'))

    def test_products(self):
        self.assertEqual(self.merchant(['AURORAMARKET', 'Calle Cafe 12', 'DESCRIPCION PRECIO', 'LECHE 1,50', 'HUEVOS 2,00']), ('AURORAMARKET', 'groceries'))

    def test_no_evidence(self):
        self.assertEqual(self.merchant(['LUNA AZUL']), ('LUNA AZUL', 'other'))

    def test_known_brand_in_product_not_merchant(self):
        self.assertEqual(self.merchant(['LUNA AZUL', 'DESCRIPCION PRECIO', 'LIDL PRODUCTO 2,00']), ('LUNA AZUL', 'other'))

    def test_known_chain(self):
        self.assertEqual(self.merchant(['Mercadona']), ('Mercadona', 'groceries'))

    def test_no_header(self):
        self.assertEqual(self.merchant(['CIF B12345678', 'Calle Mayor 10']), ('Не найдено', 'other'))

class ExpandedChainsTests(unittest.TestCase):
    def test_new_chains(self):
        for name,category in [('Sephora','beauty'),('Primor','beauty'),('Druni','beauty'),('Douglas','beauty'),('Clarel','beauty'),('Arenal','beauty'),('KIKO Milano','beauty'),('Aldi','groceries'),('Ahorramás','groceries'),('Covirán','groceries'),('DIA','groceries'),('BM Supermercados','groceries'),('Love Shopping Valencia','home'),('NEW STYLE','home'),('BAZAR LUNA','home')]:
            with self.subTest(name=name):
                self.assertEqual(parse_receipt([name,'11/09/2026','TOTAL 12,50']).category,category)

    def test_dia_word_is_not_supermarket(self):
        self.assertEqual(parse_receipt(['CAFÉ DEL DIA','11/09/2026','TOTAL 12,50']).category,'restaurants')
