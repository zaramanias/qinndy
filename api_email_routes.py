"""Mobile-friendly HTTPS landing pages owned by the API, not assumed Flutter routes."""
import secrets

from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse, FileResponse
from pathlib import Path
from reset_web_page import render_reset_page
from pydantic import BaseModel, Field

import email_links

router = APIRouter()


class EmailCompletion(BaseModel):
    token: str = Field(min_length=43, max_length=43)
    password: str = Field(min_length=1, max_length=72)
    name: str = Field(default='', max_length=200)


def check_kind(kind):
    if kind not in ('registration', 'reset'):
        raise HTTPException(404, 'Not found')


@router.get('/auth/email/assets/{name}', include_in_schema=False)
def email_brand_asset(name: str):
    if name not in ('qinndy-logo-primary.png', 'qinndy-logo-light.png'):
        raise HTTPException(404, 'Not found')
    return FileResponse(Path(__file__).resolve().parent / 'brand_assets' / name,
                        media_type='image/png', headers={
                            'Cache-Control': 'public, max-age=86400',
                            'X-Content-Type-Options': 'nosniff',
                            'Referrer-Policy': 'no-referrer'})


@router.get('/auth/email/{kind}', response_class=HTMLResponse, include_in_schema=False)
def email_form(kind: str):
    check_kind(kind)
    nonce = secrets.token_urlsafe(24)
    title = 'Confirm email and create account' if kind == 'registration' else 'Reset password'
    name = '<label>Name <input name="name" autocomplete="name" maxlength="200" required></label>' if kind == 'registration' else ''
    confirmation = ('<label>Repeat new password<input name="confirmation" type="password" '
                    'autocomplete="new-password" minlength="6" maxlength="72" required></label>'
                    if kind == 'reset' else '')
    page = '''<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>qinndy</title>
<style nonce="NONCE">body{background:#F4F8F2;color:#23382a;font:16px Arial;margin:0;padding:24px}
main{max-width:440px;margin:32px auto;background:white;border-radius:20px;padding:24px}
h1{color:#327A53}input,button{box-sizing:border-box;width:100%;padding:14px;margin:12px 0;border-radius:10px;border:1px solid #327A53}
button{background:#327A53;color:white;font-size:16px}label{display:block}</style></head><body>
<main><h1>qinndy</h1><p>Spend with clarity.</p><h2>TITLE</h2>
<form>NAME<label>New password (at least 6 characters)<input name="password" type="password" autocomplete="new-password" minlength="6" maxlength="72" required></label>
CONFIRMATION<button type="submit">TITLE</button></form><p id="status" role="status"></p></main>
<script nonce="NONCE">
const token=location.hash.slice(1); history.replaceState(null,'',location.pathname);
const form=document.querySelector('form'), status=document.querySelector('#status');
if(!/^[A-Za-z0-9_-]{43}$/.test(token)){form.hidden=true;status.textContent='Invalid link. Request a new email in the app.';}
form.addEventListener('submit',async event=>{event.preventDefault();const button=form.querySelector('button');button.disabled=true;
try{const fields=new FormData(form);
const password=fields.get('password');
if(Array.from(password).length<6 || new TextEncoder().encode(password).length>72){status.textContent='Password must have at least 6 characters and at most 72 UTF-8 bytes.';return;}
if(fields.has('confirmation') && password!==fields.get('confirmation')){status.textContent='Passwords do not match.';return;}
const response=await fetch(location.pathname,{method:'POST',headers:{'Content-Type':'application/json'},
body:JSON.stringify({token,password:fields.get('password'),name:fields.get('name')||''})});
if(response.ok){form.reset();form.hidden=true;status.textContent='Done! Return to qinndy and sign in.';}
else if(location.pathname==='/auth/email/reset' && response.status===400){form.reset();form.hidden=true;status.textContent='Ссылка уже использована или срок её действия истёк. Запросите новую';}
else{status.textContent='Unable to complete. Check your password or request a new email in the app.';}}
catch(_){status.textContent='Connection failed. Please try again.';}finally{button.disabled=false;}});
</script></body></html>'''.replace('NONCE', nonce).replace('TITLE', title).replace('NAME', name).replace('CONFIRMATION', confirmation)
    if kind == 'reset':
        page = render_reset_page(nonce)
    image_policy = " img-src 'self';" if kind == 'reset' else ''
    return HTMLResponse(page, headers={
        'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer',
        'X-Content-Type-Options': 'nosniff',
        'Content-Security-Policy': f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none';{image_policy}",
    })


@router.post('/auth/email/{kind}', include_in_schema=False)
def complete_email(kind: str, request: EmailCompletion):
    check_kind(kind)
    try:
        link = email_links.resolve_link(kind, request.token)
    except Exception:
        raise HTTPException(503, 'Authentication temporarily unavailable', headers={'Retry-After': '5'}) from None
    if not link:
        raise HTTPException(400, 'Invalid or expired link')
    if kind == 'registration':
        import api_registration_service as service
        try:
            service.verify_registration(link['challenge_id'], '000000', request.name,
                                        request.password, link_token=request.token)
        except (service.RegistrationValidationError, service.RegistrationChallengeError,
                service.RegistrationCodeError, service.RegistrationEmailExistsError):
            raise HTTPException(400, 'Invalid or expired link or invalid account details') from None
        except Exception:
            raise HTTPException(503, 'Authentication temporarily unavailable', headers={'Retry-After': '5'}) from None
    else:
        import api_password_reset_service as service
        try:
            service.verify_password_reset(link['challenge_id'], '000000', request.password,
                                          link_token=request.token)
        except (service.PasswordResetValidationError, service.PasswordResetChallengeError,
                service.PasswordResetCodeError, service.PasswordResetRateLimitError):
            raise HTTPException(400, 'Invalid or expired link or invalid password') from None
        except Exception:
            raise HTTPException(503, 'Authentication temporarily unavailable', headers={'Retry-After': '5'}) from None
    return {'status': 'ok'}
