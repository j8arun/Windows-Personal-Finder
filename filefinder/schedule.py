"""'daily 19:15', 'weekly fri 19:30', 'hourly', 'manual'"""
import datetime as dt

DOW = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def parse(spec: str):
    parts = (spec or "manual").lower().split()
    kind = parts[0]
    if kind == "manual":
        return ("manual", None, None)
    if kind == "hourly":
        return ("hourly", None, None)
    if kind == "daily" and len(parts) == 2:
        h, m = parts[1].split(":")
        return ("daily", None, dt.time(int(h), int(m)))
    if kind == "weekly" and len(parts) == 3 and parts[1][:3] in DOW:
        h, m = parts[2].split(":")
        return ("weekly", DOW.index(parts[1][:3]), dt.time(int(h), int(m)))
    raise ValueError(f"Cannot read schedule '{spec}'. Use 'daily 19:15', 'weekly fri 19:30', 'hourly' or 'manual'.")


def last_occurrence(spec: str, now: dt.datetime):
    kind, dow, t = parse(spec)
    if kind == "manual":
        return None
    if kind == "hourly":
        return now.replace(minute=0, second=0, microsecond=0)
    today = now.replace(hour=t.hour, minute=t.minute, second=0, microsecond=0)
    if kind == "daily":
        return today if today <= now else today - dt.timedelta(days=1)
    back = (now.weekday() - dow) % 7
    cand = today - dt.timedelta(days=back)
    return cand if cand <= now else cand - dt.timedelta(days=7)


def is_due(spec: str, last_run_ts, now: dt.datetime, run_missed: bool = True) -> bool:
    try:
        occ = last_occurrence(spec, now)
    except ValueError:
        return False
    if occ is None:
        return False
    if last_run_ts is None:
        return True  # first ever scan
    if last_run_ts >= occ.timestamp():
        return False
    if not run_missed:
        return (now - occ).total_seconds() < 1800
    return True
