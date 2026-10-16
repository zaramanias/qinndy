"""Presentation only: shared brand tokens and fixed local resources, no capabilities."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def render_reset_page(nonce):
    page = (ROOT / 'auth_web/reset.html').read_text()
    return (page.replace('__NONCE__', nonce)
            .replace('__TOKENS__', (ROOT / 'web/src/styles/tokens.css').read_text())
            .replace('__CSS__', (ROOT / 'auth_web/reset.css').read_text())
            .replace('__JS__', (ROOT / 'auth_web/reset.js').read_text()))
