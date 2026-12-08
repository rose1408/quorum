"""Coinbase (BTC-USD) and Binance (BTCUSDT) candle adapters.

Parsing and validation only: no network. USD and USDT are different instruments with different providers and are
never merged or converted. Rows are validated, aligned to the timeframe, de-duplicated and only completed bars are kept.
Request planners only describe small, bounded requests; nothing here bulk-downloads.
"""
from __future__ import annotations

from types import SimpleNamespace

COINBASE = {"provider": "COINBASE", "symbol": "BTC-USD", "quote": "USD", "max_rows": 300}
BINANCE = {"provider": "BINANCE", "symbol": "BTCUSDT", "quote": "USDT", "max_rows": 1000}
GRANULARITY = {300: 300, 900: 900}
BINANCE_INTERVAL = {300: "5m", 900: "15m"}


class CandleError(ValueError):
    pass


def _ohlc_ok(o, h, l, c, v):
    return all(x == x for x in (o, h, l, c, v)) and min(o, h, l, c) > 0 and v >= 0 and h >= max(o, c, l) and l <= min(o, c, h)


def _finish(rows, tf, now, label):
    rows.sort(key=lambda r: r[0])
    out, seen, bad = [], set(), 0
    for t, o, h, l, c, v in rows:
        if t % tf:
            raise CandleError("%s: bar time %d is not aligned to %ds" % (label, t, tf))
        if t in seen:
            bad += 1                    # duplicate bar time: keep the first, count it
            continue
        seen.add(t)
        if not _ohlc_ok(o, h, l, c, v):
            raise CandleError("%s: invalid OHLCV at %d" % (label, t))
        if t + tf > now:
            continue                    # still forming
        out.append(SimpleNamespace(ts=t, open=o, high=h, low=l, close=c, volume=v))
    return out, {"rows": len(rows), "duplicates": bad, "dropped_forming": len(rows) - bad - len(out), "gap_filling": "none"}


def parse_coinbase(rows, tf, now):
    """Coinbase rows are [time, low, high, open, close, volume], newest first."""
    if tf not in GRANULARITY:
        raise CandleError("unsupported timeframe")
    parsed = []
    for r in rows:
        if len(r) < 6:
            raise CandleError("coinbase row needs 6 fields")
        t, lo, hi, o, c, v = r[:6]
        parsed.append((int(t), float(o), float(hi), float(lo), float(c), float(v)))
    candles, rep = _finish(parsed, tf, now, "coinbase")
    return candles, dict(rep, **{k: COINBASE[k] for k in ("provider", "symbol", "quote")})


def parse_binance(rows, tf, now):
    """Binance klines: [open_ms, o, h, l, c, volume, close_ms, ...]. Times are UTC milliseconds."""
    if tf not in BINANCE_INTERVAL:
        raise CandleError("unsupported timeframe")
    parsed = []
    for r in rows:
        if len(r) < 7:
            raise CandleError("binance row needs at least 7 fields")
        if int(r[0]) % 1000:
            raise CandleError("binance open time is not a whole second")
        parsed.append((int(r[0]) // 1000, float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5])))
    candles, rep = _finish(parsed, tf, now, "binance")
    return candles, dict(rep, **{k: BINANCE[k] for k in ("provider", "symbol", "quote")})


def plan_coinbase(start, end, tf):
    """Bounded request descriptions (<=300 bars each). Describes requests only; the caller decides whether to make them."""
    if tf not in GRANULARITY:
        raise CandleError("unsupported timeframe")
    step, out, t = tf * COINBASE["max_rows"], [], start
    while t < end:
        e = min(t + step, end)
        out.append({"product": COINBASE["symbol"], "granularity": tf, "start": t, "end": e})
        t = e
    return out


def plan_binance(start, end, tf):
    if tf not in BINANCE_INTERVAL:
        raise CandleError("unsupported timeframe")
    step, out, t = tf * BINANCE["max_rows"], [], start
    while t < end:
        e = min(t + step, end)
        out.append({"symbol": BINANCE["symbol"], "interval": BINANCE_INTERVAL[tf], "startTime": t * 1000, "endTime": e * 1000 - 1,
                    "limit": BINANCE["max_rows"]})
        t = e
    return out


def assert_same_instrument(report_a, report_b):
    """USD and USDT series must never be combined."""
    if (report_a["provider"], report_a["symbol"], report_a["quote"]) != (report_b["provider"], report_b["symbol"], report_b["quote"]):
        raise CandleError("refusing to combine %s/%s with %s/%s" % (report_a["provider"], report_a["quote"], report_b["provider"], report_b["quote"]))
