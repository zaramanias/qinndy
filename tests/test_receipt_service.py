import unittest
from unittest.mock import patch

from receipt_models import ReceiptContext, ReceiptResult
from receipt_service import analyze_receipt, NoReceiptTextError, ReceiptParseError


class ReceiptServiceTests(unittest.TestCase):
    @patch('receipt_service.lookup_merchant', side_effect=AssertionError('Search must not run'))
    @patch('receipt_service.recognize_receipt')
    def test_nike_category_without_search(self, ocr, lookup):
        for merchant in ('NIKE', 'Nike', 'nike'):
            with self.subTest(merchant=merchant):
                ocr.return_value = [merchant, '20/09/2026', 'TOTAL 12,50']
                result = analyze_receipt('/saved/nike.jpg')
                self.assertEqual(result.receipt.category, 'clothing')
                self.assertEqual(result.receipt.merchant, "NIKE")
                self.assertIsNone(result.merchant_lookup_status)
        lookup.assert_not_called()

    @patch('receipt_service.lookup_merchant')
    @patch('receipt_service.recognize_receipt')
    def test_known_merchant_needs_no_lookup(self, ocr, lookup):
        ocr.return_value = ['Mercadona', '20/09/2026', 'TOTAL 12,50']
        result = analyze_receipt('/saved/receipt.jpg')
        ocr.assert_called_once_with('/saved/receipt.jpg')
        lookup.assert_not_called()
        self.assertEqual(result.receipt, ReceiptResult('Mercadona', 'groceries', 12.5, '2026-09-20'))
        self.assertIsNone(result.merchant_lookup_status)
        self.assertEqual(result.merchant_sources, ())

    @patch('receipt_service.lookup_merchant')
    @patch(
        'receipt_service.recognize_receipt',
        return_value=['Mercadona', '20/09/2026', 'TOTAL 12,50']
    )
    def test_optional_context_preserves_current_behavior(self, ocr, lookup):
        without_context = analyze_receipt('/saved/receipt.jpg')

        context = ReceiptContext(language='es', country='ES')
        with_context = analyze_receipt(
            '/saved/receipt.jpg',
            context=context,
        )

        lookup.assert_not_called()
        self.assertEqual(with_context.receipt, without_context.receipt)
        self.assertEqual(
            with_context.receipt,
            ReceiptResult('Mercadona', 'groceries', 12.5, '2026-09-20'),
        )


    @patch('receipt_service.lookup_merchant')
    @patch('receipt_service.recognize_receipt')
    def test_unknown_merchant_lookup_metadata(self, ocr, lookup):
        ocr.return_value = ['LUNA AZUL', '20/09/2026', 'TOTAL 12,50']
        for status in ('found', 'ambiguous', 'unavailable', 'not_configured'):
            with self.subTest(status=status):
                lookup.reset_mock()
                category = 'clothing' if status == 'found' else None
                sources = ['https://example.com'] if status == 'found' else []
                lookup.return_value = dict(status=status, category=category, sources=sources)
                result = analyze_receipt('/saved/receipt.jpg')
                lookup.assert_called_once_with('LUNA AZUL', country=None, language=None)
                self.assertEqual(result.receipt.merchant, 'LUNA AZUL')
                self.assertEqual(result.receipt.category, category or 'other')
                self.assertEqual(result.merchant_lookup_status, status)
                self.assertEqual(result.merchant_sources, tuple(sources))

    @patch('receipt_service.parse_receipt')
    @patch('receipt_service.lookup_merchant')
    @patch('receipt_service.recognize_receipt', return_value=[])
    def test_empty_ocr(self, ocr, lookup, parser):
        with self.assertRaises(NoReceiptTextError):
            analyze_receipt('/saved/receipt.jpg')
        parser.assert_not_called()
        lookup.assert_not_called()

    @patch('receipt_service.recognize_receipt', side_effect=OSError('ocr'))
    def test_ocr_error_propagates(self, ocr):
        with self.assertRaises(OSError):
            analyze_receipt('/saved/receipt.jpg')

    @patch('receipt_service.parse_receipt', side_effect=ValueError('parse'))
    @patch('receipt_service.recognize_receipt', return_value=['SHOP'])
    def test_parse_error_preserves_cause(self, ocr, parser):
        with self.assertRaises(ReceiptParseError) as caught:
            analyze_receipt('/saved/receipt.jpg')
        self.assertIsInstance(caught.exception.__cause__, ValueError)


class ReceiptLifecycleTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path
        import db
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name)
        patcher = patch.object(db, 'DB_PATH', str(self.path / 'test.db'))
        patcher.start()
        self.addCleanup(patcher.stop)
        db.init_db()
        db.register_user('Test', 'test-pass', 'service@example.com')
        self.uid = db.authenticate('service@example.com', 'test-pass')['id']

    @patch('receipt_service.recognize_receipt', return_value=['Mercadona', '20/09/2026', 'TOTAL 12,50'])
    @patch('receipt_service.lookup_merchant')
    def test_prepare_confirm_duplicate_and_cancel(self, lookup, ocr):
        import db
        from pathlib import Path
        from receipt_service import prepare_receipt, confirm_receipt, cancel_receipt, DuplicateReceiptFileError
        first = prepare_receipt(self.uid, self.path, b'first', '.jpg')
        ocr.assert_called_once_with(first.path)
        lookup.assert_not_called()
        self.assertTrue(db.get_user_expenses(self.uid).empty)
        with self.assertRaises(DuplicateReceiptFileError):
            prepare_receipt(self.uid, self.path, b'first', '.jpg', [first.file_hash])
        result = confirm_receipt(self.uid, first.filename, first.file_hash, first.analysis.receipt, first.prediction)
        self.assertFalse(result.duplicate_purchase)
        self.assertTrue(db.has_receipt_hash(self.uid, first.file_hash))
        with self.assertRaises(DuplicateReceiptFileError):
            prepare_receipt(self.uid, self.path, b'first', '.jpg')
        cancel_receipt(self.uid, first.path, first.filename)
        self.assertTrue(Path(first.path).exists())
        second = prepare_receipt(self.uid, self.path, b'second', '.jpg')
        result = confirm_receipt(self.uid, second.filename, second.file_hash, second.analysis.receipt, second.prediction, confirm_duplicate=True)
        self.assertTrue(result.duplicate_purchase)
        self.assertEqual(len(db.get_user_expenses(self.uid)), 2)
        third = prepare_receipt(self.uid, self.path, b'third', '.jpg')
        cancel_receipt(self.uid, third.path, third.filename)
        self.assertFalse(Path(third.path).exists())
        self.assertEqual(len(db.get_user_expenses(self.uid)), 2)

    @patch('receipt_service.recognize_receipt', return_value=[])
    def test_failed_analysis_cleans_saved_file(self, ocr):
        from receipt_service import prepare_receipt
        with self.assertRaises(NoReceiptTextError):
            prepare_receipt(self.uid, self.path, b'empty', '.jpg')
        self.assertEqual(list(self.path.glob('*.jpg')), [])


    @patch('receipt_service.recognize_receipt', return_value=['Mercadona', '20/09/2026', 'TOTAL 12,50'])
    def test_feedback_unchanged_corrected_cancel_and_manual(self, ocr):
        import db
        from contextlib import closing
        from receipt_service import prepare_receipt, confirm_receipt, cancel_receipt
        first = prepare_receipt(self.uid, self.path, b'unchanged', '.jpg')
        confirm_receipt(self.uid, first.filename, first.file_hash, first.analysis.receipt, first.prediction)
        second = prepare_receipt(self.uid, self.path, b'corrected', '.jpg')
        second.analysis.receipt.merchant = 'Corrected'
        second.analysis.receipt.category = 'sports'
        second.analysis.receipt.total = 25.0
        second.analysis.receipt.date = '2026-09-21'
        self.assertEqual(second.prediction.merchant, 'Mercadona')
        confirm_receipt(self.uid, second.filename, second.file_hash, second.analysis.receipt, second.prediction)
        third = prepare_receipt(self.uid, self.path, b'cancel', '.jpg')
        cancel_receipt(self.uid, third.path, third.filename)
        db.add_expense(self.uid, '2026-09-22', 'Manual', 'sports', 5, 'manual')
        with closing(db.get_connection()) as conn:
            rows = conn.execute('SELECT * FROM expense_feedback ORDER BY id').fetchall()
            self.assertEqual(len(rows), 2)
            for field, value in [('merchant', 'Mercadona'), ('category', 'groceries'), ('total', 12.5), ('date', '2026-09-20')]:
                self.assertEqual(rows[0]['predicted_' + field], value)
                self.assertEqual(rows[0]['final_' + field], value)
                self.assertEqual(rows[1]['predicted_' + field], value)
            for field, value in [('merchant', 'Corrected'), ('category', 'sports'), ('total', 25.0), ('date', '2026-09-21')]:
                self.assertEqual(rows[1]['final_' + field], value)
            for row, prepared in zip(rows, [first, second]):
                expense = conn.execute('SELECT * FROM expenses WHERE id=?', (row['expense_id'],)).fetchone()
                self.assertEqual(expense['file_hash'], prepared.file_hash)
                self.assertEqual(row['user_id'], self.uid)
                self.assertIsNotNone(row['created_at'])


