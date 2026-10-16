import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from receipt_service import analyze_receipt


class OcrDebugTests(unittest.TestCase):
    def test_original_vision_text_survives_grouping_and_parsing_with_one_ocr_call(self):
        def observation(text, x, y):
            candidate = Mock(spec=['string', 'confidence'])
            candidate.string.return_value = text
            candidate.confidence.return_value = .99
            result = Mock()
            result.topCandidates_.return_value = [candidate]
            result.boundingBox.return_value = SimpleNamespace(
                origin=SimpleNamespace(x=x, y=y),
                size=SimpleNamespace(width=.2, height=.02),
            )
            return result

        # Vision order differs from layout order; the amount is a separate block.
        texts = ['  1.234,56  ', 'TOTAL', 'Mercadona', '5/9/2615:25']
        request = Mock()
        request.results.return_value = [
            observation(texts[0], .6, .4), observation(texts[1], .1, .4),
            observation(texts[2], .1, .9), observation(texts[3], .1, .2),
        ]
        handler = Mock()
        handler.performRequests_error_.return_value = (True, None)
        vision = Mock()
        vision.VNRecognizeTextRequest.alloc.return_value.init.return_value = request
        vision.VNImageRequestHandler.alloc.return_value.initWithURL_options_.return_value = handler
        with patch.dict('sys.modules', {'Vision': vision, 'Cocoa': Mock()}), \
             patch.dict('os.environ', {'QINNDY_OCR_ENGINE': 'apple'}), \
             patch('receipt_service.lookup_merchant') as lookup:
            analysis = analyze_receipt('/unused/receipt.jpg')

        handler.performRequests_error_.assert_called_once_with([request], None)
        lookup.assert_not_called()
        self.assertEqual(analysis.raw_ocr, '\n'.join(texts))
        self.assertEqual(analysis.receipt.merchant, 'Mercadona')
        self.assertEqual(analysis.receipt.total, 1234.56)
        self.assertEqual(analysis.receipt.date, '2026-09-05')
