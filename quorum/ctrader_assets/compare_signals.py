"""Compare cBot SIGNAL log lines with the Quorum reference computed from the SAME candles.
usage: python compare_signals.py --history data/step_index_m5_quorum.csv --log cbot_log.txt --template ema_cross [--offset-minutes N] [--tag ema_cross]
--scope: signals after the declared scope end (data/scope.json next to the history file) are not compared; the original genuine candles are under test and run-out bars only give cTrader a successor bar.
--tag: only read log lines that contain "[<tag>]" (the signal-only harness prints one tagged block per template).
--offset-minutes: ONLY if compare_bars.py reported a constant SHIFTED offset of N minutes.
Pass criterion: after a 200-bar warm-up the signal sets differ on at most 1% of signal bars. This is SIGNAL parity on identical candles.
It says nothing about whether Quorum's feed matches the owner's broker feed, and PASS does not make a strategy tradable."""
import argparse
import csv
import datetime
import json
import os
import sys
from types import SimpleNamespace as C

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import step_signals as ss  # noqa: E402

WARM, FRAC = 200, 0.01
FMT = "%Y-%m-%dT%H:%M:%SZ"


def load_history(path):
    out = []
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            out.append(C(t=r["time"], open=float(r["open"]), high=float(r["high"]), low=float(r["low"]), close=float(r["close"])))
    return out


def load_scope_end(history_path):
    p = os.path.join(os.path.dirname(os.path.abspath(history_path)), "scope.json")
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as f:
        return json.load(f)["scope_last_bar_open_utc"]


def reference(history, cand, scope_end=None):
    return {(history[i].t, side) for i, side in ss.signals(history, cand) if i >= WARM and (scope_end is None or history[i].t <= scope_end)}


def _shift(t, minutes):
    if not minutes:
        return t
    return (datetime.datetime.strptime(t, FMT) - datetime.timedelta(minutes=minutes)).strftime(FMT)


def from_log(path, offset_minutes=0, tag=None):
    out = set()
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if "SIGNAL " in line and (tag is None or f"[{tag}]" in line):
                p = line.split("SIGNAL ", 1)[1].split()
                out.add((_shift(p[0], offset_minutes), p[1]))
    return out


def compare(ref, got, history, scope_end=None):
    warm_t = history[WARM].t
    got = {x for x in got if x[0] >= warm_t and (scope_end is None or x[0] <= scope_end)}
    only_ref, only_got = sorted(ref - got), sorted(got - ref)
    union = len(ref | got) or 1
    frac = (len(only_ref) + len(only_got)) / union
    return {"reference_signals": len(ref), "cbot_signals": len(got), "only_in_reference": only_ref[:20], "only_in_cbot": only_got[:20],
            "mismatch_fraction": round(frac, 6), "verdict": "PASS" if frac <= FRAC and (ref or got) else "FAIL"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--history", required=True)
    ap.add_argument("--log", required=True)
    ap.add_argument("--template", required=True)
    ap.add_argument("--offset-minutes", type=int, default=0)
    ap.add_argument("--tag", default=None)
    a = ap.parse_args()
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "candidates.json")) as f:
        cand = [c for c in json.load(f) if c["template"] == a.template][0]
    cand = C(template=cand["template"], params=tuple(cand["params"]), sl=cand["sl"], rr=cand["rr"])
    hist = load_history(a.history)
    end = load_scope_end(a.history)
    res = compare(reference(hist, cand, end), from_log(a.log, a.offset_minutes, a.tag), hist, end)
    print(json.dumps(res, indent=2))
    return 0 if res["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
