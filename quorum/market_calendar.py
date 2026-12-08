"""Session calendar NY17-v1 for gold and US30 on the Biquote feed (Python port of cloud/session-calendar.mjs).

The daily break (17:00-18:00 New York) and the weekend (Friday 17:00 to Sunday 18:00 New York) follow US daylight saving. The calendar does
NOT know holidays or early closes: a gap it cannot explain is MISSING, never silently bridged. tests/test_market_calendar.py compares this
port against the JavaScript implementation, which is the one the Worker uses."""
from __future__ import annotations
import datetime as _dt

VERSION = "NY17-v1"
H, D = 3600, 86400


def _js_dow(day_index: int) -> int:
    return (day_index + 4) % 7          # 1970-01-01 was a Thursday; 0 = Sunday like JavaScript's getUTCDay


def ny_offset(t: int) -> int:
    y = _dt.datetime.fromtimestamp(t, _dt.timezone.utc).year

    def nth_sunday(month: int, n: int) -> int:
        first = (_dt.date(y, month, 1).weekday() + 1) % 7
        return 1 + ((7 - first) % 7) + (n - 1) * 7
    start = int(_dt.datetime(y, 3, nth_sunday(3, 2), 7, tzinfo=_dt.timezone.utc).timestamp())
    end = int(_dt.datetime(y, 11, nth_sunday(11, 1), 6, tzinfo=_dt.timezone.utc).timestamp())
    return -4 * H if start <= t < end else -5 * H


def _parts(t: int):
    local = t + ny_offset(t)
    day_start = (local // D) * D
    return _js_dow(local // D), local - day_start, day_start


def _to_utc(local_seconds: int) -> int:
    for off in (-4 * H, -5 * H):
        u = local_seconds - off
        if u + ny_offset(u) == local_seconds:
            return u
    return local_seconds + 5 * H


def is_open(t: int) -> bool:
    dow, sec, _ = _parts(t)
    if dow == 6:
        return False
    if dow == 0:
        return sec >= 18 * H
    if dow == 5:
        return sec < 17 * H
    return not (17 * H <= sec < 18 * H)


def open_at_or_after(t: int) -> int:
    if is_open(t):
        return t
    dow, _sec, day_start = _parts(t)
    if dow == 6:
        target = day_start + D + 18 * H
    elif dow == 0:
        target = day_start + 18 * H
    elif dow == 5:
        target = day_start + 2 * D + 18 * H
    else:
        target = day_start + 18 * H
    return _to_utc(target)


def next_bar(e: int, tf: int) -> int:
    x = open_at_or_after(e + tf)
    return -(-x // tf) * tf


def classify_gap(a: int, b: int, tf: int) -> str:
    """CONTIGUOUS, CLOSURE (the calendar explains it), MISSING (it expects a bar), or MISMATCH (a bar sits inside modelled closed time)."""
    if b == a + tf:
        return "CONTIGUOUS" if is_open(b) else "MISMATCH"
    expected = next_bar(a, tf)
    if expected == b:
        return "CLOSURE"
    return "MISSING" if expected < b else "MISMATCH"


def closure_kind(a: int, tf: int) -> str:
    """For a CLOSURE gap that starts after bar a: WEEKEND when it spans a Friday close, otherwise the DAILY_BREAK."""
    dow, _sec, _ = _parts(a + tf)
    return "WEEKEND" if dow in (5, 6, 0) else "DAILY_BREAK"


class _NY17:
    """The NY17-v1 rules behind the generic calendar interface used by data qualification."""
    version = VERSION
    is_open = staticmethod(is_open)
    classify_gap = staticmethod(classify_gap)
    closure_kind = staticmethod(closure_kind)


# Calendar rule sets by version. A version is immutable: a changed schedule gets a NEW version, never an edit in place.
CALENDARS = {VERSION: _NY17}

# Which provider feed a calendar may be applied to. A calendar describes ONE provider's published or observed session; it is never a
# default. An assignment needs a calendar version, the exact provider id and symbols, a validity window, and primary-grade evidence.
# Exness, Coinbase, Binance and owner-uploaded feeds have NO assignment, so every gap in them needs its own evidence (fail closed).
EVIDENCE_GRADES = ("PRIMARY", "OWNER_CONFIRMED", "OBSERVED")
ASSIGNMENTS = (
    {"provider": "BIQUOTE_AGGREGATE", "symbols": ("XAUUSD", "US30"), "calendar": VERSION,
     "valid_from": "2026-12-07T00:00:00Z", "valid_to": None, "grade": "OBSERVED",
     "evidence": "docs/AUDIT_LEDGER.md Stage 14: CME Globex schedule used as the model; daily breaks and Sunday reopen matched the collected Biquote "
                 "bars on 2026-12-01..07. The Friday close is NOT yet verified. Holidays and early closes are not modelled."},
)


def _check_assignment(a):
    if a["calendar"] not in CALENDARS:
        raise ValueError(f"unknown calendar {a['calendar']}")
    if a["grade"] not in EVIDENCE_GRADES or not str(a.get("evidence", "")).strip():
        raise ValueError("a provider calendar assignment needs graded evidence")
    if not a["provider"] or not a["symbols"] or not a.get("valid_from"):
        raise ValueError("assignment needs provider, symbols and validity start")


for _a in ASSIGNMENTS:
    _check_assignment(_a)


def assignment_for(symbol: str, provider: str):
    """The evidence-backed assignment covering this exact (provider, symbol), or None. Providers are matched exactly."""
    for a in ASSIGNMENTS:
        if a["provider"] == provider and symbol in a["symbols"]:
            return a
    return None


def calendar_for(symbol: str, provider: str):
    a = assignment_for(symbol, provider)
    return a["calendar"] if a else None


def rules(version: str):
    return CALENDARS[version]
