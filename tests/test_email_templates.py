import os
from html.parser import HTMLParser
from pathlib import Path
import struct
import unittest
from unittest.mock import patch

from email_templates import COPY, render_email


class Elements(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.elements = []
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        self.elements.append((tag, dict(attrs)))


class BrandedEmailTests(unittest.TestCase):
    def setUp(self):
        self.logo = 'https://assets.example.com/brand/qinndy-logo-primary.png'
        self.dark_logo = 'https://assets.example.com/brand/qinndy-logo-light.png'
        self.enterContext(patch.dict(os.environ, {'QINNDY_EMAIL_LOGO_LIGHT_URL': self.logo,
                                                'QINNDY_EMAIL_LOGO_DARK_URL': self.dark_logo,
                                                'QINNDY_EMAIL_LANGUAGE': 'en'}))

    def test_all_locales_and_kinds_have_complete_content(self):
        for language in ('ru', 'en', 'es'):
            for kind in ('registration', 'welcome', 'reset'):
                with self.subTest(language=language, kind=kind):
                    action = {} if kind == 'welcome' else {'url': 'https://api.example.com/auth/email/' + kind + '#token', 'code': '012345'}
                    message = render_email(kind, language=language, **action)
                    expected = COPY[language][kind]
                    self.assertEqual(set(message), {'subject', 'html', 'text'})
                    self.assertEqual(message['subject'], expected['subject'])
                    self.assertIn(expected['heading'], message['text'])
                    self.assertNotIn('Spend with clarity.', message['html'])
                    self.assertIn('Spend with clarity.', message['text'])
                    self.assertIn(f'<html lang="{language}">', message['html'])
                    for paragraph in expected['paragraphs']:
                        self.assertIn(paragraph, message['text'])
                    if kind == 'welcome':
                        for line in expected['steps'] + expected['highlight'] + expected['signature']:
                            self.assertIn(line, message['text'])
                        self.assertNotIn('15', message['text'])
                    else:
                        self.assertIn('012345', message['text'])
                        self.assertNotIn(action['url'], message['text'])
                        self.assertIn(expected['ignore'], message['text'])
                        self.assertIn('15', message['text'])
                        self.assertLess(message['html'].index('class="button"'), message['html'].index('012345'))

    def test_original_logo_and_proportions_are_preserved(self):
        root = Path(__file__).resolve().parents[1]
        source = (root / 'brand_assets/qinndy-logo-primary.png').read_bytes()
        self.assertEqual(source, (root / 'web/public/brand/qinndy-logo-primary.png').read_bytes())
        self.assertEqual(struct.unpack('>II', source[16:24]), (2172, 724))
        dark_source = (root / 'brand_assets/qinndy-logo-light.png').read_bytes()
        self.assertEqual(struct.unpack('>II', dark_source[16:24]), (2172, 724))
        for kind in ('registration', 'welcome', 'reset'):
            html = render_email(kind)['html']
            images = [attrs for tag, attrs in Elements(html).elements if tag == 'img']
            self.assertEqual(len(images), 2)
            self.assertEqual(images[1]['src'], self.dark_logo)
            for image in images:
                self.assertEqual((image['width'], image['height']), ('216', '72'))
            self.assertEqual(images[0]['src'], self.logo)
            self.assertEqual(images[0]['alt'], 'qinndy')
            self.assertEqual(int(images[0]['width']) / int(images[0]['height']), 3)
            self.assertLess(html.index('<img'), html.index('<h1'))

    def test_russian_approved_subjects_and_headings(self):
        for kind, subject, heading in [
            ('registration', 'Добро пожаловать в qinndy', 'Привет! Рады знакомству.'),
            ('welcome', 'Теперь всё готово для работы с qinndy', 'Теперь деньги станут понятнее.'),
            ('reset', 'Восстановление доступа к qinndy', 'Забылся пароль? Бывает.'),
        ]:
            result = render_email(kind, language='ru')
            self.assertEqual(result['subject'], subject)
            self.assertIn(heading, result['html'])

    def test_html_escaping_preserves_url_and_code_values(self):
        url = 'https://api.example.com/auth/email/reset?a=1&label="<value>"#private-token'
        code = '<script>"&012345'
        result = render_email('reset', url=url, code=code, language='es')
        elements = Elements(result['html']).elements
        links = [attrs for tag, attrs in elements if tag == 'a' and attrs.get('href') == url]
        self.assertEqual(len(links), 1)
        self.assertFalse(any(tag == 'script' for tag, _ in elements))
        self.assertFalse(any(any(name.startswith('on') for name in attrs) for _, attrs in elements))
        self.assertIn('&lt;script&gt;', result['html'])
        self.assertIn('&amp;label=&quot;&lt;value&gt;&quot;', result['html'])
        self.assertNotIn(url, result['text'])
        self.assertIn(code, result['text'])

    def test_missing_or_unsafe_logo_has_no_invented_fallback(self):
        for value in ('', 'file:///tmp/logo.png', '/brand/logo.png', 'http://example.com/logo.png',
                      'https://localhost/logo.png', 'https://localhost./logo.png',
                      'https://127.0.0.1/logo.png', 'https://10.0.0.1/logo.png',
                      'https://user:secret@example.com/logo.png', 'https://example.com/logo.png?secret=value'):
            with self.subTest(value=value), patch.dict(os.environ, {'QINNDY_EMAIL_LOGO_LIGHT_URL': value, 'QINNDY_EMAIL_LOGO_DARK_URL': value}):
                html = render_email('welcome')['html']
                self.assertNotIn('<img', html)
                self.assertNotIn('>qinndy</', html)
                self.assertNotIn('Spend with clarity.', html)

    def test_locale_fallbacks_and_local_code_flow(self):
        for language, expected in [('RU-ru', 'ru'), ('es_ES', 'es'), ('en-GB', 'en'), ('unsupported', 'en')]:
            result = render_email('reset', code='000123', language=language)
            self.assertEqual(result['subject'], COPY[expected]['reset']['subject'])
            self.assertIn(COPY[expected]['code_only'], result['text'])
            self.assertNotIn('class="button"', result['html'])
            self.assertIn('000123', result['text'])
        with patch.dict(os.environ, {'QINNDY_EMAIL_LANGUAGE': 'es'}):
            self.assertEqual(render_email('welcome')['subject'], COPY['es']['welcome']['subject'])

    def test_theme_and_email_layout_fallbacks(self):
        html = render_email('welcome')['html']
        for part in ('prefers-color-scheme:dark', 'color-scheme', 'bgcolor="#F4F8F2"',
                     'role="presentation"', 'border-radius:',
                     'max-width:600px', '#327A53'):
            self.assertIn(part, html)
        self.assertNotIn('display:flex', html)
        self.assertNotIn('<script', html)
        self.assertNotIn('<link', html)

    def test_theme_switch_has_safe_inline_default_in_every_locale(self):
        for language in ('ru', 'en', 'es'):
            for kind in ('registration', 'welcome', 'reset'):
                with self.subTest(language=language, kind=kind):
                    html = render_email(kind, language=language, url='https://api.example.com/confirm', code='123456')['html']
                    elements = Elements(html).elements
                    wrappers = {a.get('class'): a for t, a in elements if t == 'div'}
                    self.assertNotIn('display:none', wrappers['logo-light']['style'])
                    self.assertIn('display:none', wrappers['logo-dark']['style'])
                    self.assertIn('mso-hide:all', wrappers['logo-dark']['style'])
                    self.assertIn('.logo-light {display:none!important;}', html)
                    self.assertIn('.logo-dark {display:block!important;', html)
                    for color in ('#202720', '#303730', '#E3F1E6', '#CED9D0', '#A9D7B9', '#244C38'):
                        self.assertIn(color, html)
                    self.assertNotIn('linear-gradient', html)
                    for wrapper in wrappers.values():
                        for forbidden in ('background', 'border', 'shadow'):
                            self.assertNotIn(forbidden, wrapper['style'])

    def test_partial_logo_configuration_keeps_readable_fallback(self):
        for setting, expected in [('QINNDY_EMAIL_LOGO_DARK_URL', self.logo),
                                  ('QINNDY_EMAIL_LOGO_LIGHT_URL', self.dark_logo)]:
            with self.subTest(setting=setting), patch.dict(os.environ, {setting: ''}):
                result = render_email('registration', url='https://api.example.com/verify#token', code='012345')
                images = [a for t, a in Elements(result['html']).elements if t == 'img']
                self.assertEqual([a['src'] for a in images], [expected])
                self.assertIn('012345', result['text'])
                if setting == 'QINNDY_EMAIL_LOGO_DARK_URL':
                    self.assertIn('.logo-light {display:none!important;}', result['html'])

    def test_logo_attribute_is_escaped(self):
        value = 'https://assets.example.com/a"onerror="alert(1).png'
        with patch.dict(os.environ, {'QINNDY_EMAIL_LOGO_LIGHT_URL': value}):
            elements = Elements(render_email('welcome')['html']).elements
            images = [a for t, a in elements if t == 'img']
            self.assertEqual(images[0]['src'], value)
            self.assertFalse(any('onerror' in a for a in images))

    def test_secret_url_only_in_button_not_visible_or_plain_text(self):
        for language in ('ru', 'en', 'es'):
            for kind in ('registration', 'reset'):
                with self.subTest(language=language, kind=kind):
                    url = 'https://api.example.com/auth/email/' + kind + '#' + 'x' * 43
                    message = render_email(kind, language=language, url=url, code='001234')
                    elements = Elements(message['html']).elements
                    buttons = [a for t, a in elements if t == 'a' and a.get('class') == 'button']
                    self.assertEqual(len(buttons), 1)
                    self.assertEqual(buttons[0]['href'], url)
                    self.assertEqual(buttons[0]['rel'], 'noreferrer')
                    self.assertEqual(buttons[0]['referrerpolicy'], 'no-referrer')
                    self.assertEqual(message['html'].count(url), 1)
                    self.assertNotIn(url, message['text'])
                    self.assertIn('001234', message['text'])
                    self.assertIn('001234', message['html'])
                    for phrase in ('Если кнопка не работает', 'If the button doesn’t work', 'Si el botón no funciona'):
                        self.assertNotIn(phrase, message['html'] + message['text'])
                    for tag, attrs in elements:
                        if 'src' in attrs:
                            self.assertNotIn('x' * 43, attrs['src'])
                        self.assertNotIn('ping', attrs)

    def test_auth_landing_pages_keep_tokens_away_from_external_resources(self):
        from api_email_routes import email_form
        for kind in ('registration', 'reset'):
            page = email_form(kind)
            html = page.body.decode()
            self.assertEqual(page.headers['referrer-policy'], 'no-referrer')
            self.assertEqual(page.headers['cache-control'], 'no-store')
            policy = page.headers['content-security-policy']
            self.assertIn("default-src 'none'", policy)
            self.assertIn("connect-src 'self'", policy)
            self.assertIn("form-action 'self'", policy)
            self.assertIn("location.hash.slice(1)", html)
            self.assertIn("history.replaceState(null,'',location.pathname)", html)
            self.assertIn("fetch(location.pathname", html)
            self.assertNotIn('console.', html)
            for tag, attrs in Elements(html).elements:
                if 'src' in attrs:
                    self.assertEqual(kind, 'reset')
                    self.assertEqual(attrs['src'], '/auth/email/assets/qinndy-logo-primary.png')
                if 'srcset' in attrs:
                    self.assertEqual(attrs['srcset'], '/auth/email/assets/qinndy-logo-light.png')
                self.assertNotIn('href', attrs)
