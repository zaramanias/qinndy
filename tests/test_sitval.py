import unittest
from receipt_parser import parse_receipt
from merchant_search import classify_results


class SitvalTests(unittest.TestCase):
    def test_background_document_does_not_override_merchant(self):
        lines=['(D.4) D.3 D.2 D.1 C.4', 'Marca', 'Domicilio Nombre', 'M RCM-FNMT',
               'Número de matrícula', 'Servicio a que se destina Denominación comercial',
               'S.2 Número de plazas ae pie SITVAL', 'Societat Valenciana',
               "d'Inspecció Teonica de Vehicles", 'FACTURA SIMPLIFICADA',
               'FECHA 10/09/2026 14:25', 'INSPECCION TECNICA 25,05 Eur', 'TOTAL 41,47 Eur']
        receipt = parse_receipt(lines)
        self.assertEqual(receipt.merchant, 'SITVAL')
        self.assertEqual(receipt.category, 'transport')
        self.assertEqual(receipt.total, 41.47)
        self.assertEqual(receipt.date, '2026-09-10')

    def test_search_understands_vehicle_inspection(self):
        results=[{'title':'SITVAL ITV', 'description':'Inspección técnica de vehículos', 'url':url}
                 for url in ['https://sitval.example/','https://government.example/sitval']]
        self.assertEqual(classify_results('SITVAL',results)['category'],'transport')
