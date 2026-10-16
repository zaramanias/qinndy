"""Validated read-only queries over an already user-scoped expense frame."""
from datetime import date
from decimal import Decimal
import unicodedata
from categories import CANONICAL_CATEGORIES, normalize_category
from i18n import canonical_category, CATEGORY_TRANSLATIONS, tr


def normalized(value):
    return ''.join(c for c in unicodedata.normalize('NFKD', str(value).casefold()) if not unicodedata.combining(c))


def select(frame, plan):
    allowed = {'start', 'end', 'merchant', 'category', 'compare_start', 'compare_end', 'clarification'}
    if not isinstance(plan, dict) or set(plan) - allowed:
        raise ValueError('Некорректные параметры поиска.')
    for key, value in plan.items():
        if value is not None and (not isinstance(value, str) or len(value) > 300):
            raise ValueError('Некорректные параметры поиска.')
        if key in ('start', 'end', 'compare_start', 'compare_end') and value:
            date.fromisoformat(value)
    start, end = plan.get('start'), plan.get('end')
    if start and end and start > end:
        raise ValueError('Начало периода позже окончания.')
    result = frame.copy()
    result['Категория'] = result['Категория'].map(normalize_category)
    dates = result['Дата'].astype(str).str[:10]
    if start:
        result = result.loc[dates >= start]
    if end:
        result = result.loc[result['Дата'].astype(str).str[:10] <= end]
    for field, column in [('merchant', 'Организация'), ('category', 'Категория')]:
        value = plan.get(field)
        if value:
            if field == 'category':
                category = canonical_category(value)
                if category in CANONICAL_CATEGORIES:
                    result = result.loc[result[column] == category]
                    continue
                labels = result[column].map(tr)
            else:
                labels = result[column]
            result = result.loc[labels.map(normalized).str.contains(normalized(value), regex=False)]
    return result


def comparison(current, previous):
    delta = Decimal(current['total']) - Decimal(previous['total'])
    base = Decimal(previous['total'])
    changes = {k: str(Decimal(current['categories'].get(k, '0')) - Decimal(previous['categories'].get(k, '0')))
               for k in current['categories'].keys() | previous['categories'].keys()}
    return {'difference_eur': str(delta),
            'change_percent': str((delta / base * 100).quantize(Decimal('0.01'))) if base > 0 else None,
            'category_changes_eur': changes}


def ground_category(plan, question):
    """A merchant name is not evidence for a category restriction."""
    import re
    result = dict(plan)
    category = result.get('category')
    if not category or not result.get('merchant'):
        return result
    labels = CATEGORY_TRANSLATIONS.get(canonical_category(category), {}).values()
    words = re.findall(r'[^\W\d_]+', normalized(' '.join(labels) or category))
    question_words = re.findall(r'[^\W\d_]+', normalized(question))
    meaningful = [word for word in words if len(word) >= 4]
    # Prefix matching tolerates Russian case endings (ресторанах/рестораны).
    explicit = any(a[:4] == b[:4] for a in meaningful for b in question_words if len(b) >= 4)
    if not explicit:
        result['category'] = None
    return result


def direct_merchant_plan(frame, question):
    """Resolve unambiguous all-time merchant totals without asking the LLM."""
    import re
    q = normalized(question)
    if not re.search(r'сколько.*(?:потрат|трат|расход)', q):
        return None
    # Only this simple, explicit all-time request bypasses the language planner.
    if re.search(r'\d|январ|феврал|март|апрел|ма[йяе]|июн|июл|август|сентябр|октябр|ноябр|декабр|месяц|год|недел|дн[яеи]|сегодня|вчера|период|сравн|категор|прошл|последн|тогда|там|столько|больше|меньше', q):
        return None
    aliases = {'el corte ingles': ('корте инглес', 'корте англий', 'элькорте инглес', 'эль корте инглес'),
               'charter': ('чартер',)}
    matches = []
    for merchant in frame['Организация'].dropna().unique():
        name = normalized(merchant)
        variants = (name,) + aliases.get(name, ())
        if any(re.search(r'(?<!\w)' + re.escape(v) + r'(?!\w)', q) for v in variants):
            matches.append(str(merchant))
    if len(matches) != 1:
        return None
    return dict(start=None, end=None, merchant=matches[0], category=None,
                compare_start=None, compare_end=None, clarification=None)


def is_top_category_question(question):
    import re
    q = normalized(question)
    return bool(re.search(r'what do i spend.*most|en que gasto.*mas|на что.*(?:больше всего|больше всего денег)|какая категор.*(?:самая большая|больше всего)|(?:категори).*максимальн', q))


def top_categories(frame):
    from categories import normalize_category
    totals = {}
    categories = frame['Категория'].map(normalize_category)
    for category, amount in zip(categories, frame['Сумма (€)']):
        totals[category] = totals.get(category, Decimal('0')) + Decimal(str(amount)).quantize(Decimal('0.01'))
    if not totals:
        return frame.copy(), []
    maximum = max(totals.values())
    winners = sorted(k for k, value in totals.items() if value == maximum)
    result = frame.loc[categories.isin(winners)].copy()
    result['Категория'] = categories.loc[result.index]
    return result, winners
