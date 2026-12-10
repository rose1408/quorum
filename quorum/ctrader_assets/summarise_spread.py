"""Independent re-computation of the QuorumSpreadMonitor summary from its SPREADOBS lines (cross-check of the cBot's own SPREADSUMMARY).
usage: python summarise_spread.py --log spread_log.txt
SPREADOBS <UTC time> <bid> <ask> <spread price> <spread pips>.   Evidence type: LIVE_OBSERVATION of the demo feed, never historical evidence.
Percentiles are nearest-rank (value at index ceil(p/100*n)-1 of the sorted samples); the median averages the two middle values for even n."""
import argparse
import datetime
import json
import math
import sys

FMT = "%Y-%m-%dT%H:%M:%S.%fZ"


def parse(path):
    rows = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if "SPREADOBS " not in line:
                continue
            p = line.split("SPREADOBS ", 1)[1].split()
            try:
                rows.append((datetime.datetime.strptime(p[0], FMT), float(p[1]), float(p[2]), float(p[4])))
            except (ValueError, IndexError):
                continue
    return rows


def pct(s, p):
    i = max(0, min(len(s) - 1, math.ceil(p / 100 * len(s)) - 1))
    return s[i]


def summarise(rows):
    if not rows:
        return {"evidence_type": "LIVE_OBSERVATION", "samples": 0, "verdict": "NO_SAMPLES"}
    s = sorted(r[3] for r in rows)
    n = len(s)
    med = s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2
    dur = (rows[-1][0] - rows[0][0]).total_seconds()
    hist = {}
    for v in s:
        hist[f"{v:.4f}".rstrip("0").rstrip(".")] = hist.get(f"{v:.4f}".rstrip("0").rstrip("."), 0) + 1
    hours = {r[0].strftime("%Y-%m-%dT%H") for r in rows}
    res = {"evidence_type": "LIVE_OBSERVATION", "unit": "pips", "first_utc": rows[0][0].strftime(FMT), "last_utc": rows[-1][0].strftime(FMT), "duration_seconds": int(dur),
           "samples": n, "min": s[0], "median": med, "mean": round(sum(s) / n, 6), "p95": pct(s, 95), "p99": pct(s, 99), "max": s[-1], "histogram": hist,
           "distinct_utc_hours_with_samples": len(hours), "crossed_or_zero_spread_samples": sum(1 for v in s if v <= 0)}
    notes = []
    if dur < 86400:
        notes.append("observation shorter than 24 hours: not representative of other sessions, volatility regimes or rollover")
    if len(hours) < 24:
        notes.append("fewer than 24 distinct UTC hours observed")
    res["limitations"] = notes + ["live observation of one demo feed; says nothing about other times, accounts or the historical spread"]
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--log", required=True)
    print(json.dumps(summarise(parse(ap.parse_args().log)), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
