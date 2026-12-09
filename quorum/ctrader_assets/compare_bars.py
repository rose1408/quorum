"""Bar verification: did cTrader build the SAME candles Quorum supplied?  Run this BEFORE trusting any signal comparison.
usage: python compare_bars.py --history data/step_index_m5_quorum.csv --log bardump_log.txt
log lines: BAR <bar open time UTC> <open> <high> <low> <close>   (from the QuorumBarDump cBot)
Verdicts: IDENTICAL (every bar equal), SHIFTED (equal after one constant time offset, reported in minutes), PARTIAL or MISMATCH (do not use for parity)."""
import argparse
import csv
import datetime
import json
import sys

FMT = "%Y-%m-%dT%H:%M:%SZ"


def load(path):
    with open(path, newline="") as f:
        return {r["time"]: tuple(float(r[k]) for k in ("open", "high", "low", "close")) for r in csv.DictReader(f)}


def log_bars(path):
    out = {}
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if "BAR " in line:
                p = line.split("BAR ", 1)[1].split()
                if len(p) >= 5:
                    out[p[0]] = tuple(float(x) for x in p[1:5])
    return out


def shift(t, minutes):
    return (datetime.datetime.strptime(t, FMT) - datetime.timedelta(minutes=minutes)).strftime(FMT)


def score(ref, got, minutes):
    n = 0
    for t, v in got.items():
        r = ref.get(shift(t, minutes))
        if r is not None and all(abs(a - b) < 1e-9 for a, b in zip(r, v)):
            n += 1
    return n


def compare(ref, got):
    if not got:
        return {"verdict": "MISMATCH", "reason": "no BAR lines in the log"}
    best = max(range(-720, 721, 5), key=lambda m: (score(ref, got, m), -abs(m)))
    same = score(ref, got, best)
    seen = {shift(x, best) for x in got}
    res = {"cbot_bars": len(got), "quorum_bars": len(ref), "identical_bars_at_best_offset": same, "offset_minutes": best,
           "quorum_bars_missing_from_cbot_log": sum(1 for t in ref if t not in seen)}
    if same == len(got) == len(ref):
        res["verdict"] = "IDENTICAL" if best == 0 else "SHIFTED"
    elif same >= 0.99 * len(got) and len(got) >= 0.99 * len(ref):
        res["verdict"] = "PARTIAL"
    else:
        res["verdict"] = "MISMATCH"
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--history", required=True)
    ap.add_argument("--log", required=True)
    a = ap.parse_args()
    res = compare(load(a.history), log_bars(a.log))
    print(json.dumps(res, indent=2))
    return 0 if res["verdict"] in ("IDENTICAL", "SHIFTED") else 1


if __name__ == "__main__":
    sys.exit(main())
