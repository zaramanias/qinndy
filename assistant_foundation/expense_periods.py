"""Small RU/ES/EN calendar mapper. Dates computed by backend, not LLM math."""
from datetime import date, timedelta
import re
from .evidence_reader import _date_range


class PeriodError(ValueError):pass


MONTHS = (
    r'январ\w*|january|enero', r'феврал\w*|february|febrero',
    r'март(?:а|е|у|ом)?|march|marzo', r'апрел\w*|april|abril',
    r'май|мая|мае|may|mayo', r'июн\w*|june|junio',
    r'июл\w*|july|julio', r'август\w*|august|agosto',
    r'сентябр\w*|september|septiembre', r'октябр\w*|october|octubre',
    r'ноябр\w*|november|noviembre', r'декабр\w*|december|diciembre',
)


def _next_month(year,month):
    return date(year+int(month==12),month%12+1,1)


def map_period(kind, phrase, today):
    text = phrase.strip().casefold()
    warnings = []
    try:
        if kind == 'RANGE':
            tokens = re.findall(r'(?<!\d)\d{4}-\d{2}-\d{2}(?!\d)',text)
            if len(tokens) != 2:raise ValueError()
            start,end = map(date.fromisoformat,tokens)
            # Explicit [a,b) is exclusive; natural from/to/by ranges are inclusive.
            exclusive = re.fullmatch(r'\[\d{4}-\d{2}-\d{2},\s*\d{4}-\d{2}-\d{2}\)',text) or re.search(r'не включая|before|exclusive|sin incluir',text)
            if not exclusive:
                end += timedelta(days=1)
        elif kind == 'MONTH':
            numeric = re.fullmatch(r'(\d{4})-(\d{2})',text)
            if numeric:
                year,month = map(int,numeric.groups())
            else:
                hits = [i+1 for i,p in enumerate(MONTHS) if re.search(r'(?<!\w)(?:'+p+r')(?!\w)',text)]
                if len(hits) != 1:raise ValueError()
                years = re.findall(r'(?<!\d)(?:19|20)\d{2}(?!\d)',text)
                if len(years)>1:raise ValueError()
                year,month = int(years[0]) if years else today.year,hits[0]
                if not years:warnings.append('YEAR_ASSUMED_FROM_BACKEND_DATE')
            start,end = date(year,month,1),_next_month(year,month)
        elif kind == 'YEAR':
            if not re.fullmatch(r'(?:19|20)\d{2}',text):raise ValueError()
            start,end = date(int(text),1,1),date(int(text)+1,1,1)
        elif kind in ('THIS_MONTH','LAST_MONTH'):
            pattern = r'(?:эт\w*\s+месяц\w*|this month|este mes)' if kind=='THIS_MONTH' else r'(?:прошл\w*\s+месяц\w*|^в прошлом$|last month|mes pasado)'
            if not re.search(pattern,text):raise ValueError()
            start = date(today.year,today.month,1)
            if kind=='LAST_MONTH':
                end=start
                start=(start-timedelta(days=1)).replace(day=1)
            else:end=_next_month(today.year,today.month)
        elif kind in ('THIS_WEEK','LAST_WEEK'):
            pattern = r'(?:этой|эту)\s+недел\w*|this week|esta semana' if kind == 'THIS_WEEK' else r'прошл\w*\s+недел\w*|last week|semana pasada'
            if not re.search(pattern,text):raise ValueError()
            start = today - timedelta(days=today.weekday())
            if kind == 'LAST_WEEK':start -= timedelta(days=7)
            end = start + timedelta(days=7)
        elif kind in ('TODAY','YESTERDAY'):
            pattern = r'сегодня|today|hoy' if kind=='TODAY' else r'вчера|yesterday|ayer'
            if not re.fullmatch(pattern,text):raise ValueError()
            start=today-timedelta(days=int(kind=='YESTERDAY'))
            end=start+timedelta(days=1)
        elif kind=='LAST_DAYS':
            match=re.fullmatch(r'(?:последн\w*\s+(\d+)\s+д\w*|(?:last|past)\s+(\d+)\s+days?|últimos?\s+(\d+)\s+días?)',text)
            if not match:raise ValueError()
            days=int(next(x for x in match.groups() if x is not None))
            if not 1<=days<=366:raise ValueError()
            end=today+timedelta(days=1)
            start=end-timedelta(days=days)
        else:raise ValueError()
        _date_range(start.isoformat(),end.isoformat())
        return start.isoformat(),end.isoformat(),warnings
    except (ValueError,TypeError,OverflowError):
        raise PeriodError('period_requires_clarification') from None
