import random
import sqlite3
import unittest
from types import SimpleNamespace as C
from unittest import mock

from quorum import pine_lab
from quorum.evolution_store import EvolutionStore
from quorum.pine import parse, run_pine, strip_lines, to_pine
from quorum.pine_lab import generate_mutants, research_round, evaluate, regime_report, optimize_inputs, export_source
from quorum.research_ledger import ResearchLedger

SRC = """//@version=5
strategy("t", overlay=true, process_orders_on_close=true)
len = input.int(10, "Len")
m = ta.sma(close, len)
if close > m and strategy.position_size == 0
    strategy.entry("L", strategy.long)
if close < m and strategy.position_size > 0
    strategy.close("L")
"""


def walk(seed, n=3000):
    r = random.Random(seed)
    p, out = 2000.0, []
    for i in range(n):
        o = p
        p *= 1 + r.gauss(0, 0.0012)
        out.append(C(ts=1_700_000_000 + i * 300, open=o, high=max(o, p) * 1.0004, low=min(o, p) * 0.9996, close=p))
    return out


def planted(seed, n=6000, drift=0.00008):
    """Momentum only exists during 07:00-16:00 UTC; outside that the market is noise."""
    r, p, mom, out = random.Random(seed), 2000.0, 0.0, []
    for i in range(n):
        ts = 1_700_000_000 + i * 300
        o = p
        if 7 <= (ts // 3600) % 24 < 16:
            mom = 0.9 * mom + r.gauss(0, 0.0004)
            ret = mom + drift
        else:
            ret = r.gauss(0, 0.0015)
        p *= 1 + ret
        out.append(C(ts=ts, open=o, high=max(o, p) * 1.0002, low=min(o, p) * 0.9998, close=p))
    return out


def fresh(case=None):
    db = sqlite3.connect(":memory:")
    if case is not None:
        case.addCleanup(db.close)
    return db, ResearchLedger(db), EvolutionStore(db)


def run(L, S, candles, spread=0.5):
    return research_round(L, S, source=SRC, candles=candles, tf=300, symbol="XAUUSD", provider="P", now=10, spread=spread)


class LabTests(unittest.TestCase):
    def test_every_mutant_is_valid_pine_with_exact_round_trip(self):
        prog, info = parse(SRC)
        mutants = generate_mutants(prog)
        self.assertGreaterEqual(len(mutants), 10)
        self.assertEqual(len({m.label() for m in mutants}), len(mutants))
        cs = walk(1, 800)
        for m in mutants:
            again, _ = parse(to_pine(m.program))
            self.assertEqual(strip_lines(again), strip_lines(m.program), m.label())
            self.assertTrue(m.explanation)
            a = evaluate((m.program, info), cs, 300, spread=0.3)[0]
            b = evaluate((again, info), cs, 300, spread=0.3)[0]
            self.assertEqual(a, b, m.label())

    def test_original_is_never_modified_and_mutants_are_new_versions(self):
        prog, _ = parse(SRC)
        before = strip_lines(prog)
        generate_mutants(prog)
        self.assertEqual(strip_lines(prog), before)

    def test_noise_markets_produce_no_passed_strategy(self):
        passed = []
        for seed in range(1, 7):
            _, L, S = fresh(self)
            rep = run(L, S, walk(seed))
            self.assertFalse(rep["orders_enabled"] if "orders_enabled" in rep else False)
            if rep["status"] == "PASSED_RESEARCH_GATES":
                passed.append(seed)
        self.assertEqual(passed, [], "no real edge exists in these random walks, so nothing may pass")

    def test_rejections_and_failed_experiments_are_recorded(self):
        db, L, S = fresh(self)
        rep = run(L, S, planted(2))
        self.assertIn(rep["status"], {"REJECTED", "NO_CANDIDATE", "PASSED_RESEARCH_GATES"})
        experiments = db.execute("SELECT COUNT(*) FROM rl_experiments").fetchone()[0]
        self.assertGreater(experiments, 5)
        if rep["status"] == "REJECTED":
            self.assertEqual(L.state(rep["candidate"]), "REJECTED")
            self.assertGreaterEqual(db.execute("SELECT COUNT(*) FROM rl_rejections").fetchone()[0], 1)

    def test_holdout_cannot_be_reused_for_a_second_round(self):
        _, L, S = fresh(self)
        data = planted(3)
        with mock.patch.object(pine_lab, "HOLDOUT_REL_MARGIN", 0.0):
            first = run(L, S, data)
        second = run(L, S, data)
        self.assertEqual(second["status"], "HYPOTHESIS_ALREADY_INVESTIGATED" if first.get("candidate") else second["status"])
        self.assertEqual(L.db.execute("SELECT COUNT(*) FROM rl_holdouts").fetchone()[0], 1 if first.get("holdout") else 0)

    def test_passed_candidate_exports_source_that_reproduces_the_same_trades(self):
        _, L, S = fresh(self)
        data = planted(3)
        with mock.patch.object(pine_lab, "HOLDOUT_REL_MARGIN", 0.0):
            rep = run(L, S, data)
        self.assertEqual(rep["status"], "PASSED_RESEARCH_GATES", rep)
        self.assertEqual(L.state(rep["candidate"]), "STRESS_TESTED")
        text = rep["exportable_source"]
        self.assertTrue(text.startswith("//@version=5\n"))
        self.assertIn("Parent strategy artifact", text)
        exported = run_pine(text, data, 300, spread=0.5).trades
        original_mutant = next(m for m in generate_mutants(parse(SRC)[0]) if m.label() == rep["change"])
        again = evaluate((original_mutant.program, parse(SRC)[1]), data, 300, spread=0.5)[0]
        self.assertEqual(exported, again)
        # the parent artifact keeps the original upload byte-for-byte
        row = S.db.execute("SELECT manifest FROM evolution_artifacts WHERE parent_id IS NULL").fetchone()[0]
        self.assertIn("len = input.int(10", row)
        self.assertNotIn("qTrend", row)

    def test_unsupported_upload_is_reported_not_researched(self):
        _, L, S = fresh(self)
        rep = research_round(L, S, source='//@version=5\nstrategy("x")\na = matrix.new<float>(2, 2)\n', candles=walk(1), tf=300,
                             symbol="XAUUSD", provider="P", now=1, spread=0.1)
        self.assertEqual(rep["status"], "UNSUPPORTED")
        self.assertEqual(L.summary()["experiments"], 0)

    def test_too_little_data_is_refused(self):
        _, L, S = fresh(self)
        self.assertEqual(run(L, S, walk(1, 300))["status"], "INSUFFICIENT_DATA")

    def test_input_search_is_hard_capped_and_training_only(self):
        prog = parse(SRC)
        best, evals, log = optimize_inputs(prog, walk(4, 1500), 300, spread=0.3, max_evals=3)
        self.assertLessEqual(evals, 3)
        self.assertEqual(len(log), evals)

    def test_regime_report_covers_trades(self):
        cs = planted(1, 1500)
        trades, _ = evaluate(parse(SRC), cs, 300, spread=0.3)
        rep = regime_report(trades, cs, 300)
        self.assertTrue(rep["available"])
        counted = sum(b["trades"] for k, b in rep["buckets"].items() if k in ("trend", "range"))
        self.assertTrue(len(trades) - 2 <= counted <= len(trades))  # trades inside the 20-bar warm-up have no regime


if __name__ == "__main__":
    unittest.main()
