"""Feed comparison: native cTrader M5 candles (QuorumFeedExport log) versus Deriv public API candles.
usage: python compare_feed.py --ctrader feed_log.txt --api deriv_candles.json [--tick 0.1] [--min-overlap 100] [--api-symbol stpRNG]
--ctrader  log lines: FEEDINFO ... and FEEDBAR <bar open UTC> <o> <h> <l> <c>   (closed candles only)
--api      the saved JSON reply of a Deriv ticks_history request with style=candles, granularity=300 ({"candles":[{"epoch","open","high","low","close"}...]}, optional echo_req),
           or a CSV with header time,open,high,low,close (ISO UTC) or epoch,open,high,low,close.
Prices are compared as exact decimals on an integer tick grid (default tick 0.1): there is no tolerance, and nothing is filled in, interpolated or repaired.
Input audit (before any comparison): malformed records, duplicate timestamps (identical vs conflicting), invalid OHLC (high/low not bounding open/close), prices off the tick grid,
timestamps not aligned to the 5-minute grid, metadata mismatches (kind, timeframe, backtest flag, closed-only), and a possibly still-forming last public candle.
Output: counts, expected slots, exact timestamp overlap, exact OHLC matches and mismatches, missing in each feed, shared gaps (missing in both), per-component
maximum and median differences, zero-offset match rate, alternative offsets, detailed mismatch evidence, SHA-256 of both inputs and a scoped verdict.
A result is evidence about THIS instrument, timeframe, period and price convention only. It never verifies feed identity for any other period, tick-level or execution equivalence,
or the cTrader Open API symbol identifier; a shared gap is a data-quality issue even when everything else matches."""
import argparse
import csv
import datetime
import hashlib
import json
import statistics
import sys
from decimal import Decimal, InvalidOperation

FMT = "%Y-%m-%dT%H:%M:%SZ"
FIELDS = ("open", "high", "low", "close")
STEP = 300


def _ep(t):
    return int(datetime.datetime.strptime(t, FMT).replace(tzinfo=datetime.timezone.utc).timestamp())


def _iso(e):
    return datetime.datetime.fromtimestamp(e, datetime.timezone.utc).strftime(FMT)


def _sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def _new(kind):
    return {"kind": kind, "candles": {}, "duplicates_identical": [], "duplicates_conflicting": [], "malformed": [], "meta": {}}


def _add(s, epoch, vals, where):
    prev = s["candles"].get(epoch)
    if prev is None:
        s["candles"][epoch] = vals
    elif prev == vals:
        s["duplicates_identical"].append(_iso(epoch))
    else:
        s["duplicates_conflicting"].append(_iso(epoch))      # the FIRST record is kept; the conflict is reported, never resolved silently


def load_ctrader(path):
    s = _new("ctrader")
    with open(path, encoding="utf-8", errors="replace") as f:
        for n, line in enumerate(f, 1):
            if "FEEDINFO " in line and "kind=" in line:
                s["meta"].update(dict(x.split("=", 1) for x in line.split("FEEDINFO ", 1)[1].split() if "=" in x))
            if "FEEDBAR" not in line:
                continue
            try:
                p = line.split("FEEDBAR ", 1)[1].split()
                if len(p) != 5:
                    raise ValueError("field count")
                _add(s, _ep(p[0]), tuple(Decimal(x) for x in p[1:5]), n)
            except (ValueError, IndexError, InvalidOperation):
                s["malformed"].append(n)
    return s


def load_api(path):
    s = _new("api")
    with open(path, encoding="utf-8") as f:
        text = f.read()
    if text.lstrip().startswith(("{", "[")):
        d = json.loads(text)
        if isinstance(d, dict):
            e = d.get("echo_req") or {}
            s["meta"] = {"symbol": e.get("ticks_history"), "granularity": e.get("granularity"), "style": e.get("style")}
        rows = d.get("candles") if isinstance(d, dict) else d
        if rows is None:
            raise ValueError("JSON has no 'candles' list (use style=candles in the ticks_history request)")
        for i, r in enumerate(rows):
            try:
                _add(s, int(r["epoch"]), tuple(Decimal(str(r[k])) for k in FIELDS), i)
            except (KeyError, ValueError, InvalidOperation, TypeError):
                s["malformed"].append(i)
        return s
    for i, r in enumerate(csv.DictReader(text.splitlines()), 1):
        try:
            e = int(r["epoch"]) if "epoch" in r else _ep(r["time"])
            _add(s, e, tuple(Decimal(r[k]) for k in FIELDS), i)
        except (KeyError, ValueError, InvalidOperation):
            s["malformed"].append(i)
    return s


