import sqlite3, unittest
import random
from tests.test_step_discovery import series
from quorum.evolution_store import EvolutionStore
from quorum.research_ledger import ResearchLedger
from quorum import smc_discovery as smc, step_discovery as sd
from quorum.pine import parse
from quorum.pine_lab import evaluate


class PoolTests(unittest.TestCase):
    def test_pool_is_deterministic_bounded_and_distinct(self):
        a, b = smc.pool(), smc.pool()
        self.assertEqual([c.label for c in a], [c.label for c in b])
        self.assertLessEqual(len(a), smc.MAX_TOTAL)
        self.assertEqual(len({c.label for c in a}), len(a))

    def test_family_is_separate_from_step_discovery(self):
        self.assertNotEqual(smc.FAMILY, sd.FAMILY)
        self.assertEqual(set(smc.SYMBOLS), {"XAUUSD", "US30", "BTCUSD"})

    def test_every_candidate_parses_and_neighbours_stay_in_pool(self):
        labels = {c.label for c in smc.pool()}
        for c in smc.pool():
            parse(c.source())
            for n in smc.neighbours(c):
                self.assertIn(n.label, labels)
                self.assertEqual(n.template, c.template)


class NoLookaheadTests(unittest.TestCase):
    def test_truncation_gives_identical_early_trades(self):
        full = series(7, n=3000, vol=3.0, start=2000.0)
        for c in (smc.pool()[0], smc.pool()[16], smc.pool()[20]):
            parsed = parse(c.source())
            a = evaluate(parsed, full, 300, spread=0.1)[0]
            b = evaluate(parsed, full[:2000], 300, spread=0.1)[0]
            cut = full[1900].ts
            ea = [t for t in a if t["exit_ts"] < cut]
            eb = [t for t in b if t["exit_ts"] < cut]
            self.assertEqual(ea, eb)


class StopNullTests(unittest.TestCase):
    def test_null_is_a_probability_and_is_deterministic(self):
        hold = series(3, n=600, vol=2.0, start=500.0)
        trades = [{"side": "long", "entry_comment": "3.0|4.5"}, {"side": "short", "entry_comment": "3.0|4.5"}] * 4
        p1 = smc.stop_null(None, trades, hold, 0.1, 0.01, seed=1, sims=100)
        p2 = smc.stop_null(None, trades, hold, 0.1, 0.01, seed=1, sims=100)
        self.assertEqual(p1, p2)
        self.assertTrue(0 < p1 <= 1)

    def test_null_refuses_without_recorded_distances(self):
        hold = series(3, n=600)
        self.assertIsNone(smc.stop_null(None, [{"side": "long"}], hold, 0.1, 0.0, seed=1, sims=10))


class RoundTests(unittest.TestCase):
    def test_round_runs_in_the_family_and_never_exports_or_enables_orders(self):
        db = sqlite3.connect(":memory:"); ledger = ResearchLedger(db); store = EvolutionStore(db, baseline_markets=("XAUUSD",))
        candles = series(11, n=3800, vol=3.0, start=2000.0)
        rep = sd.discovery_round(ledger, store, candles=candles, tf=300, symbol="XAUUSD", provider="BIQUOTE_AGGREGATE", now=1_800_000_000, spread=0.3, sims=50, fam=smc)
        self.assertFalse(rep.get("orders_enabled", False))
        self.assertNotIn("ctrader", {k.lower() for k in rep})
        self.assertNotEqual(rep.get("status"), "VERIFIED")
        rows = db.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()
        self.assertTrue(rows[0] > 0)


if __name__ == "__main__":
    unittest.main()
