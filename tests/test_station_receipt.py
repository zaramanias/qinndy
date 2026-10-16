import unittest
from ocr_layout import ReceiptLines
from receipt_parser import parse_receipt
from receipt_context import detect_receipt_context


class StationReceiptTests(unittest.TestCase):
    def test_real_grouped_lines(self):
        lines = ReceiptLines([
            'E.S. SHELL SERRERIA', 'C/SERRERIA 19 (ESQ RIO JALON)',
            'C.P:46022 VALENCIA', 'TELF. 689.381.932 FAX 963.309.434',
            'N.I.F. A-80393812', 'EXPLOTACION ESTACION DE SERVICIO S.A.',
            'CODIGO ESTACION: 10058510', 'FACTURA SIMPLIFICADA',
            'FACTURA SIMPLIFICADA: 432103139735', 'ARTÍCULO IVA IMPORTE',
            '*FSave SP95 € 20.00', '(SURT 2; 11,65 L * € 1.717/L)', '+',
            'TOTAL 20.00', 'Efectivo € 20.00', 'Cod. TVA % Neto Importe',
            '3 21.00 € 16.53 € 3.47', 'Código de autorízación: AU26100000098376',
            'Cód, transacción: 2026100000102578', 'LOS ARTÍCULOS COMENZADOS POR ** SON',
            'VENDIDOS POR CUENTA DE TERCEROS', '01-10-2026 16:07:01 4321 ADRI 5750110364',
            '11-003922-52579113 9790', 'Hasta5/4/26PromoV1ve1Experlenclaferrari',
            'Utiliza stempre la APP Mi Energia DISA y',
            'disfruta de todas sus ventajas y benef1', 'cios al repostar en nuestras Estaciones.',
        ], ['EXPLOTACION ESTACION DE SERVICIO S.A.'])
        context = detect_receipt_context(lines)
        result = parse_receipt(lines, context=context)
        for field, expected in dict(merchant='E.S. SHELL SERRERIA', category='transport',
                                    date='2026-10-01', total=20.0).items():
            with self.subTest(field=field):
                self.assertEqual(getattr(result, field), expected)

    def test_trade_name_competes_without_geometric_logo(self):
        for tax in ('NIF A80393812', 'N.I.F. A-80393812', 'CIF B12345678',
                    'C.I.F. B 12345678', 'N . I . F . : A - 80393812'):
            with self.subTest(tax=tax):
                lines = ReceiptLines(['LUNA AZUL', 'Calle Mayor 12', tax,
                                      'OPERADORA S.A.', 'DESCRIPCION PRECIO', 'TOTAL 20,00'],
                                     ['OPERADORA S.A.'])
                self.assertEqual(parse_receipt(lines).merchant, 'LUNA AZUL')

    def test_dotted_tax_id_supports_fiscal_candidate(self):
        for tax in ('N.I.F. A-80393812', 'C.I.F. B 12345678'):
            with self.subTest(tax=tax):
                lines = ReceiptLines(['DESCRIPCION PRECIO', 'LECHE 1L', 'TOTAL 20,00',
                                      'MERCADO LUNA SL ' + tax + ' TLF 912345678'], ['LECHE'])
                self.assertEqual(parse_receipt(lines).merchant, 'MERCADO LUNA SL')

    def test_service_lines_do_not_become_trade_name(self):
        lines = ReceiptLines(['TELF. 912.345.678', 'C.P:28029 MADRID', 'N.I.F. A-80393812',
                              'OPERADORA S.A.', 'TOTAL 20,00'], ['OPERADORA S.A.'])
        self.assertEqual(parse_receipt(lines).merchant, 'OPERADORA S.A.')

    def test_full_station_phrase_inside_legal_name(self):
        from category_rules import match_categories
        for name in ('EXPLOTACION ESTACION DE SERVICIO S.A.',
                     'OPERADORA ESTACIÓN DE SERVICIO SL'):
            with self.subTest(name=name):
                self.assertEqual(match_categories(name, language=None), {'transport'})
                self.assertEqual(match_categories(name, language='es'), {'transport'})
