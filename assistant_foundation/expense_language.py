"""Small source-bound fast path and persisted-candidate merchant resolution."""
import re
import unicodedata
from difflib import SequenceMatcher

from categories import CANONICAL_CATEGORIES, normalize_category


class MerchantAmbiguity(ValueError):
    pass


_CYR = dict(zip('абвгдеёзийклмнопрстуфхцыэ',
                    ('a','b','v','g','d','e','e','z','i','i','k','l','m','n','o','p','r','s','t','u','f','h','c','y','e')))
_CYR.update(ж='zh',ч='ch',ш='sh',щ='shch',ю='yu',я='ya',ь='',ъ='')


def key(text):
    text = unicodedata.normalize('NFKD', text.casefold())
    return ' '.join(re.findall(r'[a-z0-9]+', ''.join(_CYR.get(c,c) for c in text if not unicodedata.combining(c)))).replace('c','k')


def resolve_merchant(query, candidates):
    """No invented names. Exact canonical match wins; fuzzy needs a margin."""
    if len(candidates) > 200:
        raise MerchantAmbiguity('narrow_period')
    q = re.sub(r'^(?:в|у|из)\s+', '', query.casefold()).strip()
    forms = {key(q)}
    if re.search('[а-яё]',q) and q[-1:] in 'аыуеи':
        forms.add(key(q[:-1]))
    exact = sorted({c for c in candidates if key(c) in forms})
    if len(exact) == 1:
        return exact[0]
    if len(exact) > 1:
        raise MerchantAmbiguity('ambiguous_merchant')
    scored = []
    for candidate in candidates:
        k = key(candidate)
        variants = {k, k[:-1]} if k.endswith('a') else {k}
        score = max(SequenceMatcher(None,f,v).ratio() for f in forms for v in variants)
        # Short brands need exact normalized form, not a one-letter guess.
        if min(map(len,forms)) < 4 and not forms & variants:
            score = 0
        scored.append((score,candidate))
    scored.sort(reverse=True)
    if scored and scored[0][0] >= .88 and (len(scored)==1 or scored[0][0]-scored[1][0] >= .12):
        return scored[0][1]
    raise MerchantAmbiguity('merchant_not_unique_or_not_found')


# Query-only forms absent from canonical display/legacy labels. Exact whole
# phrases only: category words inside a product name are not category authority.
_CATEGORY_QUERY_ALIASES = {
    'еда': 'groceries',
    'еду': 'groceries',
    'продукты': 'groceries',
    'одежду': 'clothing',
    'транспорт': 'transport',
}


def resolve_category_phrase(phrase):
    return _CATEGORY_QUERY_ALIASES.get(' '.join(phrase.casefold().split()), normalize_category(phrase))


# Requested units are question controls, not item labels or verified quantities.
# No package-size parsing or conversion is authorized by these words.
_MEASUREMENT_UNIT = (
    r'(?:мл|л|кг|г|ml|l|kg|g|'
    r'(?:милли)?литр(?:а|ов|ы|ах|ами)?|(?:кило)?грамм(?:а|ов|ы|ах|ами)?|'
    r'(?:milli)?lit(?:er|re)s?|(?:kilo)?grams?|(?:mili)?litros?|(?:kilo)?gramos?)'
)


def unsupported_beta_intent(text):
    """Only explicit intent constructions; keywords inside labels remain data.

    Uncertain language is left to the existing strict interpretation provider.
    """
    patterns = (
        r'^(?:на\s+ч[её]м|как|где)\b.{0,80}\bсэконом\w*',
        r'^(?:что\s+(?:мне\s+)?делать|как)\b.{0,80}\bтратить\s+меньше\b',
        r'^(?:мой\s+бюджет\b|бюджет\s+\d|(?:если|при)\s+(?:мой\s+)?бюджет\w*\b)',
        r'^где\s+(?:дешевле|выгоднее)\b',
        r'^где\s+(?!(?:я\s+)?покупал).{1,128}\s+(?:дешевле|выгоднее)[?.!]*$',
        r'^в\s+каком\s+магазине\b.{0,128}\b(?:дешевле|выгоднее)[?.!]*$',
        r'^почему\b(?=.{0,180}\b(?:потрат\w*|расход\w*))(?=.{0,180}\b(?:больше|вырос\w*))',
        r'^how\s+(?:can|could|do)\s+i\s+save\s+money\b',
        r'^(?:my\s+budget\b|budget\s+\d|if\s+(?:my\s+)?budget\b)',
        r'^(?:forecast|predict)\s+my\s+(?:spending|expenses)\b',
        r'^¿?c[oó]mo\s+(?:puedo\s+)?ahorrar\b',
    )
    return any(re.search(pattern, text.strip(), re.I) for pattern in patterns)


def requests_measurement(text):
    """Explicit volume/mass questions only; sizes/frequency/pack counts stay data."""
    head = r'(?:сколько|how\s+(?:many|much)|cu[aá]nt[oa]s?)'
    direct = rf'(?<!\w){head}\s+(?:(?:я\s+)?купил(?:а)?\s+)?{_MEASUREMENT_UNIT}(?!\w)'
    if re.search(direct, text, re.I):
        return True
    # Also recognize "сколько молока ... в литрах", without treating a
    # frequency/spend/package question or a printed "1 л" size as this control.
    quantity_head = (
        r'(?<!\w)(?:сколько\s+(?!(?:раз|упаков\w*|пач\w*|бутыл\w*|пакет\w*|'
        r'(?:я\s+)?потрат\w*)\b)|how\s+(?:much|many)\s+(?!(?:times|packs?|packages?|bottles?)\b)|'
        r'cu[aá]nt[oa]s?\s+(?!(?:veces|paquetes?|botellas?)\b))'
    )
    return bool(re.search(quantity_head, text, re.I) and re.search(
        rf'(?<!\w)(?:в|in|en)\s+{_MEASUREMENT_UNIT}(?!\w)', text, re.I))