def audit(s, tick):
    """Data-quality findings for one series. Nothing is removed or repaired."""
    bad_ohlc, off_grid, misaligned = [], [], []
    for t, (o, h, l, c) in sorted(s["candles"].items()):
        if h < max(o, c, l) or l > min(o, c, h) or min(o, h, l, c) <= 0:
            bad_ohlc.append(_iso(t))
        if any((v / tick) != (v / tick).to_integral_value() for v in (o, h, l, c)):
            off_grid.append(_iso(t))
        if t % STEP:
            misaligned.append(_iso(t))
    return {"records": len(s["candles"]), "malformed_records": len(s["malformed"]), "duplicate_timestamps_identical": len(s["duplicates_identical"]),
            "duplicate_timestamps_conflicting": len(s["duplicates_conflicting"]), "invalid_ohlc": len(bad_ohlc), "invalid_ohlc_examples": bad_ohlc[:5],
            "off_grid_prices": len(off_grid), "off_grid_examples": off_grid[:5], "misaligned_timestamps": len(misaligned), "misaligned_examples": misaligned[:5]}


def _meta_findings(ct, api, api_symbol):
    f = []
    m = ct["meta"]
    if not m:
        f.append("no FEEDINFO line in the native log: source, timeframe and closed-only status are unchecked")
    else:
        if m.get("kind") != "NATIVE_CTRADER_BARS":
            f.append(f"native kind is {m.get('kind')!r}, expected NATIVE_CTRADER_BARS")
        if m.get("timeframe") != "M5":
            f.append(f"native timeframe is {m.get('timeframe')!r}, expected M5")
        if m.get("is_backtesting", "False").lower() != "false":
            f.append("native export was produced in a backtest")
        if m.get("closed_candles_only", "").lower() != "true" or m.get("forming_bar_excluded", "").lower() != "true":
            f.append("native export does not state closed-only with the forming bar excluded")
    am = api["meta"]
    if am.get("granularity") is not None and int(am["granularity"]) != STEP:
        f.append(f"public granularity is {am['granularity']}, expected 300")
    if am.get("style") not in (None, "candles"):
        f.append(f"public style is {am['style']!r}, expected candles")
    if api_symbol and am.get("symbol") not in (None, api_symbol):
        f.append(f"public symbol is {am['symbol']!r}, expected {api_symbol!r}")
    if api_symbol and am.get("symbol") is None:
        f.append("the public file has no echo_req, so its symbol and granularity are unchecked")
    return f


def _eq(a, b):
    return a == b


def _exact_at(api, ct, minutes):
    sh = minutes * 60
    return sum(1 for t, v in ct.items() if api.get(t - sh) == v)


