"""Step Index regime family (step-regime-v1): a NEW, separate, bounded and pre-registered candidate family for Step Index.

Why it exists. The original Step Index family (step-discovery-v1: five indicator templates, 60 candidates) has had every candidate
registered, tested and rejected, so its rounds correctly report FAMILY_EXHAUSTED. Candidate identity does not depend on the data, so more
data never reopens it, and nothing here resets, edits or retests it. This module adds different LOGIC, not more parameters of the same logic:
  trend_pullback  trend continuation: enter with a slow-EMA trend after a pullback to a fast EMA has ended
  range_fade      mean reversion, allowed only in a low-efficiency (choppy) regime
  squeeze_break   breakout, allowed only after range compression (Step Index volatility is near constant, so compression is measured on the range, not ATR)
  exhaustion      momentum exhaustion: fade a stretched move once the bar reverses
  regime_switch   hybrid: trend continuation when the efficiency ratio is high, band fade when it is low
Every candidate goes through the SAME gates as every other discovery: training screen, parameter-neighbour check, one holdout look per round
with the shared multiple-testing penalty (the look counter is global), spread and slippage stress, and the two timing nulls. The holdout
rules (spent holdouts, embargo, fresh-bar minimum) are enforced by discovery_round and are unchanged. Nothing is tuned after a result;
the pool below is the entire search space. Step Index is a synthetic index; a pass would be exploratory evidence only.
"""
from __future__ import annotations
from dataclasses import dataclass

from .step_discovery import random_entry_stop_pvalue as stop_null  # same stop-aware timing null (uses the candidate's own ATR stop/target)

FAMILY = "step-regime-v1"
MAX_TOTAL = 30
SYMBOLS = ("STEP_INDEX",)
EXITS = ((2.0, 1.0), (3.0, 2.0))            # ATR multiple for the stop, reward:risk for the target (two pre-registered pairs)

PARAMS = {
    "trend_pullback": ((50, 10), (100, 20), (200, 20)),    # (slow EMA, fast EMA)
    "range_fade": ((20, 0.3, 2.0), (30, 0.3, 2.0), (30, 0.2, 2.5)),   # (lookback, max efficiency ratio, band width in sigma)
    "squeeze_break": ((20, 0.8), (40, 0.8), (40, 0.6)),    # (breakout lookback, range-width compression ratio vs its 50-bar average)
    "exhaustion": ((6, 2.5, 75), (12, 3.0, 80), (12, 2.5, 70)),   # (move length, move in ATRs, RSI extreme)
    "regime_switch": ((20, 0.35), (30, 0.35), (30, 0.5)),  # (lookback, efficiency-ratio threshold)
}


def _er(n):
    """Kaufman efficiency ratio over n bars: net move / path length (1 = straight line, near 0 = noise)."""
    return (f"chg = math.abs(ta.change(close))\npath = ta.sma(chg, {n}) * {n}\n"
            f"er = path > 0 ? math.abs(close - close[{n}]) / path : 0.0\n")


