"""Writes the US30 clock-rule parity fixtures: the Python engine's decisions and plans for the Monday-dip and all-day-long
rules on real US30 history. Run from the repo root: PYTHONPATH=. python3 cloud/fixtures/make_us30_fixture.py <m15.csv> <m5.csv>"""
import json, sys
from quorum.data import load_candles
from quorum.agents.scheduled import WeeklyDip, AllDayLong

def build(candles, strat, out):
    rows = []
    for k in range(len(candles)):
        p = strat.signal("US30", candles[:k + 1], None)
        if p is not None:
            rows.append([k, p.entry, p.stop, p.exit_ts, p.ts])
    json.dump({"candles": [[c.ts, c.open, c.high, c.low, c.close] for c in candles],
               "signals": [[r[0], 1] for r in rows], "plans": rows}, open(out, "w"))
    print(out, len(candles), "candles", len(rows), "signals")

if __name__ == "__main__":
    m15, m5 = load_candles(sys.argv[1]), load_candles(sys.argv[2])
    build(m15[120000:128000], WeeklyDip(), "cloud/fixtures/weekly_dip_real.json")
    build(m5[100000:105000], AllDayLong(), "cloud/fixtures/all_day_long_real.json")
