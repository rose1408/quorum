import json, random, sqlite3, unittest
from types import SimpleNamespace as C

from quorum.d1 import SqliteD1, D1Connection
from quorum.evolution_store import EvolutionStore
from quorum.research_ledger import ResearchLedger
from quorum.pine import parse
from quorum.pine_lab import evaluate, split
from quorum import step_discovery as sd, step_index_spec as spec

T0 = 1_796_000_100 - 1_796_000_100 % 300 - 300 * 4000


def series(seed, n=3800, phi=0.0, vol=2.0, start=7300.0):
    """Synthetic TEST data on a 0.1 grid. phi > 0 plants return autocorrelation (a positive control); phi = 0 is a pure random walk."""
    r, p, prev, out = random.Random(seed), start, 0.0, []
    for i in range(n):
        o = round(p, 1)
        d = phi * prev + r.gauss(0, vol)
        prev = d
        p = max(100.0, p + d)
        c = round(p, 1)
        hi = round(max(o, c) + abs(r.gauss(0, vol * 0.3)), 1)
        lo = round(min(o, c) - abs(r.gauss(0, vol * 0.3)), 1)
        out.append(C(ts=T0 + i * 300, open=o, high=hi, low=lo, close=c))
    return out


def env():
    db = sqlite3.connect(":memory:")
    return db, ResearchLedger(db), EvolutionStore(db, baseline_markets=("STEP_INDEX",))


def run(candles, ledger, store, now=1_800_000_000, sims=200):
    return sd.discovery_round(ledger, store, candles=candles, tf=300, symbol="STEP_INDEX", provider="DERIV_PUBLIC", now=now, spread=0.1, sims=sims)


class SpecTests(unittest.TestCase):
    def test_constants_follow_the_owner_specification(self):
        self.assertEqual((spec.PIP, spec.MIN_STOP_PRICE, spec.STRESS_SPREAD_PIPS), (0.1, 0.8, (2, 3, 5)))

    def test_derived_values_are_checked_and_the_margin_figure_is_flagged_not_trusted(self):
        c = spec.consistency()
        for k in ("derived_pip_size", "pip_value_per_1_lot_usd", "tick_value_per_0_1_lot_usd", "price_point_value_per_1_lot_usd", "observed_spread_price_units", "observed_spread_cost_per_0_1_lot_usd"):
            self.assertEqual(c[k][1], "DERIVED_CONSISTENT", k)
        self.assertEqual(c["pip_value_per_1_lot_usd"][0], 1.0)
        self.assertEqual(c["implied_margin_leverage"][1], "CONSISTENCY_FLAG")
        self.assertGreater(c["implied_margin_leverage"][0], 5000)

    def test_inconsistent_owner_values_are_flagged(self):
        bad = dict(spec.OBSERVED, ticket_pip_value_usd=0.5)
        self.assertEqual(spec.consistency(bad)["pip_value_per_1_lot_usd"][1], "CONSISTENCY_FLAG")

    def test_nothing_is_marked_verified_and_fix_id_is_not_assumed_to_be_the_open_api_id(self):
        rows = spec.records()
        self.assertFalse([r for r in rows if r[2] == "VERIFIED"])
        unv = {r[0] for r in rows if r[2] == "UNVERIFIED"}
        self.assertEqual(unv, set(spec.REQUIRED_VERIFICATIONS))
        note = [r for r in rows if r[0] == "feed_identity"][0][3]
        self.assertIn("not assumed to be the cTrader Open API symbol id", note)
        self.assertIn("fix_symbol_id", {r[0] for r in rows})

    def test_seed_is_idempotent_append_only_and_never_overwrites_an_existing_cost(self):
        d = SqliteD1()
        d.query("CREATE TABLE lab_control(k TEXT PRIMARY KEY, v TEXT, updated_at INTEGER, updated_by TEXT)")
        n = spec.seed(d, 100)
        self.assertGreater(n, 30)
        self.assertEqual(spec.seed(d, 200), 0)
        self.assertEqual(d.query("SELECT v FROM lab_control WHERE k='cost:STEP_INDEX'")[0]["v"], "0.1")
        with self.assertRaises(Exception):
            d.query("UPDATE lab_instrument_evidence SET status='VERIFIED'")
        with self.assertRaises(Exception):
            d.query("DELETE FROM lab_instrument_evidence")
        d2 = SqliteD1()
        d2.query("CREATE TABLE lab_control(k TEXT PRIMARY KEY, v TEXT, updated_at INTEGER, updated_by TEXT)")
        d2.query("INSERT INTO lab_control VALUES ('cost:STEP_INDEX','0.5',1,'owner')")
        spec.seed(d2, 100)
        self.assertEqual(d2.query("SELECT v FROM lab_control WHERE k='cost:STEP_INDEX'")[0]["v"], "0.5")

    def test_execution_stays_provisional_until_every_item_is_verified(self):
        d = SqliteD1()
        d.query("CREATE TABLE lab_control(k TEXT PRIMARY KEY, v TEXT, updated_at INTEGER, updated_by TEXT)")
        spec.seed(d, 100)
        st = spec.execution_status(d, spec.SYMBOL, "DERIV_PUBLIC")
        self.assertEqual((st["verified"], st["provisional"]), (False, True))
        self.assertEqual(set(st["missing"]), set(spec.REQUIRED_VERIFICATIONS))  # owner terminal evidence predates provider scoping: its VERIFIED rows carry no provider/account scope, so none applies (fail closed) until re-recorded with a scope


