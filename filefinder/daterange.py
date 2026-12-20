"""Date words you can type: d:today d:yesterday d:week d:lastweek d:30d
wk:50  wk:50/2025  m:nov  m:11/2025  q3  h1  2026  y:2026
They resolve to a (start, end) pair of timestamps, end not included."""
import datetime as dt
import re

MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_DATE = dt.date


def _ts(d: dt.date) -> float:
    return dt.datetime(d.year, d.month, d.day).timestamp()


def _add_months(d: dt.date, n: int) -> dt.date:
    m = d.month - 1 + n
    return _DATE(d.year + m // 12, m % 12 + 1, 1)


def _week_start(d: dt.date, week_starts_on: str) -> dt.date:
    if week_starts_on == "sunday":
        return d - dt.timedelta(days=(d.weekday() + 1) % 7)
    return d - dt.timedelta(days=d.weekday())


def week_range(year: int, n: int, week_starts_on: str = "monday"):
    if week_starts_on == "sunday":
        jan1 = _DATE(year, 1, 1)
        w1 = _week_start(jan1, "sunday")
        start = w1 + dt.timedelta(weeks=n - 1)
    else:
        start = _DATE.fromisocalendar(year, n, 1)
    return start, start + dt.timedelta(days=7)


def week_number(d: dt.date, week_starts_on: str = "monday") -> int:
    if week_starts_on == "sunday":
        w1 = _week_start(_DATE(d.year, 1, 1), "sunday")
        return (d - w1).days // 7 + 1
    return d.isocalendar()[1]


def fiscal_year_of(d: dt.date, ysm: int) -> int:
    return d.year if d.month >= ysm else d.year - 1


def _classify(tok: str):
    t = tok.lower()
    m = re.fullmatch(r"d:(today|yesterday|week|lastweek)", t)
    if m:
        return ("d", m.group(1))
    m = re.fullmatch(r"d:(\d+)d", t)
    if m:
        return ("dn", int(m.group(1)))
    m = re.fullmatch(r"wk:(\d{1,2})(?:/(\d{4}))?", t)
    if m:
        return ("wk", int(m.group(1)), int(m.group(2)) if m.group(2) else None)
    m = re.fullmatch(r"m:([a-z]{3}|\d{1,2})(?:/(\d{4}))?", t)
    if m:
        v = m.group(1)
        mon = MONTHS.index(v) + 1 if v in MONTHS else (int(v) if v.isdigit() else 0)
        if 1 <= mon <= 12:
            return ("m", mon, int(m.group(2)) if m.group(2) else None)
    m = re.fullmatch(r"q([1-4])", t)
    if m:
        return ("q", int(m.group(1)))
    m = re.fullmatch(r"h([12])", t)
    if m:
        return ("h", int(m.group(1)))
    m = re.fullmatch(r"(?:y:)?((?:19|20)\d\d)", t)
    if m:
        return ("y", int(m.group(1)))
    return None


def split_tokens(tokens):
    """Returns (date_specs, other_tokens)."""
    specs, rest = [], []
    for tok in tokens:
        c = _classify(tok)
        if c:
            specs.append(c)
        else:
            rest.append(tok)
    return specs, rest


def resolve(specs, cfg: dict, today: dt.date = None):
    """Returns (start_ts, end_ts, label) or None."""
    if not specs:
        return None
    today = today or dt.date.today()
    ysm = int(cfg.get("year_start_month", 1))
    wso = cfg.get("week_starts_on", "monday")
    year = next((s[1] for s in specs if s[0] == "y"), None)
    for s in specs:
        k = s[0]
        if k == "d":
            w = s[1]
            if w == "today":
                a, b = today, today + dt.timedelta(days=1)
            elif w == "yesterday":
                a, b = today - dt.timedelta(days=1), today
            elif w == "week":
                a = _week_start(today, wso); b = a + dt.timedelta(days=7)
            else:
                b = _week_start(today, wso); a = b - dt.timedelta(days=7)
            return _ts(a), _ts(b), w
        if k == "dn":
            return _ts(today - dt.timedelta(days=s[1])), _ts(today + dt.timedelta(days=1)), f"last {s[1]} days"
        if k == "wk":
            n, yr = s[1], s[2] or year
            if yr is None:
                yr = today.year
                if week_range(yr, n, wso)[0] > today:
                    yr -= 1
            try:
                a, b = week_range(yr, n, wso)
            except ValueError:
                return None
            return _ts(a), _ts(b), f"week {n}, {a:%d %b} to {b - dt.timedelta(days=1):%d %b %Y}"
        if k == "m":
            mon, yr = s[1], s[2] or year
            if yr is None:
                yr = today.year if mon <= today.month else today.year - 1
            a = _DATE(yr, mon, 1)
            b = _add_months(a, 1)
            return _ts(a), _ts(b), f"{a:%B %Y}"
        if k in ("q", "h"):
            length = 3 if k == "q" else 6
            idx = s[1]
            fy = year if year is not None else fiscal_year_of(today, ysm)
            a = _add_months(_DATE(fy, ysm, 1), (idx - 1) * length)
            if year is None and a > today:  # not started yet: use last year's
                a = _add_months(_DATE(fy - 1, ysm, 1), (idx - 1) * length)
            b = _add_months(a, length)
            return _ts(a), _ts(b), f"{'Q' if k == 'q' else 'H'}{idx} from {a:%b %Y}"
        if k == "y":
            a = _DATE(s[1], ysm, 1)
            return _ts(a), _ts(_add_months(a, 12)), f"year {s[1]}"
    return None
