"""Branded multipart mail; transport and authentication remain independent."""
from html import escape
import ipaddress
import os
from urllib.parse import urlsplit

COPY = {
    'ru': {
        'registration': {
            'subject': 'Добро пожаловать в qinndy',
            'heading': 'Привет! Рады знакомству.',
            'paragraphs': [
                'Твой путь к более понятным финансам начинается здесь.',
                'qinndy поможет сохранять чеки, записывать расходы и видеть, куда уходят деньги — без лишних таблиц и сложных подсчётов.',
                'Остался один маленький шаг — подтверди свой email.',
            ],
            'button': 'Подтвердить email', 'code': 'Код подтверждения',
            'expiry': 'Ссылка и код подтверждения действуют 15 минут.',
            'ignore': 'Если ты не регистрировался в qinndy, просто проигнорируй это письмо.',
        },
        'welcome': {
            'subject': 'Теперь всё готово для работы с qinndy',
            'heading': 'Теперь деньги станут понятнее.',
            'paragraphs': [
                'Добро пожаловать в qinndy!',
                'Мы создали пространство, где твои повседневные расходы превращаются в понятную картину. Без бесконечных таблиц и необходимости помнить каждую покупку.',
                'Начни с малого:',
            ],
            'steps': ['Сфотографируй первый чек.', 'Добавь расход вручную.',
                      'Наблюдай, как складывается твоя финансовая картина.'],
            'highlight': ['Меньше догадок. Больше ясности.', 'Именно для этого существует qinndy.'],
            'signature': ['С заботой о твоём финансовом спокойствии,', 'команда qinndy.'],
        },
        'reset': {
            'subject': 'Восстановление доступа к qinndy',
            'heading': 'Забылся пароль? Бывает.',
            'paragraphs': ['Не переживай, вернуться в qinndy можно за пару минут.',
                           'Нажми кнопку ниже, чтобы установить новый пароль.'],
            'button': 'Восстановить пароль', 'code': 'Код восстановления',
            'expiry': 'Ссылка и код восстановления действуют 15 минут.',
            'ignore': 'Если ты не запрашивал восстановление, просто проигнорируй это письмо. Твой пароль останется прежним.',
        },
        'code_help': 'Этот код также можно ввести в приложении.',
        'code_only': 'Введи код ниже в приложении, чтобы продолжить.',
    },
    'en': {
        'registration': {
            'subject': 'Welcome to qinndy',
            'heading': 'Hi there. It’s lovely to meet you.',
            'paragraphs': [
                'A clearer view of your finances starts here.',
                'With qinndy, you can save receipts, log expenses and see where your money goes — without juggling spreadsheets or doing the maths yourself.',
                'There’s just one small step left: confirm your email.',
            ],
            'button': 'Confirm email', 'code': 'Confirmation code',
            'expiry': 'Your link and confirmation code expire in 15 minutes.',
            'ignore': 'If you didn’t sign up for qinndy, you can simply ignore this email.',
        },
        'welcome': {
            'subject': 'You’re ready to get started with qinndy',
            'heading': 'Let’s make sense of your money.',
            'paragraphs': [
                'Welcome to qinndy!',
                'We’ve built a place where everyday spending adds up to a picture you can understand. No endless spreadsheets, and no need to remember every purchase.',
                'Start with something small:',
            ],
            'steps': ['Snap a photo of your first receipt.', 'Add an expense by hand.',
                      'Watch your financial picture take shape.'],
            'highlight': ['Less guesswork. More clarity.', 'That’s what qinndy is here for.'],
            'signature': ['Here’s to feeling more at ease with your money,', 'the qinndy team.'],
        },
        'reset': {
            'subject': 'Get back into qinndy',
            'heading': 'Forgot your password? It happens.',
            'paragraphs': ['No worries — you’ll be back in qinndy in a couple of minutes.',
                           'Use the button below to set a new password.'],
            'button': 'Reset password', 'code': 'Password reset code',
            'expiry': 'Your reset link and code expire in 15 minutes.',
            'ignore': 'If you didn’t ask to reset your password, you can ignore this email. Your password will stay the same.',
        },
        'code_help': 'You can also enter this code in the app.',
        'code_only': 'Enter the code below in the app to continue.',
    },
    'es': {
        'registration': {
            'subject': 'Te damos la bienvenida a qinndy',
            'heading': '¡Hola! Qué alegría tenerte aquí.',
            'paragraphs': [
                'Entender mejor tus finanzas empieza por aquí.',
                'Con qinndy puedes guardar tus tickets, anotar tus gastos y ver en qué se va tu dinero, sin hojas de cálculo interminables ni cuentas complicadas.',
                'Solo queda un pequeño paso: confirmar tu correo electrónico.',
            ],
            'button': 'Confirmar mi correo', 'code': 'Código de confirmación',
            'expiry': 'El enlace y el código de confirmación caducan en 15 minutos.',
            'ignore': 'Si no te has registrado en qinndy, puedes ignorar este correo.',
        },
        'welcome': {
            'subject': 'Ya está todo listo para empezar con qinndy',
            'heading': 'Tu dinero, un poco más claro.',
            'paragraphs': [
                '¡Te damos la bienvenida a qinndy!',
                'Hemos creado un espacio para que tus gastos del día a día formen una imagen clara de tus finanzas. Sin hojas de cálculo interminables ni tener que acordarte de cada compra.',
                'Empieza con algo sencillo:',
            ],
            'steps': ['Haz una foto de tu primer ticket.', 'Añade un gasto a mano.',
                      'Ve cómo tus finanzas empiezan a cobrar sentido.'],
            'highlight': ['Menos dudas. Más claridad.', 'Para eso está qinndy.'],
            'signature': ['Para que vivas tus finanzas con más tranquilidad,', 'el equipo de qinndy.'],
        },
        'reset': {
            'subject': 'Recupera el acceso a qinndy',
            'heading': '¿Has olvidado la contraseña? Nos pasa a todos.',
            'paragraphs': ['No te preocupes: en un par de minutos podrás volver a qinndy.',
                           'Pulsa el botón de abajo para crear una nueva contraseña.'],
            'button': 'Restablecer contraseña', 'code': 'Código de recuperación',
            'expiry': 'El enlace y el código de recuperación caducan en 15 minutos.',
            'ignore': 'Si no has solicitado recuperar el acceso, puedes ignorar este correo. Tu contraseña seguirá siendo la misma.',
        },
        'code_help': 'También puedes introducir este código en la aplicación.',
        'code_only': 'Introduce el código de abajo en la aplicación para continuar.',
    },
}


