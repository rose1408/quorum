"""Bar verification: did cTrader build the SAME candles Quorum supplied?  Run this BEFORE trusting any signal comparison.
usage: python compare_bars.py --history data/step_index_m5_quorum.csv --log bardump_log.txt [--scope data/scope.json]
log lines: BAR <bar open time UTC> <o> <h> <l> <c>   (every bar except the very last one; logged when the next bar opens)
           FINAL <bar open time UTC> <o> <h> <l> <c> (OnStop snapshot of the last bar; counted ONLY if it equals the supplied candle exactly)
SCOPE: data/scope.json (if present next to the history file) declares which candles are under test (the original genuine candles). Genuine run-out bars
after the scope exist only so that cTrader opens a successor bar; they are reported separately and are NOT required. Every in-scope candle must match exactly.
No tolerance is applied to a missing in-scope candle: it stays PARTIAL.
Verdicts: IDENTICAL (every in-scope bar equal), SHIFTED (equal after one constant time offset, in minutes), PARTIAL or MISMATCH (do not use for parity)."""
import argparse
import csv
import datetime
import json
import os
import sys

FMT = "%Y-%m-%dT%H:%M:%SZ"


def load(path):
    with open(path, newline="") as f:
        return {r["time"]: tuple(float(r[k]) for k in ("open", "high", "low", "close")) for r in csv.DictReader(f)}


def load_scope_end(history_path, scope_path=None):
    p = scope_path or os.path.join(os.path.dirname(os.path.abspath(history_path)), "scope.json")
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as f:
        return json.load(f)["scope_last_bar_open_utc"]


def log_bars(path):
    """(bars, final_bar_or_None). BAR lines and the FINAL line are kept apart so the report can say how the last bar was obtained."""
    out, final = {}, None
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            for tag in ("BAR ", "FINAL "):
                if tag in line:
                    p = line.split(tag, 1)[1].split()
                    try:
                        vals = tuple(float(x) for x in p[1:5])
                    except ValueError:
                        break
                    if len(p) >= 5 and len(vals) == 4:
                        if tag == "BAR ":
                            out[p[0]] = vals
                        else:
                            final = (p[0], vals)
                    break
    return out, final


def shift(t, minutes):
    return (datetime.datetime.strptime(t, FMT) - datetime.timedelta(minutes=minutes)).strftime(FMT)


def _eq(a, b):
    return all(abs(x - y) < 1e-9 for x, y in zip(a, b))


def score(ref, got, minutes, scope_end=None):
    n = 0
    for t, v in got.items():
        st = shift(t, minutes)
        if scope_end is not None and st > scope_end:
            continue
        r = ref.get(st)
        if r is not None and _eq(r, v):
            n += 1
    return n


def compare(ref, got, scope_end=None, final=None):
    got = dict(got)
    if not got and final is None:
        return {"verdict": "MISMATCH", "reason": "no BAR lines in the log"}
    best_for = lambda g: max(range(-720, 721, 5), key=lambda m: (score(ref, g, m, scope_end), -abs(m)))
    best = best_for(got)
    # The FINAL snapshot is added only if it equals the supplied candle exactly (at the offset the BAR lines established).
    terminal = None
    if final is not None:
        ft, fv = final
        r = ref.get(shift(ft, best))
        terminal = {"time": ft, "equals_supplied_candle": bool(r is not None and _eq(r, fv)), "source": "OnStop FINAL snapshot"}
        if terminal["equals_supplied_candle"] and ft not in got:
            got[ft] = fv
    ref_s = {t: v for t, v in ref.items() if scope_end is None or t <= scope_end}
    got_s = {t: v for t, v in got.items() if scope_end is None or shift(t, best) <= scope_end}
    same = score(ref, got_s, best, scope_end)
    seen = {shift(x, best) for x in got_s}
    missing = sorted(t for t in ref_s if t not in seen)
    res = {"cbot_bars": len(got_s), "quorum_bars": len(ref_s), "identical_bars_at_best_offset": same, "offset_minutes": best,
           "quorum_bars_missing_from_cbot_log": len(missing), "missing_bars": missing[:20], "scope_end_utc": scope_end}
    if scope_end is not None:
        run_out = {t: v for t, v in got.items() if shift(t, best) > scope_end}
        res["run_out_bars_logged"] = len(run_out)
        res["run_out_bars_matching"] = score(ref, run_out, best)
        res["run_out_note"] = "genuine bars after the scope; reported for information, not required"
    if terminal is not None:
        res["terminal_snapshot"] = terminal
    if same == len(got_s) == len(ref_s):
        res["verdict"] = "IDENTICAL" if best == 0 else "SHIFTED"
    elif same >= 0.99 * len(got_s) and len(got_s) >= 0.99 * len(ref_s):
        res["verdict"] = "PARTIAL"
        if len(missing) == 1 and missing[0] == max(ref_s):
            res["reason"] = "TERMINAL_BAR_NOT_LOGGED: the last bar has no successor, so OnBar never logs it. Use a dataset with genuine run-out bars, or a matching FINAL line."
    else:
        res["verdict"] = "MISMATCH"
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--history", required=True)
    ap.add_argument("--log", required=True)
    ap.add_argument("--scope", default=None)
    a = ap.parse_args()
    got, final = log_bars(a.log)
    res = compare(load(a.history), got, load_scope_end(a.history, a.scope), final)
    print(json.dumps(res, indent=2))
    return 0 if res["verdict"] in ("IDENTICAL", "SHIFTED") else 1


if __name__ == "__main__":
    sys.exit(main())
