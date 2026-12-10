"""Data preparation for the cTrader signal-parity test, from genuine Quorum candles.

Rules kept here: never fabricate or interpolate a candle (gaps are listed, never filled); never present M5 data as genuine M1 data;
keep provider provenance; signal parity (same candles in, same signals out) is a different question from broker-feed identity
(is Quorum's feed the same as the owner's cTrader feed), and this module only ever claims the first.
"""
import datetime
import hashlib
import json
import math

from . import step_signals as ss

BAR_SECONDS = 300

CARRIER_NOTE = ("CARRIER ENCODING, NOT GENUINE M1 DATA. Each Quorum M5 candle is written as ONE row in cTrader's M1-CSV layout at the candle's open minute, "
                "carrying that candle's open/high/low/close unchanged. The four other minutes of every M5 bucket are absent, not invented. cTrader's only CSV backtest "
                "option is 'M1 bars in CSV file', so this is the only way to feed it these candles. It is valid only if the bars cTrader builds from it are identical "
                "to the input candles, which the bar-verification step (compare_bars.py) must show before any signal result is trusted.")


def iso(ts):
    return datetime.datetime.fromtimestamp(int(ts), datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _num(x):
    return str(float(x))


def validate(candles, tf=BAR_SECONDS):
    """Raise on anything that is not a clean, chronological, on-grid OHLC series. Returns the list of gaps (start_ts, missing_bars); gaps are reported, never filled."""
    gaps, prev = [], None
    for c in candles:
        for v in (c.open, c.high, c.low, c.close):
            if not math.isfinite(v) or v <= 0:
                raise ValueError(f"non-finite or non-positive price at {c.ts}")
        if c.ts % tf:
            raise ValueError(f"candle at {c.ts} is not on the {tf}s grid")
        if c.high < max(c.open, c.close) - 1e-9 or c.low > min(c.open, c.close) + 1e-9 or c.high < c.low:
            raise ValueError(f"inconsistent OHLC at {c.ts}")
        if prev is not None:
            if c.ts <= prev:
                raise ValueError("candles must be strictly chronological")
            if c.ts - prev > tf:
                gaps.append((prev + tf, (c.ts - prev) // tf - 1))
        prev = c.ts
    if not candles:
        raise ValueError("no candles")
    return gaps


def quorum_csv(candles):
    """Reference candles for the comparison tools: time(bar OPEN, UTC ISO),open,high,low,close."""
    return "time,open,high,low,close\n" + "".join(f"{iso(c.ts)},{_num(c.open)},{_num(c.high)},{_num(c.low)},{_num(c.close)}\n" for c in candles)


def carrier_csv(candles):
    """cTrader 'M1 bars in CSV file' layout: Date,Time,Open,High,Low,Close,Volume, no header. Volume is 0 because Quorum holds no volume for this feed."""
    out = []
    for c in candles:
        d = datetime.datetime.fromtimestamp(int(c.ts), datetime.timezone.utc)
        out.append(f"{d:%Y.%m.%d},{d:%H:%M},{_num(c.open)},{_num(c.high)},{_num(c.low)},{_num(c.close)},0\n")
    return "".join(out)


def digest(candles):
    h = hashlib.sha256()
    for c in candles:
        h.update(f"{int(c.ts)},{_num(c.open)},{_num(c.high)},{_num(c.low)},{_num(c.close)}\n".encode())
    return h.hexdigest()


def scope_json(candles, scope_bars):
    """Declares, BEFORE any test, which candles are under test. The bars after it are genuine run-out bars that only give cTrader a successor bar."""
    sc = candles[:scope_bars]
    return {"scope_bars": len(sc), "scope_first_bar_open_utc": iso(sc[0].ts), "scope_last_bar_open_utc": iso(sc[-1].ts), "sha256_of_scope_ohlc_rows": digest(sc),
            "run_out_bars": len(candles) - len(sc), "run_out_first_bar_open_utc": iso(candles[len(sc)].ts) if len(candles) > len(sc) else None,
            "run_out_last_bar_open_utc": iso(candles[-1].ts) if len(candles) > len(sc) else None,
            "rule": "Every in-scope candle must match exactly. Run-out bars are genuine Quorum candles stored after the scope; they are not fabricated and not required."}


def expected_signals_csv(candles, cand, warmup, scope_bars=None):
    """Reference signals computed from the SAME candles. Rows before `warmup` bars are marked so the comparison can exclude them."""
    rows = ["time,side,counted"]
    for i, side in ss.signals(candles, cand):
        tag = 'runout' if scope_bars is not None and i >= scope_bars else ('yes' if i >= warmup else 'warmup')
        rows.append(f"{iso(candles[i].ts)},{side},{tag}")
    return "\n".join(rows) + "\n"


def provenance(candles, *, symbol, provider, tf, source, queried_at):
    gaps = validate(candles, tf)
    return {
        "symbol": symbol, "provider": provider, "timeframe_seconds": tf, "source": source, "queried_at_utc": queried_at,
        "first_bar_open_utc": iso(candles[0].ts), "last_bar_open_utc": iso(candles[-1].ts), "bars": len(candles),
        "gaps": [{"start_utc": iso(s), "missing_bars": n} for s, n in gaps], "interpolated_bars": 0, "fabricated_bars": 0,
        "sha256_of_ohlc_rows": digest(candles),
        "carrier_note": CARRIER_NOTE,
        "claims": {"signal_parity": "PENDING: needs the bar check and the signal comparison to pass in the owner's cTrader",
                   "broker_feed_identity": "UNVERIFIED: these are Deriv public-API candles stored by Quorum, not the owner's cTrader feed; "
                                           "signal parity on identical candles says nothing about whether the two feeds agree"},
        "volume": "not available from this feed; carrier file uses 0",
    }
