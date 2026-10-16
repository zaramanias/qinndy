"""Offline checks of Uvicorn's explicit loopback-only proxy trust boundary.

No public server is started. The real Tunnel's route/listener must still be
verified at deployment; these tests do not assert its current configuration.
"""
import unittest
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware


class ProxyBoundaryTests(unittest.IsolatedAsyncioTestCase):
    async def resolve(self, peer, headers):
        captured = {}
        async def app(scope, receive, send):
            captured.update(scope)
        middleware = ProxyHeadersMiddleware(app, trusted_hosts=['127.0.0.1', '::1'])
        await middleware({'type': 'http', 'scheme': 'http', 'client': (peer, 1234),
                          'headers': [(name.encode(), value.encode()) for name, value in headers]}, None, None)
        return captured

    async def test_direct_client_cannot_spoof_ip_or_scheme(self):
        scope = await self.resolve('198.51.100.10', [
            ('cf-connecting-ip', '203.0.113.50'), ('x-forwarded-for', '203.0.113.51'),
            ('x-forwarded-proto', 'https')])
        self.assertEqual(scope['client'][0], '198.51.100.10')
        self.assertEqual(scope['scheme'], 'http')

    async def test_trusted_tunnel_forwarded_chain_uses_last_untrusted_address(self):
        for peer in ('127.0.0.1', '::1'):
            scope = await self.resolve(peer, [('x-forwarded-for', '203.0.113.99, 198.51.100.10'),
                                             ('x-forwarded-proto', 'https')])
            self.assertEqual(scope['client'][0], '198.51.100.10')
            self.assertEqual(scope['scheme'], 'https')

    async def test_cf_header_alone_never_enables_trust(self):
        for peer in ('198.51.100.10', '127.0.0.1'):
            scope = await self.resolve(peer, [('cf-connecting-ip', '203.0.113.99')])
            self.assertEqual(scope['client'][0], peer)

    async def test_duplicate_forwarded_headers_keep_chain_order(self):
        scope = await self.resolve('127.0.0.1', [('x-forwarded-for', '203.0.113.99'),
                                                ('x-forwarded-for', '198.51.100.10')])
        self.assertEqual(scope['client'][0], '198.51.100.10')
