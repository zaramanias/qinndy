import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock
from urllib.error import URLError
import merchant_search as search
from receipt_parser import parse_receipt


class SearchTests(unittest.TestCase):
    def results(self):
        return [dict(title='LUNA AZUL tienda',description='Tienda de ropa y moda',url='https://'+host+'/luna') for host in ['shop.example','directory.example']]

    def test_classification_requires_matching_name_and_agreement(self):
        self.assertEqual(search.classify_results('LUNA AZUL',self.results())['category'],'clothing')
        self.assertIsNone(search.classify_results('OTHER',self.results())['category'])
        self.assertIsNone(search.classify_results('LUNA AZUL',self.results()[:1])['category'])
        rows=self.results();rows[1]['description']='Restaurante'
        self.assertIsNone(search.classify_results('LUNA AZUL',rows)['category'])

    def test_cache(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(search,'CACHE_PATH',Path(tmp)/'cache.db'), patch.object(search,'api_key',return_value='test-key'), patch.object(search,'urlopen') as request:
            request.return_value.__enter__.return_value.read.return_value=json.dumps({'web':{'results':self.results()}}).encode()
            self.assertEqual(search.lookup_merchant('LUNA AZUL')['status'],'found')
            self.assertEqual(search.lookup_merchant('LUNA AZUL')['status'],'found')
            request.assert_called_once()
            self.assertEqual(request.call_args.kwargs['timeout'],8)

    def test_no_key_and_failure(self):
        with patch.object(search,'api_key',return_value=None), patch.object(search,'urlopen') as request:
            self.assertEqual(search.lookup_merchant('LUNA AZUL')['status'],'not_configured')
            request.assert_not_called()
        with tempfile.TemporaryDirectory() as tmp, patch.object(search,'CACHE_PATH',Path(tmp)/'cache.db'), patch.object(search,'api_key',return_value='test-key'), patch.object(search,'urlopen',side_effect=URLError('offline')):
            self.assertEqual(search.lookup_merchant('LUNA AZUL')['status'],'unavailable')

    def test_parser_uses_only_unknown_name(self):
        lookup=MagicMock(return_value='clothing')
        self.assertEqual(parse_receipt(['LUNA AZUL','11/09/2026','TOTAL 12,50'],merchant_lookup=lookup).category,'clothing')
        lookup.assert_called_once_with('LUNA AZUL')
        lookup.reset_mock()
        parse_receipt(['Mercadona','TOTAL 12,50'],merchant_lookup=lookup)
        lookup.assert_not_called()

    def test_legal_suffix_normalization(self):
        for suffix in ('SL', 'SLU', 'S.L.', 'S.L.U.', 'S. L. U.', 'SA', 'S.A.', 'LTD', 'L.T.D.'):
            with self.subTest(suffix=suffix):
                self.assertEqual(search.normalize_search_name('  C&A   Modas ' + suffix), 'C&A Modas')
        for name in ('C&A Modas', 'Jean-Paul', 'SL Fashion', 'Dr. Martens'):
            self.assertEqual(search.normalize_search_name(name), name)

    def test_legal_name_search_and_reliability(self):
        from urllib.parse import parse_qs, urlsplit
        rows = [dict(title='C&A Modas', description='Tienda de ropa', url='https://' + host)
                for host in ('shop.example', 'directory.example')]
        for company in ('C&A Modas SLU', 'C&A Modas S.L.U.'):
            with self.subTest(company=company), tempfile.TemporaryDirectory() as tmp, patch.object(search, 'CACHE_PATH', Path(tmp)/'cache.db'), patch.object(search, 'api_key', return_value='test-key'), patch.object(search, 'urlopen') as request:
                request.return_value.__enter__.return_value.read.return_value = json.dumps({'web': {'results': rows}}).encode()
                self.assertEqual(search.lookup_merchant(company)['status'], 'found')
                query = parse_qs(urlsplit(request.call_args.args[0].full_url).query)['q'][0]
                self.assertEqual(query, '"C&A Modas" actividad empresa España')
                self.assertEqual(search.lookup_merchant(company)['status'], 'found')
                request.assert_called_once()
        self.assertEqual(search.classify_results('C&A Modas SLU', rows[:1])['status'], 'ambiguous')
        same_host = [dict(row, url='https://shop.example/' + str(i)) for i, row in enumerate(rows)]
        self.assertEqual(search.classify_results('C&A Modas SLU', same_host)['status'], 'ambiguous')
        conflicting = [rows[0], dict(rows[1], description='Restaurante')]
        self.assertEqual(search.classify_results('C&A Modas SLU', conflicting)['status'], 'ambiguous')
        self.assertEqual(search.classify_results('Other SLU', rows)['status'], 'ambiguous')
        self.assertEqual(search.classify_results('C-A Modas SLU', rows)['status'], 'ambiguous')

    def test_spanish_clothing_signals_and_excluded_vehicles(self):
        descriptions = ['comercio al por menor de prendas de vestir',
                        'confecciones en general',
                        'confecciones para señora, caballero y niños']
        def rows(description):
            return [dict(title='C&A Modas SLU', description=description,
                         url='https://' + host) for host in ('one.example', 'two.example')]
        for description in descriptions:
            with self.subTest(description=description):
                result = search.classify_results('C&A Modas', rows(description))
                self.assertEqual(result['category'], 'clothing')
                self.assertEqual(result['status'], 'found')
                self.assertEqual(search.classify_results('C&A Modas', rows(description)[:1])['status'], 'ambiguous')
        excluded = 'Comercio al por menor, excepto de vehículos de motor y motocicletas'
        self.assertIsNone(search.classify_results('C&A Modas', rows(excluded))['category'])
        self.assertEqual(search.classify_results('C&A Modas', rows(excluded + '. Prendas de vestir'))['category'], 'clothing')
        self.assertEqual(search.classify_results('C&A Modas', rows('Venta de vehículos de motor'))['category'], 'transport')
        combined = [rows(description)[0] | {'url': 'https://source' + str(i) + '.example'}
                    for i, description in enumerate(descriptions)]
        self.assertEqual(search.classify_results('C&A Modas', combined)['category'], 'clothing')


    def test_request_locales_and_independent_fallbacks(self):
        from urllib.parse import parse_qs, urlsplit
        cases = [({}, 'ES', 'es'),
                 ({'country': 'ES', 'language': 'es'}, 'ES', 'es'),
                 ({'country': 'US', 'language': 'en'}, 'US', 'en'),
                 ({'country': 'GB', 'language': 'en'}, 'GB', 'en'),
                 ({'country': 'RU', 'language': 'ru'}, 'RU', 'ru'),
                 ({'country': 'XX', 'language': 'xx'}, 'ES', 'es'),
                 ({'country': None, 'language': None}, 'ES', 'es'),
                 ({'country': 'US'}, 'US', 'es'),
                 ({'language': 'en'}, 'ES', 'en'),
                 ({'country': 'XX', 'language': 'ru'}, 'ES', 'ru'),
                 ({'country': 'GB', 'language': 'xx'}, 'GB', 'es')]
        for kwargs, country, language in cases:
            with self.subTest(kwargs=kwargs), tempfile.TemporaryDirectory() as tmp, \
                 patch.object(search, 'CACHE_PATH', Path(tmp)/'cache.db'), \
                 patch.object(search, 'api_key', return_value='test-key'), \
                 patch.object(search, 'urlopen') as request:
                request.return_value.__enter__.return_value.read.return_value = json.dumps({'web': {'results': self.results()}}).encode()
                self.assertEqual(search.lookup_merchant('LUNA AZUL', **kwargs)['category'], 'clothing')
                params = parse_qs(urlsplit(request.call_args.args[0].full_url).query)
                self.assertEqual(params['country'], [country])
                self.assertEqual(params['search_lang'], [language])
                self.assertEqual(params['q'], ['"LUNA AZUL" actividad empresa España'])
                self.assertEqual(params['count'], ['5'])

    def test_cache_uses_effective_locale(self):
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(search, 'CACHE_PATH', Path(tmp)/'cache.db'), \
             patch.object(search, 'api_key', return_value='test-key'), \
             patch.object(search, 'urlopen') as request:
            response = request.return_value.__enter__.return_value
            response.read.return_value = json.dumps({'web': {'results': self.results()}}).encode()
            self.assertEqual(search.lookup_merchant('LUNA AZUL')['category'], 'clothing')
            response.read.return_value = json.dumps({'web': {'results': []}}).encode()
            self.assertIsNone(search.lookup_merchant('LUNA AZUL', country='US', language='en')['category'])
            self.assertEqual(request.call_count, 2)
            self.assertEqual(search.lookup_merchant('LUNA AZUL', country='ES', language='es')['category'], 'clothing')
            self.assertIsNone(search.lookup_merchant('LUNA AZUL', country='US', language='en')['category'])
            self.assertEqual(search.lookup_merchant('LUNA AZUL', country='XX', language='xx')['category'], 'clothing')
            self.assertEqual(request.call_count, 2)
            search.lookup_merchant('LUNA AZUL', country='ES', language='en')
            search.lookup_merchant('LUNA AZUL', country='US', language='es')
            self.assertEqual(request.call_count, 4)
