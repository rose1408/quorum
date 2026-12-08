"""Partial exits must flow through scoring and paper accounting as parts of ONE position, never as independent trades."""
import sqlite3
import unittest
from types import SimpleNamespace as C
from unittest import mock

from quorum import pine_paper
from quorum.pine import run_pine
from quorum.pine_lab import metrics, positions, regime_report
from quorum.pine_paper import PaperWatch
from quorum.evolution_store import EvolutionStore
from quorum.research_ledger import ResearchLedger
from tests.test_pine_paper import passed_candidate
from tests.test_pine_lab import planted

T0 = 1_700_000_000
INST = {"mintick": 0.01, "pointvalue": 1, "qty_step": 0.0001}
HEAD = '//@version=6\nstrategy("t", overlay=true, default_qty_type=strategy.fixed, default_qty_value=1.0)\n'


def flat(over=None, n=14):
    cs = [C(ts=T0 + i * 300, open=100, high=101, low=99, close=100) for i in range(n)]
    for i, (o, h, l, c) in (over or {}).items():
        cs[i] = C(ts=cs[i].ts, open=o, high=h, low=l, close=c)
    return cs


SPLIT = HEAD + '''if bar_index == 2
    strategy.entry("L", strategy.long)
strategy.exit("A", "L", qty_percent=75, limit=104)
strategy.exit("B", "L", limit=108)
'''
WHOLE = HEAD + '''if bar_index == 2
    strategy.entry("L", strategy.long)
strategy.exit("A", "L", limit=104)
'''


class FragmentWeights(unittest.TestCase):
    def test_fragments_sum_to_the_position_result(self):
        cs = flat({5: (100, 105, 99, 100), 8: (100, 109, 99, 100)})
        r = run_pine(SPLIT, cs, 300, instrument=INST)
        self.assertEqual([round(t["weight"], 6) for t in r.trades], [0.75, 0.25])
        self.assertAlmostEqual(sum(t["ret"] for t in r.trades), (0.75 * 4 + 0.25 * 8) / 100, places=9)
        self.assertAlmostEqual(sum(t["pnl"] for t in r.trades), 0.75 * 4 + 0.25 * 8, places=9)

    def test_spread_is_charged_once_per_position_not_per_fragment(self):
        cs = flat({5: (100, 105, 99, 100), 8: (100, 109, 99, 100)})
        a = run_pine(SPLIT, cs, 300, instrument=INST, spread=0.0)
        b = run_pine(SPLIT, cs, 300, instrument=INST, spread=0.4)
        self.assertAlmostEqual(sum(t["pnl"] for t in a.trades) - sum(t["pnl"] for t in b.trades), 0.4, places=9)

    def test_split_exit_at_one_price_equals_a_whole_exit(self):
        cs = flat({5: (100, 105, 99, 100)})
        split = run_pine(SPLIT.replace("limit=108", "limit=104"), cs, 300, instrument=INST)
        whole = run_pine(WHOLE, cs, 300, instrument=INST)
        self.assertAlmostEqual(sum(t["ret"] for t in split.trades), sum(t["ret"] for t in whole.trades), places=12)
        ms, mw = metrics(split.trades), metrics(whole.trades)
        self.assertEqual((ms["trades"], mw["trades"]), (1, 1))
        for k in ("net", "profit_factor", "max_drawdown", "win_rate", "avg"):
            self.assertAlmostEqual(ms[k], mw[k], places=12)


class Metrics(unittest.TestCase):
    def frag(self, entry, exit_, w, ret):
        return {"entry_ts": entry, "exit_ts": exit_, "side": "long", "weight": w, "ret": ret, "pnl": ret, "exit_price": 1.0}

    def test_partial_exits_are_one_trade_with_correct_win_rate_and_drawdown(self):
        fr = [self.frag(1, 10, .5, .02), self.frag(1, 20, .5, -.01),          # position 1: net +.01 (a win)
              self.frag(30, 40, .5, -.03), self.frag(30, 50, .5, -.02),       # position 2: net -.05
              self.frag(60, 70, 1.0, .04)]                                     # position 3: +.04
        m = metrics(fr)
        self.assertEqual((m["trades"], m["fragments"]), (3, 5))
        self.assertAlmostEqual(m["net"], 0.0)
        self.assertAlmostEqual(m["win_rate"], 2 / 3)
        self.assertAlmostEqual(m["max_drawdown"], 0.05)                        # equity .01 -> -.04
        self.assertAlmostEqual(m["profit_factor"], 0.05 / 0.05)

    def test_position_still_partly_open_is_not_counted(self):
        fr = [self.frag(1, 10, .75, .02)]                                       # runner still open
        self.assertEqual(metrics(fr)["trades"], 0)
        self.assertEqual(len(positions(fr, complete_only=False)), 1)

    def test_single_fragment_trades_are_unchanged(self):
        rows = [{"ret": .01}, {"ret": -.02}]
        self.assertEqual(metrics(rows)["trades"], 2)
        self.assertAlmostEqual(metrics(rows)["net"], -.01)

    def test_regime_buckets_count_positions(self):
        cs = planted(2, 600)
        fr = [self.frag(cs[100].ts, cs[110].ts, .5, .01), self.frag(cs[100].ts, cs[120].ts, .5, .01)]
        rep = regime_report(fr, cs, 300)
        self.assertEqual(sum(b["trades"] for k, b in rep["buckets"].items() if k in ("trend", "range")), 1)


class PaperAccounting(unittest.TestCase):
    def test_fragments_do_not_cause_replay_mismatch_and_count_once(self):
        data = planted(3, 9000)
        cut = 6000
        db, L, S, cid = passed_candidate(self, data[:cut])
        w = PaperWatch(db, L, S)
        w.start(cid, data[:cut + 1], now=data[cut].ts, spread=0.5)
        e1 = data[cut + 10].ts
        frags = [{"entry_ts": e1, "exit_ts": e1 + 600, "side": "long", "entry_price": 100.0, "exit_price": 101.0, "weight": .75, "ret": .0075, "pnl": .75},
                 {"entry_ts": e1, "exit_ts": e1 + 900, "side": "long", "entry_price": 100.0, "exit_price": 103.0, "weight": .25, "ret": .0075, "pnl": .75},
                 {"entry_ts": e1 + 2000, "exit_ts": e1 + 2300, "side": "long", "entry_price": 100.0, "exit_price": 101.0, "weight": .5, "ret": .005, "pnl": .5}]   # still partly open
        with mock.patch.object(pine_paper, "evaluate", return_value=(frags, {})):
            now = data[7500].ts + 300
            self.assertEqual(w.step(cid, data[:7500], now=now), "ACTIVE")
            self.assertEqual(w.step(cid, data[:7500], now=now), "ACTIVE")       # replay is idempotent
        self.assertEqual(w.status(cid)["trades"], 1)
        row = db.execute("SELECT ret,exit_ts,exit_price FROM pp_trades").fetchone()
        self.assertAlmostEqual(row[0], 0.015)
        self.assertEqual(row[1], e1 + 900)
        self.assertAlmostEqual(row[2], 0.75 * 101 + 0.25 * 103)


if __name__ == "__main__":
    unittest.main()