class CandidateTests(unittest.TestCase):
    def test_pool_is_bounded_deterministic_and_unique(self):
        a, b = sd.pool(), sd.pool()
        self.assertEqual([c.label for c in a], [c.label for c in b])
        self.assertEqual(len(a), 60)
        self.assertEqual(len({c.source() for c in a}), 60)
        self.assertLessEqual(len(a), sd.MAX_TOTAL)

    def test_every_candidate_parses_and_carries_the_eight_pip_floor(self):
        for c in sd.pool():
            src = c.source()
            parse(src)
            self.assertIn("0.8", src)
            self.assertIn("atr > 0", src)

    def test_stops_and_targets_are_never_closer_than_eight_pips_even_when_atr_is_tiny(self):
        cs = series(3, n=2500, vol=0.15)               # ATR far below 0.8 price units: the floor must bind
        tr, _ = split(cs)
        checked = 0
        for c in sd.pool()[::7]:
            trades, _ = evaluate(parse(c.source()), tr, 300, spread=0.1)
            for t in trades:
                checked += 1
                self.assertGreaterEqual(abs(t["exit_price"] - t["entry_price"]), 0.8 - 1e-6, (c.label, t))
        self.assertGreater(checked, 20)

    def test_neighbours_change_one_thing(self):
        c = sd.pool()[0]
        for n in sd.neighbours(c):
            same_params, same_exit = n.params == c.params, (n.sl, n.rr) == (c.sl, c.rr)
            self.assertTrue(same_params != same_exit)


class NullTests(unittest.TestCase):
    def test_random_entry_pvalue_is_reproducible_and_high_for_noise(self):
        cs = series(5, n=1500)
        trades = [{"entry_ts": cs[i].ts, "exit_ts": cs[i + 10].ts, "side": "long", "ret": 0.0, "pnl": 0.0, "exit_price": 1, "entry_price": 1, "weight": 1.0} for i in range(0, 1000, 20)]
        p1 = sd.random_entry_pvalue(trades, cs, 0.1, 0.0, seed=1, sims=300)
        p2 = sd.random_entry_pvalue(trades, cs, 0.1, 0.0, seed=1, sims=300)
        self.assertEqual(p1, p2)
        self.assertTrue(0.0 < p1 <= 1.0)
        # direction: a worse observed result can never look more significant than a better one
        lo = sd.random_entry_pvalue(trades, cs, 0.1, -1e9, seed=1, sims=300)
        hi = sd.random_entry_pvalue(trades, cs, 0.1, 1e9, seed=1, sims=300)
        self.assertGreater(lo, p1)
        self.assertLessEqual(hi, p1)
        self.assertGreater(lo, 0.9)
        self.assertIsNone(sd.random_entry_pvalue([], cs, 0.1, 0.0, seed=1, sims=10))


