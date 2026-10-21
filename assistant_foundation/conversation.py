"""Bounded user-turn reconstruction. Assistant prose is never an authority.

No DB access, numeric facts or persistent state. At most the existing interpretation call.
Unsupported/ambiguous prior requests break the chain rather than reviving stale filters.
"""
import re
from .expense_language import simple_selection, resolve_category_phrase, requests_measurement
from .expense_periods import map_period, PeriodError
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


def refinement(text, today):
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
        return selected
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
    change = refinement(text, today)
    users = [turn['content'] for turn in history if turn['role'] == 'user']
    if change is None:
        return simple_selection(text), text, users, {}
    previous = None
    fallback = None
    changes = {}
    active_start = 0
    for index, message in enumerate(users):
        delta = refinement(message, today)
        if delta is not None:
            changes.update(delta)
            if previous is not None:
                previous = {**previous, **delta}
        else:
            active_start = index
            changes = {}
            previous = reconstruct(message, today)
            fallback = message
    if fallback and requests_measurement(fallback):
        raise UnsupportedMeasurement()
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