def simple_selection(text):
    """Only exact small RU grammar; any unexplained text goes to strict LLM fallback."""
    t = text.strip().lower().rstrip('?.!')
    standalone = {
        'сколько я потратил': ('SPEND', None), 'сколько потратил': ('SPEND', None),
        'где я потратил больше всего': ('MOST', 'merchant'),
        'на что я потратил больше всего': ('MOST', 'category'),
        'какие были самые крупные расходы': ('TOP', None),
        'сколько расходов': ('COUNT', None), 'покажи расходы': ('LIST', None),
        'расходы по категориям': ('GROUP', 'category'),
        'how much did i spend': ('SPEND', None),
        'cuánto gasté': ('SPEND', None), '¿cuánto gasté': ('SPEND', None),
    }
    patterns = [('TODAY',r'сегодня'),('YESTERDAY',r'вчера'),
                ('THIS_MONTH',r'(?:в\s+)?этом месяце|этот месяц'),
                ('LAST_MONTH',r'(?:в\s+)?прошлом месяце|прошлый месяц'),
                ('THIS_WEEK',r'(?:на\s+)?этой неделе'),('LAST_WEEK',r'(?:на\s+)?прошлой неделе'),
                ('LAST_DAYS',r'последние (?:7|30) дней')]
    hits = []
    for kind, pattern in patterns:
        for match in re.finditer(r'(?<!\w)(?:'+pattern+r')(?!\w)',t):
            hits.append((match.start(),match.end(),dict(kind=kind,phrase=text.strip()[match.start():match.end()])))
    hits.sort()
    # Explicit ellipsis is permitted ONLY in this comparison grammar.
    comparison = re.fullmatch(r'насколько (?:больше|меньше) я потратил в этом месяце чем в прошлом',t)
    base = dict(status='SUPPORTED',intent='SPEND',tool='spend_summary',language='ru',first_period=None,
                second_period=None,merchant_phrase=None,category_phrase=None,category=None,
                group_by=None,limit=None,offset=None,item_phrase=None)
    if comparison:
        base.update(intent='COMPARE',tool='compare_periods',
                    first_period=dict(kind='LAST_MONTH',phrase='в прошлом'),
                    second_period=dict(kind='THIS_MONTH',phrase='в этом месяце'))
        return base
    if len(hits) > 1:
        return None
    if hits:
        a,b,period = hits[0]
        # Normalize only the join left by removing the validated period span.
        rest = (t[:a].rstrip() + ' ' + t[b:].lstrip()).strip()
        rest = re.sub(r'\s+(?:за|в|на)$','',rest).strip()
        base['first_period'] = period
    else:
        # Unrecognized dates must never be swallowed as part of an item name.
        if re.search(r'\d|сентябр|октябр|январ|феврал|март|апрел|ма[йяе]|ию[нл]|август|ноябр|декабр|месяц|недел|сегодня|вчера|прошл|всё время|все время|за год',t):
            return None
        rest = t
    if rest in standalone and not hits:
        intent, group = standalone[rest]
        base.update(intent=intent, group_by=group,
                    tool={'SPEND':'spend_summary','COUNT':'spend_summary','MOST':'spend_by_group',
                          'GROUP':'spend_by_group','TOP':'top_expenses','LIST':'list_expenses'}[intent])
        if re.search(r'[a-z]', rest):
            base['language'] = 'es' if 'gasté' in rest else 'en'
        return base
    short = re.fullmatch(r'сколько на (.+)', rest)
    if short:
        category = normalize_category(short[1])
        category = _CATEGORY_QUERY_ALIASES.get(short[1], category)
        if category in CANONICAL_CATEGORIES:
            base.update(category=category, category_phrase=short[1])
            return base
    # Item noun phrases remain copied data; no translation / product classification here.
    m = re.fullmatch(r'сколько (.+?) я купил(?:а)?(?: в (.+))?',rest)
    if m:
        base.update(intent='ITEM_QUANTITY',tool='receipt_items',item_phrase=m[1],merchant_phrase=m[2])
    else:
        m = re.fullmatch(r'сколько (?:я )?потратил(?:а)? на (.+?)(?: в (.+))?',rest)
        if m:
            phrase = m[1]
            category = normalize_category(phrase)
            category = _CATEGORY_QUERY_ALIASES.get(' '.join(phrase.split()), category)
            if category in CANONICAL_CATEGORIES:
                base.update(category=category, category_phrase=phrase, merchant_phrase=m[2])
            else:
                base.update(intent='ITEM_SPEND',tool='receipt_items',item_phrase=phrase,merchant_phrase=m[2])
        else:
            m = re.fullmatch(r'(сколько раз|где) (?:я )?покупал(?:а)? (.+?)(?: в (.+))?',rest)
            if m:
                base.update(intent='ITEM_FREQUENCY' if m[1]=='сколько раз' else 'ITEM_MERCHANTS',
                            tool='receipt_items',item_phrase=m[2],merchant_phrase=m[3])
            else:
                m = re.fullmatch(r'сколько (?:я )?потратил(?:а)?(?: в (.+))?',rest)
                if not m or not hits:
                    return None
                base['merchant_phrase'] = m[1]
    return base