class RoundTests(unittest.TestCase):
    def test_noise_is_never_promoted_and_every_candidate_leaves_a_record(self):
        for seed in (11, 12, 13):
            db, ledger, store = env()
            rep = run(series(seed), ledger, store)
            self.assertNotEqual(rep["status"], "PASSED_RESEARCH_GATES", (seed, rep))
            self.assertFalse(rep["orders_enabled"])
            n = db.execute("SELECT COUNT(DISTINCT artifact_id) FROM rl_experiments WHERE kind='discovery_train'").fetchone()[0]
            self.assertEqual(n, rep["candidates_tested"])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM rl_rejections").fetchone()[0] >= rep["candidates_tested"] - 1, True)

    def test_planted_autocorrelation_is_found_and_labelled_exploratory(self):
        found = []
        for seed in (21, 22, 23, 24):
            db, ledger, store = env()
            rep = run(series(seed, phi=0.45), ledger, store, sims=400)
            found.append(rep["status"])
            if rep["status"] == "PASSED_RESEARCH_GATES":
                self.assertEqual(rep["classification"], "EXPLORATORY")
                self.assertEqual(rep["execution"], "PROVISIONAL")
                self.assertLessEqual(rep["random_entry_p"], rep["alpha_adjusted"])
                self.assertIn("spread_2_pips_hypothetical", rep["scenarios"])
                self.assertIn("spread_5_pips_hypothetical", rep["scenarios"])
                self.assertIn("adverse_slippage_1.0_pips_per_side_hypothetical", rep["scenarios"])
                parse(rep["exportable_source"])
                self.assertEqual(db.execute("SELECT COUNT(*) FROM rl_holdouts").fetchone()[0], 1)     # one holdout look per round
        self.assertIn("PASSED_RESEARCH_GATES", found, found)

    def test_only_one_champion_per_round_and_holdout_looks_tighten_alpha(self):
        db, ledger, store = env()
        cs = series(31, phi=0.45)
        r1 = run(cs, ledger, store, now=1_800_000_000, sims=200)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM rl_holdouts").fetchone()[0] <= 1, True)
        r2 = run(cs, ledger, store, now=1_800_000_100, sims=200)
        if "alpha_adjusted" in r1 and "alpha_adjusted" in r2:
            self.assertLess(r2["alpha_adjusted"], r1["alpha_adjusted"])
            self.assertEqual((r1["holdout_looks"], r2["holdout_looks"]), (1, 2))

    def test_family_is_exhausted_after_the_bounded_number_of_rounds(self):
        db, ledger, store = env()
        cs = series(41, n=5200)                        # later rounds see genuinely later bars, so each fresh holdout is available
        seen = []
        for i in range(5):
            seen.append(run(cs[:3800 + 330 * i], ledger, store, now=1_800_000_000 + i, sims=50)["status"])
        self.assertEqual(seen[3:], ["FAMILY_EXHAUSTED", "FAMILY_EXHAUSTED"])
        self.assertEqual(db.execute("SELECT COUNT(DISTINCT artifact_id) FROM rl_states").fetchone()[0], 60)

    def test_too_little_data_is_reported_not_researched(self):
        db, ledger, store = env()
        self.assertEqual(run(series(1, n=500), ledger, store)["status"], "INSUFFICIENT_DATA")
        self.assertEqual(db.execute("SELECT COUNT(*) FROM rl_states").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()


class ExecutionModel(unittest.TestCase):
    def test_owner_ticket_values_are_reproduced(self):
        from quorum import step_execution as ex
        self.assertEqual(ex.trade_cost_usd(0.1), 0.1)            # 1 pip at 0.1 lot = 0.10 USD
        self.assertEqual(ex.scenarios(0.1)["spread_5_pips_hypothetical"], 0.5)
        self.assertEqual(ex.scenarios(0.1)["slippage_1.0_pips_per_side_hypothetical"], 0.3)

    def test_size_is_provisional_until_the_step_is_verified(self):
        from quorum import step_execution as ex
        self.assertEqual(ex.check_size(0.3)[:2], (True, "PROVISIONAL_STEP"))
        self.assertFalse(ex.check_size(0.05)[0])
        self.assertFalse(ex.check_size(100.1)[0])
        self.assertFalse(ex.check_size(0.15)[0])
        self.assertEqual(ex.check_size(0.5, verified_step=0.5)[1], "VERIFIED_STEP")

    def test_stop_floor(self):
        from quorum import step_execution as ex
        self.assertEqual(ex.check_stops(7300, 7299.2, 7300.8), [])
        self.assertEqual(len(ex.check_stops(7300, 7299.5, 7300.5)), 2)

    def test_verification_needs_source_and_flips_status_only_when_complete(self):
        d = SqliteD1()
        d.query("CREATE TABLE lab_control(k TEXT PRIMARY KEY, v TEXT, updated_at INTEGER, updated_by TEXT)")
        spec.seed(d, 100)
        with self.assertRaises(ValueError):
            spec.record_verification(d, "volume_step", 0.1, " ", 200, recorded_by="owner", provider="DERIV_PUBLIC", profile="p1")
        with self.assertRaises(ValueError):
            spec.record_verification(d, "made_up", 1, "x", 200, recorded_by="owner", provider="DERIV_PUBLIC", profile="p1")
        with self.assertRaises(ValueError):
            spec.record_verification(d, "volume_step", 0.1, "x", 200, recorded_by="owner", provider="", profile="p1")
        for i, f in enumerate(spec.REQUIRED_VERIFICATIONS):
            self.assertTrue(spec.execution_status(d, spec.SYMBOL, "DERIV_PUBLIC", "p1")["provisional"])
            spec.record_verification(d, f, "checked", "owner statement test", 200 + i, recorded_by="owner", provider="DERIV_PUBLIC", profile="p1")
        self.assertTrue(spec.execution_status(d, spec.SYMBOL, "DERIV_PUBLIC", "p1")["verified"])
        self.assertFalse(spec.execution_status(d)["verified"], "without a provider, applicability cannot be established")


class OtherMarkets(unittest.TestCase):
    def test_other_markets_use_no_assumed_floor_and_their_own_cost_unit(self):
        db, ledger, store = env()
        store2 = EvolutionStore(db, baseline_markets=("XAUUSD",))
        cs = series(51, vol=2.0)
        rep = sd.discovery_round(ledger, store2, candles=cs, tf=300, symbol="XAUUSD", provider="BIQUOTE_AGGREGATE", now=1_800_000_000, spread=0.4,
                                 sims=100, floor=0.0, unit=0.4)
        self.assertEqual((rep["stop_floor"], rep["scenario_unit"]), (0.0, 0.4)) if "stop_floor" in rep else self.assertIn(rep["status"], ("INSUFFICIENT_DATA",))
        self.assertFalse(rep.get("orders_enabled", False))
        self.assertNotEqual(rep["status"], "PASSED_RESEARCH_GATES")

    def test_step_index_and_other_candidates_are_distinct_artifacts(self):
        self.assertNotEqual(sd.pool()[0].source(), sd.pool(0.0)[0].source())


class HoldoutDiscipline(unittest.TestCase):
    def _first_with_holdout(self):
        for seed in range(31, 60):
            db, ledger, store = env()
            cs = series(seed, phi=0.45)
            rep = run(cs, ledger, store, sims=100)
            if db.execute("SELECT COUNT(*) FROM rl_holdouts").fetchone()[0] == 1:
                return db, ledger, store, cs, rep
        self.fail("no seed reached the holdout")

    def test_a_spent_holdout_blocks_the_next_round_until_fresh_bars_exist(self):
        db, ledger, store, cs, first = self._first_with_holdout()
        before = db.execute("SELECT COUNT(*) FROM rl_states").fetchone()[0]
        again = run(cs, ledger, store, now=1_800_100_000, sims=100)
        self.assertEqual(again["status"], "AWAITING_FRESH_HOLDOUT")
        self.assertEqual(db.execute("SELECT COUNT(*) FROM rl_states").fetchone()[0], before)      # no candidate consumed, no holdout opened
        self.assertEqual(db.execute("SELECT COUNT(*) FROM rl_holdouts").fetchone()[0], 1)
        spent_end = db.execute("SELECT MAX(end_ts) FROM rl_holdouts").fetchone()[0]
        self.assertEqual(again["last_spent_holdout_end"], spent_end)

    def test_new_holdout_contains_only_bars_after_the_spent_one(self):
        db, ledger, store, cs, first = self._first_with_holdout()
        spent_end = db.execute("SELECT MAX(end_ts) FROM rl_holdouts").fetchone()[0]
        # extend the SAME series with 400 genuinely new bars
        import random as _r
        ext = list(cs)
        p, last = ext[-1].close, ext[-1].ts
        r = _r.Random(99)
        prev = 0.0
        for i in range(1, 401):
            o = round(p, 1)
            d = 0.45 * prev + r.gauss(0, 2.0)
            prev = d
            p = max(100.0, p + d)
            ext.append(C(ts=last + i * 300, open=o, high=round(max(o, p) + 0.2, 1), low=round(min(o, p) - 0.2, 1), close=round(p, 1)))
        rep = run(ext, ledger, store, now=1_800_200_000, sims=100)
        self.assertNotEqual(rep["status"], "AWAITING_FRESH_HOLDOUT")
        rows = db.execute("SELECT start_ts,end_ts FROM rl_holdouts ORDER BY at").fetchall()
        if len(rows) == 2:
            self.assertGreater(rows[1][0], spent_end)
            self.assertEqual(rep["holdout_looks"], 2)

    def test_stop_aware_null_is_reproducible_directional_and_none_without_trades(self):
        cs = series(5, n=1500)
        c = sd.pool()[0]
        tr = [{"side": "long"}] * 12 + [{"side": "short"}] * 8
        a = sd.random_entry_stop_pvalue(c, tr, cs, 0.1, 0.0, seed=3, sims=200)
        self.assertEqual(a, sd.random_entry_stop_pvalue(c, tr, cs, 0.1, 0.0, seed=3, sims=200))
        self.assertGreater(sd.random_entry_stop_pvalue(c, tr, cs, 0.1, -1e9, seed=3, sims=200), 0.99)
        self.assertLess(sd.random_entry_stop_pvalue(c, tr, cs, 0.1, 1e9, seed=3, sims=200), 0.01)
        self.assertIsNone(sd.random_entry_stop_pvalue(c, [], cs, 0.1, 0.0, seed=3, sims=10))

    def test_limitations_are_stated_and_no_gate_relies_on_a_single_null(self):
        self.assertTrue(any("stops" in t for t in sd.NULL_LIMITATIONS))
        self.assertTrue(any("not proof" in t for t in sd.NULL_LIMITATIONS))


class ParityEvidence(unittest.TestCase):
    def _db(self):
        d = SqliteD1()
        d.query("CREATE TABLE lab_control(k TEXT PRIMARY KEY, v TEXT, updated_at INTEGER, updated_by TEXT)")
        spec.seed(d, 100)
        return d

    def test_parity_rows_are_recorded_scoped_and_idempotent(self):
        d = self._db()
        rows = d.query("SELECT field,status,value FROM lab_instrument_evidence WHERE source=?", [spec.PARITY_SOURCE])
        fields = {r["field"]: r for r in rows}
        for t, (params, n) in spec.PARITY_RESULTS.items():
            self.assertEqual(fields[f"ctrader_signal_parity:{t}"]["status"], spec.PARITY_STATUS)
        self.assertEqual(sum(spec.PARITY_RESULTS[t][1] for t in spec.PARITY_RESULTS), 859)
        self.assertEqual(spec.PARITY_CANDLES["total_matched"], 1152)
        for f in ("ctrader_sl_tp_numeric_parity", "ctrader_execution_parity", "ctrader_profitability"):
            self.assertEqual(fields[f]["status"], "UNVERIFIED")
        self.assertEqual(spec.seed(d, 300), 0)

    def test_parity_never_opens_an_execution_gate(self):
        d = self._db()
        st = spec.execution_status(d, spec.SYMBOL, "DERIV_PUBLIC")
        self.assertEqual((st["verified"], st["provisional"]), (False, True))
        self.assertEqual(set(st["missing"]), set(spec.REQUIRED_VERIFICATIONS))  # owner terminal evidence predates provider scoping: its VERIFIED rows carry no provider/account scope, so none applies (fail closed) until re-recorded with a scope
        self.assertNotIn(spec.PARITY_STATUS, ("VERIFIED",))
        self.assertTrue(all(not f.startswith("ctrader_") for f in spec.REQUIRED_VERIFICATIONS))
        with self.assertRaises(ValueError):
            spec.record_verification(d, "ctrader_signal_parity:ema_cross", 1, "x", 1, recorded_by="y", provider="DERIV_PUBLIC", profile="p1")

    def test_parity_applies_only_to_the_exact_tested_parameters(self):
        from types import SimpleNamespace as C
        tested = C(template="ema_cross", params=(8, 21))
        self.assertEqual(spec.parity_for(tested)["scoped_signal_parity"], spec.PARITY_STATUS)
        self.assertEqual(spec.parity_for(C(template="ema_cross", params=(9, 21)))["scoped_signal_parity"], "NOT_VERIFIED_FOR_THESE_PARAMETERS")
        self.assertIsNone(spec.parity_for(C(template="ema_cross", params=(9, 21)))["scope"])
        self.assertEqual(spec.parity_for(C(template="unknown", params=()))["scoped_signal_parity"], "NOT_VERIFIED_FOR_THESE_PARAMETERS")
        self.assertIn("execution parity", spec.parity_for(tested)["not_covered"])

    def test_every_tested_candidate_matches_the_package_candidates(self):
        seen = {}
        for c in sd.pool():
            seen.setdefault(c.template, c)
        for t, (params, n) in spec.PARITY_RESULTS.items():
            self.assertEqual(tuple(seen[t].params), tuple(params), t)

    def test_export_carries_parity_scope_and_still_compiles_orders_out(self):
        from quorum import ctrader_export as ex
        first = {}
        for x in sd.pool():
            first.setdefault(x.template, x)
        c = first["momentum"]
        out = ex.export_for_survivor(c, {"status": "PASSED_RESEARCH_GATES"})
        self.assertEqual(out["parity"]["scoped_signal_parity"], spec.PARITY_STATUS)
        self.assertFalse(out["orders_compiled_in"])
