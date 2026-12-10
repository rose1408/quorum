"""Feed comparison: native cTrader M5 candles (QuorumFeedExport log) versus Deriv public API candles.
usage: python compare_feed.py --ctrader feed_log.txt --api deriv_candles.json [--min-overlap 100]
--ctrader  log lines: FEEDBAR <bar open UTC> <o> <h> <l> <c>   (closed candles only)
--api      either the saved JSON reply of a Deriv ticks_history request with style=candles, granularity=300 ({"candles":[{"epoch","open","high","low","close"}...]}),
           or a CSV with header time,open,high,low,close (ISO UTC) or epoch,open,high,low,close.
Reports exact OHLC matches, candles missing on each side inside the overlap window, the timestamp offset that best aligns the two series, and the price differences.
Exact equality only: no tolerance is applied and nothing is filled in or interpolated.
A result here is evidence about THIS window only. It never verifies feed identity, symbol identifiers or tick-level equivalence by itself; that stays an owner decision."""
import argparse
import csv
import datetime
import json
import sys

FMT = "%Y-%m-%dT%H:%M:%SZ"
FIELDS = ("open", "high", "low", "close")
STEP = 300


def _ep(t):
    return int(datetime.datetime.strptime(t, FMT).replace(tzinfo=datetime.timezone.utc).timestamp())


def _iso(e):
    return datetime.datetime.fromtimestamp(e, datetime.timezone.utc).strftime(FMT)


def load_ctrader(path):
    out = {}
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if "FEEDBAR " not in line:
                continue
            p = line.split("FEEDBAR ", 1)[1].split()
            try:
                out[_ep(p[0])] = tuple(float(x) for x in p[1:5])
            except (ValueError, IndexError):
                continue
    return out


def load_api(path):
    with open(path, encoding="utf-8") as f:
        text = f.read()
    out = {}
    if text.lstrip().startswith(("{", "[")):
        d = json.loads(text)
        rows = d.get("candles") if isinstance(d, dict) else d
        if rows is None:
            raise ValueError("JSON has no 'candles' list (use style=candles in the ticks_history request)")
        for r in rows:
            out[int(r["epoch"])] = tuple(float(r[k]) for k in FIELDS)
        return out
    for r in csv.DictReader(text.splitlines()):
        e = int(r["epoch"]) if "epoch" in r else _ep(r["time"])
        out[e] = tuple(float(r[k]) for k in FIELDS)
    return out


def _eq(a, b):
    return all(abs(x - y) < 1e-9 for x, y in zip(a, b))


def _window(a, b):
    lo, hi = max(min(a), min(b)), min(max(a), max(b))
    return lo, hi


def _exact_at(api, ct, minutes):
    sh = minutes * 60
    n = 0
    for t, v in ct.items():
        r = api.get(t - sh)
        if r is not None and _eq(r, v):
            n += 1
    return n


def compare(ct, api, min_overlap=100):
    if not ct or not api:
        return {"verdict": "NO_DATA", "reason": "an input series is empty"}
    lo, hi = _window(ct, api)
    if hi < lo:
        return {"verdict": "NO_OVERLAP", "ctrader_first": _iso(min(ct)), "ctrader_last": _iso(max(ct)), "api_first": _iso(min(api)), "api_last": _iso(max(api))}
    best = max(range(-720, 721, 5), key=lambda m: (_exact_at(api, ct, m), -abs(m)))
    # Everything below is reported at offset 0 (the claim that matters); the best offset is reported alongside.
    slots = range(lo, hi + 1, STEP)
    both = exact = 0
    miss_ct, miss_api, diffs = [], [], []
    delta = {k: [] for k in FIELDS}
    for t in slots:
        c, a = ct.get(t), api.get(t)
        if c is None and a is None:
            continue
        if c is None:
            miss_ct.append(t)
        elif a is None:
            miss_api.append(t)
        else:
            both += 1
            if _eq(c, a):
                exact += 1
            else:
                diffs.append(t)
                for i, k in enumerate(FIELDS):
                    delta[k].append(c[i] - a[i])
    in_win = lambda d: {t: v for t, v in d.items() if lo <= t <= hi}
    n_ct, n_api = len(in_win(ct)), len(in_win(api))
    stats = {}
    for k in FIELDS:
        d = delta[k]
        nz = [x for x in d if abs(x) >= 1e-9]
        stats[k] = {"candles_differing": len(nz), "max_abs_diff": round(max((abs(x) for x in d), default=0.0), 10),
                    "mean_abs_diff": round(sum(abs(x) for x in d) / len(d), 10) if d else 0.0, "mean_signed_diff_ctrader_minus_api": round(sum(d) / len(d), 10) if d else 0.0}
    res = {"overlap_first_utc": _iso(lo), "overlap_last_utc": _iso(hi), "ctrader_candles_in_overlap": n_ct, "api_candles_in_overlap": n_api,
           "compared_at_offset_0": both, "exact_ohlc_matches": exact, "candles_with_price_differences": len(diffs),
           "missing_from_ctrader": len(miss_ct), "missing_from_api": len(miss_api),
           "missing_from_ctrader_examples": [_iso(t) for t in miss_ct[:10]], "missing_from_api_examples": [_iso(t) for t in miss_api[:10]],
           "best_offset_minutes": best, "exact_matches_at_best_offset": _exact_at(api, ct, best), "exact_matches_at_offset_0": _exact_at(api, ct, 0),
           "price_difference_stats": stats,
           "difference_examples": [{"time": _iso(t), "ctrader": list(ct[t]), "api": list(api[t])} for t in diffs[:10]]}
    if both < min_overlap:
        res["verdict"] = "INSUFFICIENT_OVERLAP"
        res["reason"] = f"only {both} candles compared; at least {min_overlap} are needed before any conclusion"
    elif exact == both == n_ct == n_api:
        res["verdict"] = "IDENTICAL"
    elif res["exact_matches_at_best_offset"] > res["exact_matches_at_offset_0"] and res["exact_matches_at_best_offset"] >= 0.99 * max(n_ct, n_api):
        res["verdict"] = "SHIFTED"
    elif exact >= 0.99 * max(n_ct, n_api):
        res["verdict"] = "PARTIAL"
    else:
        res["verdict"] = "DIFFERENT"
    res["gate_note"] = ("Candle agreement over this window is evidence about this window and these two sources only. It does not by itself verify feed identity, "
                        "the Deriv public API underlying_symbol, the cTrader Open API symbol identifier or tick-level equivalence.")
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ctrader", required=True)
    ap.add_argument("--api", required=True)
    ap.add_argument("--min-overlap", type=int, default=100)
    a = ap.parse_args()
    res = compare(load_ctrader(a.ctrader), load_api(a.api), a.min_overlap)
    print(json.dumps(res, indent=2))
    return 0 if res["verdict"] == "IDENTICAL" else 1


if __name__ == "__main__":
    sys.exit(main())