class ReceiptLanguageIntegrationTests(unittest.TestCase):
    def analyze(self, merchant, context=None, spanish=True, online_category=None, country_evidence=False):
        from receipt_parser import parse_receipt
        lines = [merchant, 'TOTAL 10.00']
        if spanish:
            lines += ['Fecha: 21/09/2026', 'Efectivo 20.00', 'Cambio 10.00', 'Gracias']
        if country_evidence:
            lines += ['Country: Spain']
        with patch('receipt_service.recognize_receipt', return_value=lines), \
             patch('receipt_service.merchant_memory.lookup_rule', return_value=None), \
             patch('receipt_service.lookup_merchant', return_value={
                 'category': online_category, 'sources': [], 'status': 'ambiguous'}) as lookup, \
             patch('receipt_service.parse_receipt', wraps=parse_receipt) as parser:
            result = analyze_receipt('/saved/language.jpg', context=context)
        lookup.assert_called_once_with(merchant, country=result.context.country,
                                       language=result.context.language)
        self.assertIs(result.context, parser.call_args.kwargs['context'])
        return result.receipt, result.context

    def test_spanish_selects_spanish_and_common_rules(self):
        for merchant, category in [('Confecciones Azul', 'clothing'), ('Parking Azul', 'transport')]:
            with self.subTest(merchant=merchant):
                receipt, context = self.analyze(merchant)
                self.assertEqual(context, ReceiptContext('es', None))
                self.assertEqual(receipt.category, category)
                self.assertEqual(receipt.merchant, merchant)

    def test_spanish_excludes_english_only_signal(self):
        receipt, context = self.analyze('Bookshop Azul')
        self.assertEqual(context.language, 'es')
        self.assertEqual(receipt.category, 'other')

    def test_unknown_language_keeps_all_rules(self):
        receipt, context = self.analyze('Bookshop Azul', spanish=False)
        self.assertEqual(context, ReceiptContext())
        self.assertEqual(receipt.category, 'books')

    def test_explicit_language_overrides_detection_and_keeps_country(self):
        original = ReceiptContext('en', 'ES')
        receipt, context = self.analyze('Bookshop Azul', context=original)
        self.assertEqual(context, ReceiptContext('en', 'ES'))
        self.assertEqual(original, ReceiptContext('en', 'ES'))
        self.assertEqual(receipt.category, 'books')

    def test_missing_explicit_language_uses_detection_keeps_country(self):
        original = ReceiptContext(None, 'GB')
        receipt, context = self.analyze('Confecciones Azul', context=original)
        self.assertEqual(context, ReceiptContext('es', 'GB'))
        self.assertEqual(original, ReceiptContext(None, 'GB'))
        self.assertEqual(receipt.category, 'clothing')

    def test_lookup_result_not_restricted_by_receipt_language(self):
        receipt, context = self.analyze('Bookshop Azul', online_category='books')
        self.assertEqual(context.language, 'es')
        self.assertEqual(receipt.category, 'books')

    def test_detected_country_is_returned_without_explicit_context(self):
        _, context = self.analyze('Confecciones Azul', country_evidence=True)
        self.assertEqual(context, ReceiptContext('es', 'ES'))

    def test_explicit_language_keeps_detected_country(self):
        explicit = ReceiptContext(language='en')
        _, context = self.analyze('Bookshop Azul', context=explicit, country_evidence=True)
        self.assertEqual(context, ReceiptContext('en', 'ES'))
        self.assertEqual(explicit, ReceiptContext('en', None))

    def test_explicit_country_overrides_detected_country(self):
        explicit = ReceiptContext(country='US')
        _, context = self.analyze('Confecciones Azul', context=explicit, country_evidence=True)
        self.assertEqual(context, ReceiptContext('es', 'US'))
        self.assertEqual(explicit, ReceiptContext(None, 'US'))

    def test_empty_explicit_context_uses_both_detected_fields(self):
        _, context = self.analyze('Confecciones Azul', context=ReceiptContext(), country_evidence=True)
        self.assertEqual(context, ReceiptContext('es', 'ES'))
