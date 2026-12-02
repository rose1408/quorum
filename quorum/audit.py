"""Trade-by-trade listing of one strategy on one file, to compare against a TradingView chart.

`python -m quorum signals FILE --family xau_fusion --since 2026-01-01` prints each trade the strategy would
take: the signal candle's time (the same bar TradingView puts its BUY or SELL label on), the side, the
prices, and how it ended. It is the way to check a port against the original script by eye.
"""
from __future__ import annotations

import csv
import io
import time
from typing import Optional

from .agents import MarketObserver
from .agents.families import make_strategy
from .agents.strategy_analyst import Context
from .backtest import NO_COSTS, CostModel, Prefix, risk_of, walk
from .clock import format_local


def _utc(ts: int) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.gmtime(ts))


def trade_log(candles: list, family: str, params: Optional[dict] = None, costs: CostModel = NO_COSTS,
              since: Optional[int] = None, until: Optional[int] = None, show_offset_hours: float = 8.0,
              warmup: int = 60) -> list:
    """One dict per trade. `since` and `until` limit when NEW trades may start (unix seconds), like a date filter."""
    strategy = make_strategy(family, params, Context())
    observer = MarketObserver()
    first = warmup
    if since is not None:
        first = max(warmup, next((i for i, c in enumerate(candles) if c.ts >= since), len(candles)))
    last = len(candles) - 1
    if until is not None:
        last = min(last, next((i for i, c in enumerate(candles) if c.ts > until), len(candles)) - 1)
    rows, i = [], first
    while i < last:
        p = strategy.signal("X", Prefix(candles, i + 1), observer)
        if p is None or risk_of(p) <= 0:
            i += 1
            continue
        out = walk(p, candles, i + 1, costs)
        if out is None:
            break
        r, j = out
        rows.append({
            "signal_time_utc": _utc(candles[i].ts), "signal_time_local": format_local(candles[i].ts, show_offset_hours),
            "side": p.side.value, "entry": round(p.entry, 5), "stop": round(p.stop, 5),
            "first_target": round(p.tp1, 5) if p.tp1 is not None else "", "risk": round(risk_of(p), 5),
            "exit_time_utc": _utc(candles[j].ts), "bars_held": j - i, "r": round(r, 3), "note": p.rationale})
        i = j + 1
    return rows


def render_log(rows: list, as_csv: bool = False) -> str:
    if not rows:
        return "no trades in that range\n"
    if as_csv:
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
        return buf.getvalue()
    head = f"{'signal candle (UTC)':<18} {'local':<14} {'side':<5} {'entry':>10} {'stop':>10} {'1st target':>10} {'exit (UTC)':<17} {'bars':>4} {'R':>6}"
    lines = [head, "-" * len(head)]
    for r in rows:
        lines.append(f"{r['signal_time_utc']:<18} {r['signal_time_local']:<14} {r['side']:<5} {r['entry']:>10} {r['stop']:>10} "
                     f"{r['first_target']:>10} {r['exit_time_utc']:<17} {r['bars_held']:>4} {r['r']:>+6.2f}")
    total = sum(r["r"] for r in rows)
    lines.append(f"{len(rows)} trades, {total:+.1f}R in total")
    return "\n".join(lines) + "\n"