def _logo_url(setting):
    """Only an explicitly configured public HTTPS image; never invent hosting."""
    value = os.getenv(setting, '').strip()
    try:
        parsed = urlsplit(value)
        host = (parsed.hostname or '').rstrip('.').lower()
        if (parsed.scheme != 'https' or not host or '.' not in host or parsed.username
                or parsed.password or parsed.fragment or parsed.query or parsed.port not in (None, 443)
                or any(c.isspace() or ord(c) < 32 for c in value)
                or host == 'localhost' or host.endswith(('.localhost', '.local', '.internal', '.test', '.invalid'))):
            return None
        try:
            if not ipaddress.ip_address(host).is_global:
                return None
        except ValueError:
            pass
        return value
    except ValueError:
        return None


def _paragraph(text, *, muted=False):
    color = '#526758' if muted else '#23382a'
    css_class = 'muted' if muted else 'copy'
    return (f'<p class="{css_class}" style="margin:0 0 20px;color:{color};'
            f'font-size:16px;line-height:1.65">{escape(text)}</p>')


def render_email(kind, *, url=None, code=None, language=None):
    language = (language or os.getenv('QINNDY_EMAIL_LANGUAGE', 'en')).lower().replace('_', '-').split('-')[0]
    language = language if language in COPY else 'en'
    locale = COPY[language]
    copy = locale[kind]
    paragraphs = list(copy['paragraphs'])
    if kind == 'reset' and not url:
        # The local Streamlit flow has a code, without a web button.
        paragraphs[-1] = locale['code_only']
    content = ''.join(_paragraph(p) for p in paragraphs)
    plain = ['qinndy — Spend with clarity.', copy['heading'], *paragraphs]
    if kind == 'welcome':
        steps = ''.join(f'<li style="margin:0 0 12px;padding-left:4px">{escape(p)}</li>' for p in copy['steps'])
        content += f'<ol class="copy" style="margin:0 0 28px;padding-left:22px;color:#23382a;line-height:1.65">{steps}</ol>'
        highlight = '<br>'.join(escape(p) for p in copy['highlight'])
        content += ('<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="margin:8px 0 28px">'
                    '<tr><td class="highlight" bgcolor="#EAF3E8" style="padding:24px;border-radius:16px;'
                    f'background-color:#EAF3E8;color:#245C3E;font-size:18px;line-height:1.6;font-weight:bold">{highlight}</td></tr></table>')
        content += _paragraph(copy['signature'][0]) + _paragraph(copy['signature'][1])
        plain += ['\n'.join(f'{i}. {p}' for i, p in enumerate(copy['steps'], 1)), '\n'.join(copy['highlight']), '\n'.join(copy['signature'])]
    else:
        if url:
            safe_url = escape(url, quote=True)
            content += ('<table role="presentation" cellspacing="0" cellpadding="0" style="margin:8px 0 28px"><tr>'
                        '<td class="button-panel" bgcolor="#327A53" style="background-color:#327A53;border-radius:12px;text-align:center">'
                        f'<a class="button" href="{safe_url}" rel="noreferrer" referrerpolicy="no-referrer" style="display:inline-block;padding:16px 24px;'
                        'border:1px solid #327A53;border-radius:12px;background-color:#327A53;color:#ffffff;'
                        f'font-weight:bold;line-height:1.4;text-decoration:none">{escape(copy["button"])}</a></td></tr></table>')
        if code:
            content += ('<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="margin:0 0 20px">'
                        '<tr><td class="highlight" bgcolor="#EAF3E8" style="padding:20px;border-radius:12px;'
                        'background-color:#EAF3E8;color:#245C3E">'
                        f'<p style="margin:0 0 10px;font-size:14px">{escape(copy["code"])}</p>'
                        f'<p style="margin:0;font-size:26px;font-weight:bold;letter-spacing:4px;word-break:break-all">{escape(code)}</p>'
                        '</td></tr></table>')
            content += _paragraph(locale['code_help'], muted=True)
            plain += [copy['code'] + ': ' + code, locale['code_help']]
        content += _paragraph(copy['expiry'], muted=True) + _paragraph(copy['ignore'], muted=True)
        plain += [copy['expiry'], copy['ignore']]
    light_url = _logo_url('QINNDY_EMAIL_LOGO_LIGHT_URL')
    dark_url = _logo_url('QINNDY_EMAIL_LOGO_DARK_URL')
    logo = ''
    for variant, image_url in (('light', light_url), ('dark', dark_url)):
        if not image_url:
            continue
        # Original transparent PNGs sit directly on the card, without a backing.
        # Unsupported media queries leave only the light variant visible.
        hidden = 'display:none;max-height:0;overflow:hidden;mso-hide:all;' if variant == 'dark' else ''
        logo += (f'<div class="logo-{variant}" style="{hidden}margin:0 0 32px;">'
                 f'<img src="{escape(image_url, quote=True)}" width="216" height="72" alt="qinndy" '
                 'style="display:block;width:216px;max-width:100%;height:auto;border:0">'
                 '</div>')
    # If the dark asset is absent, omit the dark-mode logo to preserve contrast.
    logo_switch = ('.logo-light {display:none!important;} '
                   '.logo-dark {display:block!important;max-height:none!important;overflow:visible!important;}'
                   if dark_url else '.logo-light {display:none!important;}')
    html = f'''<!doctype html>
<html lang="{language}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light dark"><meta name="supported-color-schemes" content="light dark">
<style>
:root {{color-scheme:light dark;supported-color-schemes:light dark;}}
@media (prefers-color-scheme:dark) {{
.canvas {{background-color:#202720!important;}}
.card {{background-color:#303730!important;}}
.heading {{color:#E3F1E6!important;}}
.copy {{color:#CED9D0!important;}}
.muted {{color:#CED9D0!important;}}
.highlight {{background-color:#3B4B40!important;color:#E3F1E6!important;}}
.link {{color:#A9D7B9!important;}}
.button-panel,.button {{background-color:#A9D7B9!important;border-color:#A9D7B9!important;color:#202720!important;}}
{logo_switch}
}}
</style></head>
<body class="canvas" style="margin:0;padding:0;background-color:#F4F8F2;font-family:Arial,Helvetica,sans-serif;color:#23382a">
<table class="canvas" role="presentation" width="100%" cellspacing="0" cellpadding="0" bgcolor="#F4F8F2" style="background-color:#F4F8F2">
<tr><td align="center" style="padding:28px 12px">
<table class="card" role="presentation" width="100%" cellspacing="0" cellpadding="0" bgcolor="#ffffff" style="max-width:600px;background-color:#ffffff;border-radius:24px">
<tr><td style="padding:28px 24px">
{logo}
<h1 class="heading" style="margin:0 0 24px;color:#244C38;font-size:26px;font-weight:bold;line-height:1.3">{escape(copy['heading'])}</h1>
{content}
<p class="muted" style="margin:28px 0 0;color:#526758;font-size:13px;line-height:1.6"><a class="link" href="mailto:support@qinndy.com" style="color:#327A53;text-decoration:underline">support@qinndy.com</a></p>
</td></tr></table></td></tr></table></body></html>'''
    return {'subject': copy['subject'], 'html': html, 'text': '\n\n'.join([*plain, 'support@qinndy.com'])}
