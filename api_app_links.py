"""Public platform associations; no tokens or authentication data."""
import os
import re
from fastapi import APIRouter
from fastapi.responses import JSONResponse

router = APIRouter()


@router.get('/.well-known/apple-app-site-association', include_in_schema=False)
def apple_association():
    # Matches the existing Xcode team and bundle identifier. Verify signed app prefix.
    return JSONResponse({'applinks': {'apps': [], 'details': [{
        'appID': '9JUHVK6F4K.com.qinndy.mobile',
        'paths': ['/auth/email/reset'],
    }]}}, headers={'Cache-Control': 'public, max-age=300'})


@router.get('/.well-known/assetlinks.json', include_in_schema=False)
def android_association():
    fingerprints = [v.strip().upper() for v in
                    os.getenv('QINNDY_ANDROID_SHA256_CERT_FINGERPRINTS', '').split(',') if v.strip()]
    if not fingerprints or any(not re.fullmatch(r'(?:[0-9A-F]{2}:){31}[0-9A-F]{2}', v)
                               for v in fingerprints):
        # Never publish invented certificates or partially valid associations.
        return JSONResponse([], headers={'Cache-Control': 'no-store'})
    return JSONResponse([{'relation': ['delegate_permission/common.handle_all_urls'],
                          'target': {'namespace': 'android_app',
                                     'package_name': 'com.example.docagent_mobile',
                                     'sha256_cert_fingerprints': fingerprints}}],
                        headers={'Cache-Control': 'public, max-age=300'})