def _signals(template, p):
    if template == "trend_pullback":
        slow, fast = p
        pre = f"es = ta.ema(close, {slow})\nef = ta.ema(close, {fast})\n"
        up, dn = "es > es[5] and close[1] < ef[1] and close > ef", "es < es[5] and close[1] > ef[1] and close < ef"
    elif template == "range_fade":
        n, er_max, k = p
        pre = _er(n) + f"bm = ta.sma(close, {n})\nbs = ta.stdev(close, {n})\n"
        up, dn = f"er < {er_max} and close < bm - {k} * bs", f"er < {er_max} and close > bm + {k} * bs"
    elif template == "squeeze_break":
        n, ratio = p
        # Compression = the recent range (in ATRs) is narrow against its own 50-bar average; breakout = close beyond that range.
        pre = (f"hh = ta.highest(high, {n})[1]\nll = ta.lowest(low, {n})[1]\nrw = (hh - ll) / math.max(atr, 0.0001)\n"
               f"base = ta.sma(rw, 50)\nsq = rw < base * {ratio}\n")
        up, dn = "sq and close > hh", "sq and close < ll"
    elif template == "exhaustion":
        n, k, rsi_x = p
        pre = f"r = ta.rsi(close, 14)\nmv = ta.change(close, {n})\n"
        up, dn = f"mv < -{k} * atr and r < {100 - rsi_x} and close > open", f"mv > {k} * atr and r > {rsi_x} and close < open"
    elif template == "regime_switch":
        n, thr = p
        pre = _er(n) + f"hh = ta.highest(high, {n})[1]\nll = ta.lowest(low, {n})[1]\nbm = ta.sma(close, {n})\nbs = ta.stdev(close, {n})\n"
        up = f"(er >= {thr} and close > hh) or (er < {thr} and close < bm - 2.0 * bs)"
        dn = f"(er >= {thr} and close < ll) or (er < {thr} and close > bm + 2.0 * bs)"
    else:
        raise ValueError(template)
    return pre, up, dn


@dataclass(frozen=True)
class Candidate:
    template: str
    params: tuple
    sl: float
    rr: float
    floor: float = 0.8      # Step Index minimum stop/target distance in price units (8 pips), passed in by the round

    @property
    def label(self):
        return f"{self.template}{list(self.params)} stop={self.sl}ATR rr={self.rr}"

    def source(self):
        pre, long_sig, short_sig = _signals(self.template, self.params)
        floor = self.floor
        return (f"//@version=5\nstrategy(\"SR {self.label}\", overlay=true, process_orders_on_close=true)\n"
                f"// Quorum Step Index regime candidate ({FAMILY}). Exploratory research only; Step Index is synthetic.\n"
                f"atr = ta.atr(14)\n{pre}longSig = {long_sig}\nshortSig = {short_sig}\nvar float sd = na\nvar float td = na\n"
                f"if strategy.position_size == 0 and atr > 0\n"
                f"    if longSig\n        sd := math.max(atr * {self.sl}, {floor})\n        td := math.max(sd * {self.rr}, {floor})\n        strategy.entry(\"L\", strategy.long)\n"
                f"    else if shortSig\n        sd := math.max(atr * {self.sl}, {floor})\n        td := math.max(sd * {self.rr}, {floor})\n        strategy.entry(\"S\", strategy.short)\n"
                f"if strategy.position_size > 0\n    strategy.exit(\"XL\", from_entry=\"L\", stop=strategy.position_avg_price - sd, limit=strategy.position_avg_price + td)\n"
                f"if strategy.position_size < 0\n    strategy.exit(\"XS\", from_entry=\"S\", stop=strategy.position_avg_price + sd, limit=strategy.position_avg_price - td)\n")


def pool(floor=0.8):
    """Deterministic, bounded pool in a fixed order: 5 templates x 3 parameter sets x 2 exit pairs = 30 candidates."""
    return [Candidate(t, p, sl, rr, floor) for t in sorted(PARAMS) for p in PARAMS[t] for sl, rr in EXITS][:MAX_TOTAL]


def neighbours(c):
    """Same template with one thing changed: another parameter set or the other exit pair."""
    out = [Candidate(c.template, p, c.sl, c.rr, c.floor) for p in PARAMS[c.template] if p != c.params]
    out += [Candidate(c.template, c.params, sl, rr, c.floor) for sl, rr in EXITS if (sl, rr) != (c.sl, c.rr)]
    return out


NULL_LIMITATIONS = (
    "Both nulls are TIMING nulls with a fixed side mix. They do not test the regime filter, the entry logic or the choice of template.",
    "The first null ignores stops entirely; the second applies the candidate's own stops and targets with stop-first tie-breaking.",
    "Bars within a holdout are serially dependent and random entries may overlap, so p-values are approximate, not exact.",
    "A small p-value is exploratory evidence on one holdout window, not proof of an edge or of future profit. Step Index is synthetic.",
)
