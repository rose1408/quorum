"""Evidence-based data quality for candle datasets, and the gate that keeps unqualified data out of strategy validation.

Every gap is assigned exactly one class. Only classes backed by the session calendar or by recorded PRIMARY / OWNER_CONFIRMED evidence
are accepted. Nothing is interpolated, filled or assumed: an unexplained gap stays unexplained and disqualifies every window that
spans it. `qualified_from` is the first bar after the last unresolved defect, so research may use the clean tail but never a window that
crosses a defect."""
from __future__ import annotations

from . import market_calendar as cal

ACCEPTED_GRADES = ("PRIMARY", "OWNER_CONFIRMED")
# classes that do not disqualify a window
ACCEPTED = ("DAILY_BREAK", "WEEKEND", "EVIDENCED_CLOSURE")
MIN_QUALIFIED_BARS = 1000

EVIDENCE_SCHEMA = [
    """CREATE TABLE IF NOT EXISTS lab_calendar_evidence(
        evidence_id TEXT PRIMARY KEY, symbol TEXT NOT NULL, provider TEXT NOT NULL,
        closed_from INTEGER NOT NULL, reopen_at INTEGER NOT NULL, kind TEXT NOT NULL,
        source_url TEXT NOT NULL, grade TEXT NOT NULL, note TEXT, recorded_at INTEGER NOT NULL, recorded_by TEXT NOT NULL)""",
    """CREATE TRIGGER IF NOT EXISTS lab_calendar_evidence_no_update BEFORE UPDATE ON lab_calendar_evidence
       BEGIN SELECT RAISE(ABORT,'calendar evidence is append-only'); END""",
    """CREATE TRIGGER IF NOT EXISTS lab_calendar_evidence_no_delete BEFORE DELETE ON lab_calendar_evidence
       BEGIN SELECT RAISE(ABORT,'calendar evidence is append-only'); END""",
]


def _evidenced(evidence, a, b):
    """True when an accepted-grade evidence record covers the whole closed interval from the bar after a to the reopening bar b."""
    for e in evidence:
        if e["grade"] in ACCEPTED_GRADES and e["closed_from"] <= a and b <= e["reopen_at"]:
            return e
    return None


def assess(candles, symbol, provider, tf, now, evidence=(), repairs=(), events=()):
    """candles: objects with .ts .open .high .low .close, ascending. evidence/repairs/events: rows from lab_calendar_evidence,
    quorum_v12_repairs and quorum_system_events (dict-like). Returns a JSON-serialisable report."""
    calendar = cal.calendar_for(symbol, provider)
    rules = cal.rules(calendar) if calendar else None
    assignment = cal.assignment_for(symbol, provider)
    gaps, defects = [], []          # defects: (epoch of first bar after the defect, description) that disqualify earlier windows
    counts = {}

    def note(kind):
        counts[kind] = counts.get(kind, 0) + 1

    for c in candles:
        if c.ts % tf:
            note("OFF_GRID_TIMESTAMP")
            defects.append((c.ts, "OFF_GRID_TIMESTAMP"))
        if not (c.low <= min(c.open, c.close) and c.high >= max(c.open, c.close) and c.low > 0):
            note("INVALID_OHLC")
            defects.append((c.ts, "INVALID_OHLC"))
        if rules and not rules.is_open(c.ts):
            note("BAR_INSIDE_CLOSED_TIME")
            defects.append((c.ts, "BAR_INSIDE_CLOSED_TIME"))
    repaired_empty = {(r["from_epoch"], r["end_epoch"]): r for r in repairs if "EMPTY" in str(r["status"]) or str(r["status"]) == "PROVIDER_HAS_NO_DATA"}
    for a, b in zip(candles, candles[1:]):
        if b.ts <= a.ts:
            note("NON_MONOTONIC")
            defects.append((b.ts, "NON_MONOTONIC"))
            continue
        if b.ts - a.ts == tf:
            continue
        missing = (b.ts - a.ts) // tf - 1
        g = {"from": a.ts + tf, "to": b.ts, "bars": missing}
        verdict = rules.classify_gap(a.ts, b.ts, tf) if rules else "MISSING"
        if verdict == "CLOSURE":
            g["class"] = rules.closure_kind(a.ts, tf)
        elif verdict == "MISMATCH":
            g["class"] = "TIMESTAMP_OR_CALENDAR_MISMATCH"
        else:
            ev = _evidenced(evidence, a.ts, b.ts)
            if ev:
                g["class"] = "EVIDENCED_CLOSURE"
                g["evidence"] = {"kind": ev["kind"], "grade": ev["grade"], "source": ev["source_url"]}
            else:
                hit = [r for (f, e), r in repaired_empty.items() if f >= g["from"] and f < g["to"]]
                near = [e for e in events if e["event_type"] == "COLLECTION_ERROR" and str(e["component"]).startswith(symbol + ":")
                        and a.ts - 600 <= e["created_at"] <= b.ts + 600]
                if hit:
                    g["class"] = "PROVIDER_HAS_NO_DATA"        # repair asked the provider; it returned nothing. Still a hole.
                    g["repair_attempts"] = len(hit)
                else:
                    g["class"] = "UNEXPLAINED_MISSING"
                if near:
                    g["nearby_collection_errors"] = len(near)    # context only; never treated as an explanation
        note(g["class"])
        gaps.append(g)
        if g["class"] not in ACCEPTED:
            defects.append((b.ts, g["class"]))
    unresolved = sorted(defects)
    qualified_from = (unresolved[-1][0] if unresolved else (candles[0].ts if candles else None))
    qualified_bars = sum(1 for c in candles if qualified_from is not None and c.ts >= qualified_from)
    if not candles:
        verdict, reason = "NOT_QUALIFIED", "NO_DATA"
    elif not unresolved:
        verdict, reason = ("QUALIFIED", "ALL_GAPS_EXPLAINED") if len(candles) >= MIN_QUALIFIED_BARS else ("NOT_QUALIFIED", "TOO_FEW_BARS")
    elif qualified_bars >= MIN_QUALIFIED_BARS:
        verdict, reason = "QUALIFIED_TAIL_ONLY", "DEFECTS_BEFORE_QUALIFIED_FROM"
    else:
        verdict, reason = "NOT_QUALIFIED", "UNRESOLVED_DEFECTS_AND_TAIL_TOO_SHORT"
    return {
        "calendar": calendar or "none (no evidence-backed session calendar for this provider; every gap must be explained by evidence)",
        "calendar_evidence": ({"grade": assignment["grade"], "valid_from": assignment["valid_from"], "note": assignment["evidence"]} if assignment else None),
        "bars": len(candles), "first": candles[0].ts if candles else None, "last": candles[-1].ts if candles else None,
        "age_seconds": (now - candles[-1].ts) if candles else None,
        "classes": counts, "gaps": gaps[-40:], "gap_total": len(gaps),
        "unresolved_defects": [{"at": t, "kind": k} for t, k in unresolved[-20:]], "unresolved_total": len(unresolved),
        "qualified_from": qualified_from, "qualified_bars": qualified_bars, "min_qualified_bars": MIN_QUALIFIED_BARS,
        "verdict": verdict, "reason": reason,
    }


def qualified_candles(candles, report):
    """The only slice of a dataset that strategy validation may use; empty when the dataset is not qualified."""
    if report["verdict"] not in ("QUALIFIED", "QUALIFIED_TAIL_ONLY"):
        return []
    start = report["qualified_from"]
    return [c for c in candles if c.ts >= start]
