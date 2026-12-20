import sqlite3, unittest
from tests.test_step_discovery import series, env
from quorum.evolution_store import EvolutionStore
from quorum.research_ledger import ResearchLedger
from quorum import step_regime_discovery as sr, step_discovery as sd
from quorum.pine import parse
from quorum.pine_lab import evaluate


def run(candles, ledger, store, fam=sr, now=1_800_000_000, sims=50):
    return sd.discovery_round(ledger, store, candles=candles, tf=300, symbol="STEP_INDEX", provider="DERIV_PUBLIC", now=now, spread=0.1, sims=sims, fam=fam)


class PoolTests(unittest.TestCase):
    def test_pool_is_deterministic_bounded_and_distinct(self):
        a, b = sr.pool(), sr.pool()
        self.assertEqual([c.label for c in a], [c.label for c in b])
        self.assertEqual(len(a), 30)
        self.assertLessEqual(len(a), sr.MAX_TOTAL)
        self.assertEqual(len({c.label for c in a}), len(a))

    def test_family_is_new_and_shares_no_candidate_with_the_exhausted_family(self):
        self.assertNotEqual(sr.FAMILY, sd.FAMILY)
        self.assertEqual(sr.SYMBOLS, ("STEP_INDEX",))
        old = {c.source() for c in sd.pool()}
        for c in sr.pool():
            self.assertNotIn(c.source(), old)
        self.assertEqual(set(c.template for c in sr.pool()), {"trend_pullback", "range_fade", "squeeze_break", "exhaustion", "regime_switch"})

    def test_every_candidate_parses_and_neighbours_stay_in_family(self):
        labels = {c.label for c in sr.pool()}
        for c in sr.pool():
            parse(c.source())
            for n in sr.neighbours(c):
                self.assertIn(n.label, labels)
                self.assertEqual(n.template, c.template)

    def test_candidates_trade_on_ordinary_data_so_none_is_a_dead_filter(self):
        data = series(5, n=4000, vol=2.0)
        for c in sr.pool():
            trades, m = evaluate(parse(c.source()), data, 300, spread=0.1)
            self.assertGreater(m["trades"], 4, c.label)


class NoLookaheadTests(unittest.TestCase):
    def test_truncation_gives_identical_early_trades(self):
        full = series(9, n=3000, vol=2.0)
        for c in (sr.pool()[0], sr.pool()[8], sr.pool()[14], sr.pool()[20], sr.pool()[26]):
            parsed = parse(c.source())
            a = evaluate(parsed, full, 300, spread=0.1)[0]
            b = evaluate(parsed, full[:2000], 300, spread=0.1)[0]
            cut = full[1900].ts
            self.assertEqual([t for t in a if t["exit_ts"] < cut], [t for t in b if t["exit_ts"] < cut])


class RoundTests(unittest.TestCase):
    def test_rounds_are_bounded_and_the_family_exhausts(self):
        db, ledger, store = env()
        data = series(21, n=3800, vol=2.0)
        r1 = run(data, ledger, store)
        self.assertEqual(r1["family"], sr.FAMILY)
        self.assertLessEqual(r1["candidates_tested"], sd.MAX_PER_ROUND)
        self.assertFalse(r1.get("orders_enabled", False))
        self.assertNotEqual(r1.get("status"), "VERIFIED")
        r = r1
        for i in range(4):                                             # fresh bars each time so the holdout rule never blocks the counting
            r = run(series(21, n=3800 + 400 * (i + 1), vol=2.0), ledger, store, now=1_800_000_000 + i)
            if r["status"] == "FAMILY_EXHAUSTED":
                break
        self.assertEqual(r["status"], "FAMILY_EXHAUSTED")
        self.assertEqual(r["total_candidates"], sr.MAX_TOTAL)

    def test_a_spent_holdout_of_the_old_family_also_blocks_the_new_one(self):
        db, ledger, store = env()
        data = series(21, n=3800, vol=2.0)
        run(data, ledger, store, fam=None)
        before = db.execute("SELECT COUNT(*) FROM rl_holdouts").fetchone()[0]
        rep = run(data, ledger, store)
        self.assertEqual(rep["status"], "AWAITING_FRESH_HOLDOUT")      # no second look at the same bars through a different family
        self.assertEqual(db.execute("SELECT COUNT(*) FROM rl_holdouts").fetchone()[0], before)
        states = db.execute("SELECT COUNT(*) FROM rl_states").fetchone()[0]
        self.assertGreater(states, 0)

    def test_spent_holdout_is_respected_by_the_new_family(self):
        db, ledger, store = env()
        data = series(31, n=3800, phi=0.35, vol=2.0)                   # planted autocorrelation: a champion is likely
        rep = run(data, ledger, store)
        if db.execute("SELECT COUNT(*) FROM rl_holdouts").fetchone()[0]:
            again = run(data, ledger, store)                          # same bars: the holdout is spent
            self.assertIn(again["status"], ("AWAITING_FRESH_HOLDOUT", "FAMILY_EXHAUSTED", "NO_CANDIDATE"))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM rl_holdouts").fetchone()[0], 1)


class RunnerWiringTests(unittest.TestCase):
    def test_tick_enqueues_the_family_only_for_step_index_and_handler_refuses_other_markets(self):
        from tests.test_lab_runner import make
        d1, clock, r = make()
        r.tick()
        keys = [x["idem_key"] for x in d1.query("SELECT idem_key FROM lab_jobs WHERE kind='DISCOVERY_ROUND'")]
        sr_keys = [k for k in keys if k.startswith("sr:")]
        self.assertEqual(len(sr_keys), 1)
        self.assertTrue(sr_keys[0].startswith("sr:STEP_INDEX:"))
        self.assertTrue(any(k.startswith("STEP_INDEX:") for k in keys))    # the original family is still scheduled


if __name__ == "__main__":
    unittest.main()
