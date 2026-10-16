import json
import unittest

from api_models import ReceiptAnalysisResponse, to_receipt_analysis_response
from receipt_models import ReceiptContext, ReceiptResult
from receipt_service import ReceiptAnalysis


class ApiModelsTests(unittest.TestCase):
    def test_analysis_conversion_and_json_contract(self):
        analysis = ReceiptAnalysis(
            receipt=ReceiptResult('Example Shop', 'clothing', 12.5, '2026-09-21'),
            context=ReceiptContext('es', 'ES'),
            merchant_lookup_status='found',
            merchant_sources=('https://one.example', 'https://two.example'),
        )
        response = to_receipt_analysis_response(analysis)
        self.assertIsInstance(response, ReceiptAnalysisResponse)
        self.assertIsInstance(response.merchant_sources, list)
        self.assertEqual(json.loads(response.model_dump_json()), {
            'receipt': {'merchant': 'Example Shop', 'category': 'clothing',
                        'total': 12.5, 'date': '2026-09-21'},
            'context': {'language': 'es', 'country': 'ES'},
            'merchant_lookup_status': 'found',
            'merchant_sources': ['https://one.example', 'https://two.example'],
        })
        response.merchant_sources.append('https://three.example')
        response.receipt.merchant = 'Changed response'
        self.assertEqual(analysis.merchant_sources, ('https://one.example', 'https://two.example'))
        self.assertEqual(analysis.receipt.merchant, 'Example Shop')

    def test_none_values_are_preserved(self):
        analysis = ReceiptAnalysis(
            receipt=ReceiptResult('Example Shop', 'other', 0.0, None),
            context=ReceiptContext(), merchant_lookup_status=None, merchant_sources=(),
        )
        response = to_receipt_analysis_response(analysis)
        self.assertEqual(json.loads(response.model_dump_json()), {
            'receipt': {'merchant': 'Example Shop', 'category': 'other',
                        'total': 0.0, 'date': None},
            'context': {'language': None, 'country': None},
            'merchant_lookup_status': None,
            'merchant_sources': [],
        })
