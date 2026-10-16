import unittest
from ocr_layout import ReceiptLines, find_logo_candidates
from receipt_parser import parse_receipt


class LogoTests(unittest.TestCase):
    def test_logo_over_background(self):
        lines=ReceiptLines(['Marca','Domicilio','SITVAL','FECHA 10/09/2026','TOTAL 41,47'],['SITVAL'])
        receipt = parse_receipt(lines)
        self.assertEqual((receipt.merchant, receipt.category),('SITVAL','transport'))
        for logo, expected in [('MERCADONA', 'Mercadona'), ('LIDL', 'Lidl'), ('CARREFOUR', 'Carrefour')]:
            with self.subTest(logo=logo):
                lines = ReceiptLines(['SITVAL', logo, 'TOTAL 12,50'], [logo])
                self.assertEqual(parse_receipt(lines).merchant, expected)

    def test_unknown_logo_before_known_background(self):
        lines=ReceiptLines(['Mercadona','LUNA AZUL','TOTAL 12,50'],['LUNA AZUL'])
        self.assertEqual(parse_receipt(lines).merchant,'LUNA AZUL')

    def test_fallback_to_normal_header(self):
        self.assertEqual(parse_receipt(ReceiptLines(['SEPHORA','TOTAL 12,50'])).merchant,'Sephora')

    def test_large_invoice_label_and_bottom_text_ignored(self):
        def box(text,y,height):
            return dict(text=text,x=.2,y=y,height=height,width=.4,confidence=.99)
        boxes=[box('FACTURA SIMPLIFICADA',.92,.06),box('SITVAL',.8,.05),
               box('Calle Mayor',.7,.015),box('Fecha',.65,.015),box('Detalle',.6,.015),
               box('GRACIAS POR SU COMPRA',.1,.08)]
        self.assertEqual(find_logo_candidates(boxes),['SITVAL'])
