"""Bounded ASGI ingress before parsing; no raw proxy-header trust or body logging."""
from tempfile import SpooledTemporaryFile
from fastapi import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.concurrency import run_in_threadpool


class IngressLimits:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http' or scope['method'] not in ('POST', 'PUT', 'PATCH'):
            return await self.app(scope, receive, send)
        request = Request(scope)
        path = scope['path']
        multipart = path in ('/receipts/analyze', '/receipts/prepare', '/receipts/prepare-ocr')
        limit = 21*1024*1024 if multipart else 64*1024
        content_type = request.headers.get('content-type', '').split(';', 1)[0].strip().lower()
        # Logout's established no-body contract remains valid.
        empty_logout = path == '/auth/logout' and not content_type
        expected = 'multipart/form-data' if multipart else 'application/json'
        if content_type != expected and not empty_logout:
            return await JSONResponse({'detail': 'Unsupported media type'}, 415)(scope, receive, send)
        length = request.headers.get('content-length')
        if length is not None:
            try:
                length = int(length)
                if length < 0: raise ValueError()
            except ValueError:
                return await JSONResponse({'detail': 'Invalid request length'}, 400)(scope, receive, send)
            if length > limit:
                return await JSONResponse({'detail': 'Request body too large'}, 413)(scope, receive, send)
        if path.startswith('/auth/') and path != '/auth/logout':
            from api_auth import admit_public_auth
            try:
                await run_in_threadpool(admit_public_auth, request)
            except HTTPException as exc:
                return await JSONResponse({'detail': exc.detail}, exc.status_code, headers=exc.headers)(scope, receive, send)
        # Bound actual chunked bytes too. Spool uploads instead of accumulating in RAM.
        with SpooledTemporaryFile(max_size=64*1024) as body:
            size = 0
            while True:
                message = await receive()
                if message['type'] == 'http.disconnect': return
                chunk = message.get('body', b'')
                size += len(chunk)
                if size > limit:
                    return await JSONResponse({'detail': 'Request body too large'}, 413)(scope, receive, send)
                body.write(chunk)
                if not message.get('more_body', False): break
            body.seek(0)
            async def bounded_receive():
                chunk = body.read(64*1024)
                return {'type': 'http.request', 'body': chunk, 'more_body': body.tell() < size}
            await self.app(scope, bounded_receive, send)
