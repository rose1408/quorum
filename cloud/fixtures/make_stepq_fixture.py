"""Writes the Step Q parity fixtures the cloud port is tested against: the Python engine's own decisions and trade plans
on real Step Index M5 history. Run from the repo root: python3 cloud/fixtures/make_stepq_fixture.py <step_index_m5.csv>"""
import json, sys
from quorum.data import load_candles
from quorum.agents.ported import StepQ
from quorum.agents.indicators import series_base

def build(candles, out):
    q = StepQ()
    b = q._prepare(candles, ())
    plans = []
    for k, side in enumerate(q._decisions):
        if not side:
            continue
        p = q.signal("STEP_INDEX", candles[:k + 1], None)
        plans.append([k, side, p.entry, p.stop, p.tp1, p.tp1_share, p.trail])
    json.dump({"candles": [[c.ts, c.open, c.high, c.low, c.close] for c in candles],
               "signals": [[k, s] for k, s, *_ in plans], "plans": plans}, open(out, "w"))
    print(out, len(candles), "candles", len(plans), "signals")

if __name__ == "__main__":
    allc = load_candles(sys.argv[1])
    build(allc[20000:26000], "cloud/fixtures/stepq_real.json")
    build(allc[60000:66000], "cloud/fixtures/stepq_real2.json")
