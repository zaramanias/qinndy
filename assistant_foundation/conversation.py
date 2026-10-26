"""Bounded user-turn reconstruction. Assistant prose is never an authority.

No DB access, numeric facts or persistent state. At most the existing interpretation call.
Unsupported/ambiguous prior requests break the chain rather than reviving stale filters.
"""
import re
from .expense_language import simple_selection, resolve_category_phrase, requests_measurement
from .expense_periods import map_period, PeriodError, has_temporal_control
from .evidence_reader import EvidenceReadError
from categories import CANONICAL_CATEGORIES


class UnsupportedMeasurement(ValueError):
    pass


class MissingAntecedent(ValueError):
    pass


def period_slot(text, today):
    phrase = re.sub(r'^(?:а\s+|and\s+|y\s+)', '', text.strip().rstrip('?.!'), flags=re.I)
    if not re.fullmatch(
        r"(?:в |за |на |el )?(?:этом месяце|этот месяц|прошлом месяце|прошлый месяц|"
        r"этой неделе|прошлой неделе|сегодня|вчера|this month|last month|this week|last week|"
        r"today|yesterday|este mes|mes pasado|esta semana|semana pasada|hoy|ayer|"
        r"последние \d+ дней|last \d+ days|últimos \d+ días|"
        r"[а-яёa-záéíóú]+(?: \d{4})?|\d{4}(?:-\d{2})?|"
        r"с \d{4}-\d{2}-\d{2} по \d{4}-\d{2}-\d{2}|"
        r"\[\d{4}-\d{2}-\d{2},\s*\d{4}-\d{2}-\d{2}\))", phrase, re.I):
        return None
    for kind in ('THIS_MONTH','LAST_MONTH','THIS_WEEK','LAST_WEEK','TODAY','YESTERDAY','LAST_DAYS','MONTH','YEAR','RANGE'):
        # Whole period reply, never a complete question accidentally treated as a month.
        if re.search(r'сколько|потрат|купил|how|spent|gast|compr', phrase, re.I):
            return None
        try:
            map_period(kind, phrase, today)
            return {'kind':kind, 'phrase':phrase}
        except (PeriodError, EvidenceReadError):
            pass
    return None


def _month_ellipsis(text):
    return re.fullmatch(r'а\s+в\s+(?:этом|прошлом)[?.!]*', text.strip(), re.I) is not None


def refinement(text, today, previous=None):
    # Resolve the omitted period unit from user context before treating it as a store.
    if _month_ellipsis(text):
        period = previous.get('first_period') if previous is not None else None
        implicit_month = previous is not None and previous['intent'] == 'SPEND' and period is None
        if not implicit_month and (period is None or period['kind'] not in ('THIS_MONTH', 'LAST_MONTH', 'MONTH')):
            raise MissingAntecedent()
        last = re.search(r'прошлом', text, re.I) is not None
        return {'first_period': {'kind': 'LAST_MONTH' if last else 'THIS_MONTH',
                                 'phrase': 'в прошлом' if last else 'в этом'}}
    period = period_slot(text, today)
    if period:
        return {'first_period':period}
    match = re.fullmatch(r'а в (.+?)[?.!]*', text.strip(), re.I)
    if match:
        return {'merchant_phrase':match[1]}
    match = re.fullmatch(r'а на (.+?)[?.!]*', text.strip(), re.I)
    if match:
        category = resolve_category_phrase(match[1])
        if category in CANONICAL_CATEGORIES:
            return {'category_phrase':match[1], 'category':category}
    return None


def reconstruct(message, today):
    selected = simple_selection(message)
    if selected is not None:
        if selected['first_period'] is None and has_temporal_control(message):
            return None
        return selected
    # Reuse the existing merchant grammar, without a provider or assistant prose.
    # Only a complete no-period SPEND query may inherit F1's implicit month.
    if not has_temporal_control(message) and re.fullmatch(
            r'сколько (?:я )?потратил(?:а)? в .+?[?.!]*', message.strip(), re.I):
        selected = simple_selection(message.strip().rstrip('?.!') + ' в этом месяце')
        if selected is not None and selected['intent'] == 'SPEND':
            return {**selected, 'first_period': None}
    # Explicit month/year/range from an earlier complete request. No provider
    # replay: strip only a backend-validated contiguous date slot.
    patterns = (
        r'с \d{4}-\d{2}-\d{2} по \d{4}-\d{2}-\d{2}',
        r'\[\d{4}-\d{2}-\d{2},\s*\d{4}-\d{2}-\d{2}\)',
        r'[а-яёa-záéíóú]+ \d{4}', r'\d{4}-\d{2}', r'\d{4}',
    )
    for pattern in patterns:
        for match in re.finditer(pattern, message, re.I):
            period = period_slot(match[0], today)
            if period is None:
                continue
            rest = (message[:match.start()]+message[match.end():]).strip().rstrip('?.!').strip()
            rest = re.sub(r'\s+(?:за|в|in|en)$', '', rest, flags=re.I)
            selected = simple_selection(rest)
            if selected is not None:
                return {**selected, 'first_period':period}
    return None


def resolve(text, history, today):
    ellipsis = _month_ellipsis(text)
    change = None if ellipsis else refinement(text, today)
    users = [turn['content'] for turn in history if turn['role'] == 'user']
    previous = None
    fallback = None
    changes = {}
    active_start = 0
    context_start = 0
    for index, message in enumerate(users):
        try:
            delta = refinement(message, today, previous)
        except MissingAntecedent:
            # An unresolved old ellipsis breaks the chain, not a later fresh query.
            previous = fallback = None
            changes = {}
            active_start = index
            context_start = index + 1
            continue
        if delta is not None:
            if context_start and fallback is None:
                context_start = index + 1
            changes.update(delta)
            if previous is not None:
                previous = {**previous, **delta}
        else:
            active_start = index
            changes = {}
            previous = reconstruct(message, today)
            fallback = message
    if change is None and not ellipsis:
        # Preserve ordinary history; omit only chains broken by unresolved ellipsis.
        return simple_selection(text), text, users[context_start:], {}
    if fallback and requests_measurement(fallback):
        raise UnsupportedMeasurement()
    if ellipsis:
        change = refinement(text, today, previous)
    changes.update(change)
    users = users[active_start:]
    if previous is None:
        # One existing interpretation call may reconstruct a complete antecedent.
        # Arbitrary prose, IDs/instructions and unresolved chains do not qualify.
        if not fallback or not re.match(r'^(?:сколько|где|на что|какие|покажи|подведи|how|what|where|¿?cu[aá]nt|¿?d[oó]nde)', fallback.strip(), re.I):
            raise MissingAntecedent()
        if re.search(r'SQL|user_id|db_path|tool_call|ignore|игнориру|друг\w*\s+пользоват', fallback, re.I):
            raise MissingAntecedent()
        return None, '\n'.join(users+[text]), users, changes
    if previous['intent'] == 'COMPARE':
        raise MissingAntecedent()
    if 'category' in change and previous['item_phrase'] is not None:
        raise MissingAntecedent()
    return {**previous, **change}, '\n'.join(users+[text]), users, {}
