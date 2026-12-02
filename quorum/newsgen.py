"""A rough news calendar for backtests when you have no real history.

It covers the two biggest scheduled US releases for gold and the index:
- Non-Farm Payrolls: first Friday of the month, 8:30 New York time. The real schedule sometimes moves a week
  (holidays, a late reference week, the 2025 shutdown), so a few dates will be off by days.
- FOMC rate decisions: 2:00pm New York time on the second day of each meeting. Dates come from the Federal Reserve's
  published calendars, December 2023 to December 2026. Add later years to FOMC_DECISIONS by hand.

It does not contain CPI, jobless claims, or surprise events, so a backtest on it misses many moves.
A real exported calendar is better; this is a first look.
"""
import calendar
import time
from datetime import date, timedelta

FOMC_DECISIONS = (
    "2023-12-13", "2024-01-31", "2024-03-20", "2024-05-01", "2024-06-12", "2024-07-31", "2024-09-18", "2024-11-07",
    "2024-12-18", "2025-01-29", "2025-03-19", "2025-05-07", "2025-06-18", "2025-07-30", "2025-09-17", "2025-10-29",
    "2025-12-10", "2026-01-28", "2026-03-18", "2026-04-29", "2026-06-17", "2026-07-29", "2026-09-16", "2026-10-28",
    "2026-12-09",
)


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(6 - first.weekday()) % 7 + 7 * (n - 1))


def new_york_offset_hours(d: date, hour: float = 12.0) -> int:
    """-4 during US daylight saving (second Sunday of March to first Sunday of November), else -5."""
    start, end = _nth_sunday(d.year, 3, 2), _nth_sunday(d.year, 11, 1)
    return -4 if start <= d < end else -5


def _utc(d: date, hour: int, minute: int) -> int:
    return calendar.timegm((d.year, d.month, d.day, hour, minute, 0)) - new_york_offset_hours(d) * 3600


def first_friday(year: int, month: int) -> date:
    d = date(year, month, 1)
    return d + timedelta(days=(4 - d.weekday()) % 7)


def generate(start: date, end: date) -> list:
    """(utc timestamp, name, impact 1-3) rows between two dates, oldest first."""
    rows = []
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        d = first_friday(y, m)
        if start <= d <= end:
            rows.append((_utc(d, 8, 30), "Non-Farm Employment Change", 3))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    for text in FOMC_DECISIONS:
        d = date.fromisoformat(text)
        if start <= d <= end:
            rows.append((_utc(d, 14, 0), "FOMC Rate Decision", 3))
    return sorted(rows)


def write_csv(path: str, rows: list) -> None:
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write("time,event,impact\n")
        for ts, name, impact in rows:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S', time.gmtime(ts))},{name},{'high' if impact >= 3 else 'medium'}\n")
