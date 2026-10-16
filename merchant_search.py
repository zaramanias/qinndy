"""Поиск категории неизвестного магазина через Brave Search API."""
import html
import json
import os
import re
import sqlite3
import ssl
import time
from contextlib import closing
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from urllib.error import URLError

import certifi
from dotenv import dotenv_values
from merchant_parser import normalize
from category_rules import match_categories
from categories import normalize_category

_BRAVE_COUNTRIES = {code: code for code in ("ES", "GB", "US", "RU")}
_BRAVE_LANGUAGES = {code: code for code in ("es", "en", "ru")}

from runtime_paths import data_dir

CACHE_PATH = data_dir() / 'merchant_search.db'


def api_key():
    return os.environ.get('BRAVE_SEARCH_API_KEY') or dotenv_values(Path(__file__).resolve().parent / '.env').get('BRAVE_SEARCH_API_KEY')


def normalize_search_name(company):
    """Normalize spacing and remove only a final legal company form."""
    company = re.sub(r"\s+", " ", company.strip())
    suffix = r"(?:s\s*\.?\s*l\s*\.?\s*u?\s*\.?|s\s*\.?\s*a\s*\.?|l\s*\.?\s*t\s*\.?\s*d\s*\.?)"
    return re.sub(r"(?:^|[ ,]+)" + suffix + r"$", "", company, flags=re.IGNORECASE).strip()


def classify_results(company, results):
    name = ' '.join(re.findall(r'\w+|[&-]', normalize(normalize_search_name(company))))
    matches = {}
    for result in results[:5]:
        if not isinstance(result, dict):
            continue
        title = html.unescape(re.sub(r'<[^>]*>', '', str(result.get('title') or '')))
        title = ' '.join(re.findall(r'\w+|[&-]', normalize(normalize_search_name(title))))
        if not name or not re.search(r'(?<!\w)' + re.escape(name) + r'(?!\w)', title):
            continue
        url = str(result.get('url') or '')
        parsed = urlsplit(url)
        if parsed.scheme not in ('http', 'https') or not parsed.hostname:
            continue
        description = html.unescape(re.sub(r'<[^>]*>', '', str(result.get('description') or '')))
        categories = match_categories(title + ' ' + description)
        # Каталоги со множеством отраслей не являются надёжным подтверждением.
        if len(categories) == 1:
            cat = categories.pop()
            matches.setdefault(cat, {})[parsed.hostname.removeprefix('www.')] = url
    if len(matches) == 1:
        category, hosts = next(iter(matches.items()))
        if len(hosts) >= 2:
            return {'category': category, 'sources': list(hosts.values()), 'status': 'found'}
    return {'category': None, 'sources': [], 'status': 'ambiguous'}


def lookup_merchant(company, country=None, language=None):
    key = api_key()
    if not key:
        return {'category': None, 'sources': [], 'status': 'not_configured'}
    # Только короткое название продавца — без текста чека и реквизитов.
    company = company.strip()
    if company == 'Не найдено' or not 3 <= len(company) <= 100 or '@' in company or re.search(r'\d{6}|https?://|\n', company):
        return {'category': None, 'sources': [], 'status': 'invalid_name'}
    search_name = normalize_search_name(company)
    if not search_name:
        return {'category': None, 'sources': [], 'status': 'invalid_name'}
    brave_country = _BRAVE_COUNTRIES.get(country, "ES")
    search_language = _BRAVE_LANGUAGES.get(language, "es")
    cache_key = f"v4:{brave_country}:{search_language}:" + normalize(company)
    try:
        with closing(sqlite3.connect(CACHE_PATH, timeout=5)) as conn, conn:
            conn.execute('CREATE TABLE IF NOT EXISTS merchant_cache (name TEXT PRIMARY KEY, result TEXT NOT NULL, expires REAL NOT NULL)')
            cached = conn.execute('SELECT result FROM merchant_cache WHERE name=? AND expires>?', (cache_key, time.time())).fetchone()
            if cached:
                result = json.loads(cached[0])
                if result.get('category') is not None:
                    result['category'] = normalize_category(result['category'])
                return result
        query = urlencode({'q': '"' + search_name.replace('"', '') + '" actividad empresa España', 'country': brave_country, 'search_lang': search_language, 'count': 5})
        request = Request('https://api.search.brave.com/res/v1/web/search?' + query,
                          headers={'X-Subscription-Token': key, 'Accept': 'application/json'})
        with urlopen(request, timeout=8, context=ssl.create_default_context(cafile=certifi.where())) as response:
            raw = response.read(1_000_001)
        if len(raw) > 1_000_000:
            raise ValueError('response too large')
        data = json.loads(raw)
        results = data.get('web', {}).get('results', [])
        if not isinstance(results, list):
            raise ValueError('invalid results')
        result = classify_results(company, results)
        with closing(sqlite3.connect(CACHE_PATH, timeout=5)) as conn, conn:
            conn.execute('INSERT OR REPLACE INTO merchant_cache VALUES (?, ?, ?)',
                         (cache_key, json.dumps(result), time.time() + 86400))
        return result
    except (URLError, OSError, ValueError, TypeError, AttributeError, sqlite3.Error):
        return {'category': None, 'sources': [], 'status': 'unavailable'}
