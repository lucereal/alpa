"""US equity regular-session helpers (America/New_York)."""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
RTH_OPEN = time(9, 30)
RTH_CLOSE = time(16, 0)


def most_recent_trading_day(now: Optional[datetime] = None) -> date:
    """Weekday heuristic: before 09:30 ET use the previous weekday; weekends roll back."""
    now = now or datetime.now(timezone.utc)
    local = now.astimezone(ET)
    d = local.date()
    if local.timetz().replace(tzinfo=None) < RTH_OPEN:
        d -= timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


def previous_trading_day(d: date) -> date:
    x = d - timedelta(days=1)
    while x.weekday() >= 5:
        x -= timedelta(days=1)
    return x


def session_bounds(day: date, *, start: Optional[time] = None, end: Optional[time] = None) -> tuple[datetime, datetime]:
    open_t = start or RTH_OPEN
    close_t = end or RTH_CLOSE
    start_dt = datetime.combine(day, open_t, tzinfo=ET).astimezone(timezone.utc)
    end_dt = datetime.combine(day, close_t, tzinfo=ET).astimezone(timezone.utc)
    return start_dt, end_dt


def parse_day(value: Optional[str], now: Optional[datetime] = None) -> date:
    if not value:
        return most_recent_trading_day(now)
    return date.fromisoformat(value[:10])