def compare(ct_s, api_s, tick=Decimal("0.1"), min_overlap=100, api_symbol=None):
    tick = Decimal(str(tick))
    ct, api = ct_s["candles"], api_s["candles"]
    res = {"scope": "this instrument, timeframe, period and price convention only", "tick": str(tick)}
    res["audit"] = {"native": audit(ct_s, tick), "public": audit(api_s, tick)}
    res["metadata_findings"] = _meta_findings(ct_s, api_s, api_symbol)
    if not ct or not api:
        res["verdict"] = "NO_DATA"
        return res
    lo, hi = max(min(ct), min(api)), min(max(ct), max(api))
    if hi < lo:
        res.update(verdict="NO_OVERLAP", native_first=_iso(min(ct)), native_last=_iso(max(ct)), public_first=_iso(min(api)), public_last=_iso(max(api)))
        return res
    best = max(range(-720, 721, 5), key=lambda m: (_exact_at(api, ct, m), -abs(m)))
    slots = list(range(lo - lo % STEP + (STEP if lo % STEP else 0), hi + 1, STEP))
    miss_ct, miss_api, shared, diffs = [], [], [], []
    both = exact = 0
    comp = {k: [] for k in FIELDS}
    for t in slots:
        c, a = ct.get(t), api.get(t)
        if c is None and a is None:
            shared.append(t)
        elif c is None:
            miss_ct.append(t)
        elif a is None:
            miss_api.append(t)
        else:
            both += 1
            if c == a:
                exact += 1
            else:
                d = {k: (c[i] - a[i]) / tick for i, k in enumerate(FIELDS)}
                diffs.append({"time": _iso(t), "native": [str(x) for x in c], "public": [str(x) for x in a], "diff_ticks": {k: int(v) for k, v in d.items()}})
                for k in FIELDS:
                    comp[k].append(abs(d[k]))
    stats = {}
    for k in FIELDS:
        d = comp[k]
        stats[k] = {"candles_differing": sum(1 for x in d if x), "max_abs_diff_ticks": int(max(d, default=0)), "median_abs_diff_ticks_over_mismatches": float(statistics.median([x for x in d if x])) if any(d) else 0.0}
    res.update({
        "native_candles": len(ct), "public_candles": len(api), "expected_timestamps_in_overlap_window": len(slots), "overlap_window_utc": [_iso(lo), _iso(hi)],
        "exact_timestamp_overlap": both, "exact_ohlc_matches": exact, "ohlc_mismatches": both - exact,
        "missing_native_candles": len(miss_ct), "missing_public_candles": len(miss_api), "shared_gaps": len(shared),
        "missing_native_timestamps": [_iso(t) for t in miss_ct[:50]], "missing_public_timestamps": [_iso(t) for t in miss_api[:50]], "shared_gap_timestamps": [_iso(t) for t in shared[:50]],
        "zero_offset_match_rate_of_overlap": round(exact / both, 6) if both else 0.0, "zero_offset_match_rate_of_expected": round(exact / len(slots), 6) if slots else 0.0,
        "best_offset_minutes": best, "exact_matches_at_best_offset": _exact_at(api, ct, best), "exact_matches_at_offset_0": _exact_at(api, ct, 0),
        "per_component_difference_ticks": stats, "mismatch_evidence": diffs[:50],
        "input_sha256": {"native": ct_s.get("sha256"), "public": api_s.get("sha256")}})
    api_last_after = max(api) > max(ct)
    res["note_public_candles_after_native_last"] = f"{sum(1 for t in api if t > max(ct))} public candles lie after the native last candle and are outside the window (the newest may still be forming)" if api_last_after else "none"
    a_ct, a_api = res["audit"]["native"], res["audit"]["public"]
    quality = [k for k in ("malformed_records", "duplicate_timestamps_conflicting", "invalid_ohlc", "off_grid_prices", "misaligned_timestamps") if a_ct[k] or a_api[k]]
    res["input_quality_failures"] = quality
    if quality or res["metadata_findings"]:
        res["verdict"] = "INVALID_INPUT"
        res["reason"] = "data-quality or metadata findings must be resolved or explained before the comparison counts"
    elif both < min_overlap:
        res["verdict"] = "INSUFFICIENT_OVERLAP"
    elif exact == both == len(slots) and not miss_ct and not miss_api and not shared:
        res["verdict"] = "IDENTICAL"
    elif exact == both and not diffs:
        res["verdict"] = "MATCH_WITH_GAPS"
        res["reason"] = "every candle present in both feeds is exact; candles are missing in at least one feed (see missing_* and shared_gaps); gaps are data-quality findings, not identity evidence"
    elif res["exact_matches_at_best_offset"] > res["exact_matches_at_offset_0"] and res["exact_matches_at_best_offset"] >= 0.99 * max(len(ct), len(api)):
        res["verdict"] = "SHIFTED"
    elif exact >= 0.99 * both:
        res["verdict"] = "PARTIAL"
    else:
        res["verdict"] = "DIFFERENT"
    res["gate_note"] = ("Candle agreement over this window is evidence about this instrument, timeframe, period and price convention only. It does not verify feed identity in general, the cTrader Open API "
                        "symbol identifier, tick-level or execution equivalence, or permanent provider identity, and it is not recorded as VERIFIED automatically.")
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ctrader", required=True)
    ap.add_argument("--api", required=True)
    ap.add_argument("--tick", default="0.1")
    ap.add_argument("--min-overlap", type=int, default=100)
    ap.add_argument("--api-symbol", default=None)
    a = ap.parse_args()
    ct, api = load_ctrader(a.ctrader), load_api(a.api)
    ct["sha256"], api["sha256"] = _sha(a.ctrader), _sha(a.api)
    res = compare(ct, api, a.tick, a.min_overlap, a.api_symbol)
    print(json.dumps(res, indent=2))
    return 0 if res["verdict"] in ("IDENTICAL", "MATCH_WITH_GAPS") else 1


if __name__ == "__main__":
    sys.exit(main())
