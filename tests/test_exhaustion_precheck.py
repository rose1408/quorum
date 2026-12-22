import sqlite3, unittest
from unittest import mock
from quorum import step_discovery as sd, step_regime_discovery as sr, step_index_spec as spec
from quorum.evolution import register_strategy
from quorum.research_ledger import ResearchLedger
from tests.test_lab_runner import make


def ids(fam=None):
    """Independent re-derivation of the identities (not through the helper), to prove the helper matches the historic construction."""
    name = fam.FAMILY if fam else sd.FAMILY
    pool = fam.pool if fam else sd.pool
    return [register_strategy(source=c.source(), language="pine", symbol="STEP_INDEX", provider="DERIV_PUBLIC", timeframe=300,
                              settings={"discovery": c.label, "family": name, "min_stop_price": spec.MIN_STOP_PRICE}).artifact_id for c in pool(spec.MIN_STOP_PRICE)]


def put(db, aid, *states):
    for st in states:
        db.execute("INSERT INTO rl_states(artifact_id,root_id,state,at,evidence) VALUES (?,?,?,?,?)", (aid, aid, st, 1, "{}"))


def check(ledger, fam=None):
    return sd.exhaustion_status(ledger, symbol="STEP_INDEX", provider="DERIV_PUBLIC", tf=300, floor=spec.MIN_STOP_PRICE, fam=fam)


class ExhaustionStatus(unittest.TestCase):
    def fresh(self):
        db = sqlite3.connect(":memory:")
        return db, ResearchLedger(db)

    def test_both_families_are_exhausted_only_when_every_candidate_is_rejected(self):
        for fam, n in ((None, 60), (sr, 30)):
            db, led = self.fresh()
            a = ids(fam)
            self.assertEqual(len(a), n)
            for aid in a:
                put(db, aid, "DRAFT", "REJECTED")
            self.assertEqual(check(led, fam), {"status": "EXHAUSTED", "total": n})

    def test_one_untested_or_draft_candidate_means_incomplete_and_the_full_gated_path_runs(self):
        db, led = self.fresh()
        a = ids(sr)
        for aid in a[:-1]:
            put(db, aid, "DRAFT", "REJECTED")
        self.assertEqual(check(led, sr)["status"], "INCOMPLETE")                     # untracked
        self.assertEqual(check(led, sr)["untested"], 1)
        put(db, a[-1], "DRAFT")
        self.assertEqual(check(led, sr)["status"], "INCOMPLETE")                     # tracked but still DRAFT: owed its evaluation

    def test_interrupted_round_is_not_exhausted_so_it_is_swept_by_the_full_path(self):
        for stuck in ("VALIDATED", "BACKTESTED"):
            db, led = self.fresh()
            for i, aid in enumerate(ids(sr)):
                put(db, aid, *(("DRAFT", stuck) if i == 3 else ("DRAFT", "REJECTED")))
            self.assertEqual(check(led, sr)["status"], "INTERRUPTED")

    def test_unknown_state_is_never_treated_as_done(self):
        db, led = self.fresh()
        for i, aid in enumerate(ids(sr)):
            put(db, aid, "DRAFT", "SOMETHING_NEW" if i == 0 else "REJECTED")
        r = check(led, sr)
        self.assertEqual(r["status"], "INCOMPLETE")
        self.assertTrue(r["unrecognised_state"])

    def test_unavailable_ledger_fails_closed(self):
        class Broken:
            class db:
                @staticmethod
                def execute(*a, **k):
                    raise RuntimeError("D1 unavailable")
        self.assertEqual(check(Broken, sr)["status"], "UNAVAILABLE")
        db = sqlite3.connect(":memory:")                                                # table missing: nothing is established
        class NoTable:
            pass
        NoTable.db = db
        self.assertEqual(check(NoTable, sr)["status"], "UNAVAILABLE")

    def test_empty_pool_is_not_exhaustion(self):
        db, led = self.fresh()
        fake = mock.Mock(FAMILY="x", pool=lambda floor: [])
        self.assertEqual(check(led, fake)["status"], "UNAVAILABLE")

    def test_the_check_is_data_independent_and_reads_only(self):
        db, led = self.fresh()
        for aid in ids():
            put(db, aid, "DRAFT", "REJECTED")
        n = db.execute("SELECT COUNT(*) FROM rl_states").fetchone()[0]
        self.assertEqual(check(led)["status"], "EXHAUSTED")
        self.assertEqual(db.execute("SELECT COUNT(*) FROM rl_states").fetchone()[0], n)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM rl_holdouts").fetchone()[0], 0)

    def test_agrees_with_the_full_round_on_exhaustion(self):
        from tests.test_step_discovery import series
        db = sqlite3.connect(":memory:")
        from quorum.evolution_store import EvolutionStore
        led, store = ResearchLedger(db), EvolutionStore(db, baseline_markets=("STEP_INDEX",))
        for aid in ids(sr):
            put(db, aid, "DRAFT", "REJECTED")
        self.assertEqual(check(led, sr)["status"], "EXHAUSTED")
        r = sd.discovery_round(led, store, candles=series(21, n=3800), tf=300, symbol="STEP_INDEX", provider="DERIV_PUBLIC", now=1_800_000_000, spread=0.1, fam=sr)
        self.assertEqual(r["status"], "FAMILY_EXHAUSTED")
        self.assertEqual(db.execute("SELECT COUNT(*) FROM rl_holdouts").fetchone()[0], 0)


class RunnerEarlyExit(unittest.TestCase):
    def _job(self, family, rejected):
        from quorum.d1 import D1Connection
        d1, clk, r = make()
        conn = D1Connection(d1)
        led = ResearchLedger(conn)
        fam = sr if family == "step-regime-v1" else None
        for i, aid in enumerate(ids(fam)):
            if rejected is True or i < rejected:
                conn.execute("INSERT INTO rl_states(artifact_id,root_id,state,at,evidence) VALUES (?,?,?,?,?)", (aid, aid, "DRAFT", 1, "{}"))
                conn.execute("INSERT INTO rl_states(artifact_id,root_id,state,at,evidence) VALUES (?,?,?,?,?)", (aid, aid, "REJECTED", 2, "{}"))
        conn.commit()
        params = {"symbol": "STEP_INDEX", "provider": "DERIV_PUBLIC", "tf": 300}
        if family:
            params["family"] = family
        r.queue.enqueue("DISCOVERY_ROUND", f"{family or 'orig'}:T", params, clk.t)
        return d1, clk, r

    def test_exhausted_family_returns_before_any_candle_is_loaded_or_qualified(self):
        for family in (None, "step-regime-v1"):
            d1, clk, r = self._job(family, True)
            with mock.patch("quorum.lab_runner.qualify", side_effect=AssertionError("qualification must not run")) as q:
                r.run_one()
            row = [x for x in d1.query("SELECT status,result_json FROM lab_jobs WHERE idem_key=?", [f"{family or 'orig'}:T"])][0]
            self.assertEqual(row["status"], "DONE")
            import json
            res = json.loads(row["result_json"])
            self.assertEqual((res["status"], res["exhaustion_check"], res["orders_enabled"]), ("FAMILY_EXHAUSTED", "EARLY", False))
            self.assertEqual(q.call_count, 0)
            self.assertEqual(d1.query("SELECT COUNT(*) n FROM rl_holdouts")[0]["n"], 0)

    def test_partially_tested_family_still_takes_the_fully_gated_path(self):
        d1, clk, r = self._job("step-regime-v1", 10)
        with mock.patch("quorum.lab_runner.qualify", return_value=([], {"reason": "TEST", "qualified_bars": 0})) as q, \
             mock.patch("quorum.lab_runner.qualified_candles", return_value=[]):
            r.run_one()
        self.assertEqual(q.call_count, 1)
        import json
        res = json.loads(d1.query("SELECT result_json FROM lab_jobs WHERE idem_key='step-regime-v1:T'")[0]["result_json"])
        self.assertEqual(res["status"], "DATA_NOT_QUALIFIED")                         # untested candidates remain, so the qualification gate still decides

    def test_untouched_ledger_and_other_markets_take_the_gated_path(self):
        d1, clk, r = self._job("step-regime-v1", 0)
        with mock.patch("quorum.lab_runner.qualify", return_value=([], {"reason": "TEST", "qualified_bars": 0})) as q, \
             mock.patch("quorum.lab_runner.qualified_candles", return_value=[]):
            r.run_one()
        self.assertEqual(q.call_count, 1)

    def test_ledger_read_failure_fails_closed_into_the_gated_path(self):
        d1, clk, r = self._job("step-regime-v1", True)
        with mock.patch("quorum.step_discovery.exhaustion_status", return_value={"status": "UNAVAILABLE", "reason": "X", "total": 0}), \
             mock.patch("quorum.lab_runner.qualify", return_value=([], {"reason": "TEST", "qualified_bars": 0})) as q, \
             mock.patch("quorum.lab_runner.qualified_candles", return_value=[]):
            r.run_one()
        self.assertEqual(q.call_count, 1)


class ControlSignalsPropagate(unittest.TestCase):
    def _broken(self, exc):
        class L:
            class db:
                @staticmethod
                def execute(*a, **k):
                    raise exc
        return L

    def test_quota_error_is_not_swallowed_by_the_precheck(self):
        from quorum.d1 import D1QuotaError
        with self.assertRaises(D1QuotaError):
            check(self._broken(D1QuotaError("daily read budget")), sr)

    def test_stale_fence_is_not_swallowed_by_the_precheck(self):
        from quorum.lab_jobs import StaleFence
        with self.assertRaises(StaleFence):
            check(self._broken(StaleFence("superseded")), sr)

    def test_other_read_errors_still_fail_closed(self):
        from quorum.d1 import D1Error
        self.assertEqual(check(self._broken(D1Error("transient")), sr)["status"], "UNAVAILABLE")

    def test_runner_job_with_quota_error_in_the_precheck_takes_the_runner_quota_path_and_never_reaches_qualification(self):
        from quorum.d1 import D1QuotaError
        d1, clk, r = RunnerEarlyExit()._job("step-regime-v1", True)
        with mock.patch("quorum.step_discovery.exhaustion_status", side_effect=D1QuotaError("daily read budget")), \
             mock.patch("quorum.lab_runner.qualify", side_effect=AssertionError("must not qualify")) as q:
            try:
                r.run_one()
            except D1QuotaError:
                pass                                             # the runner's own quota handling decides; the precheck must not convert it
        self.assertEqual(q.call_count, 0)
        row = d1.query("SELECT status,result_json FROM lab_jobs WHERE idem_key='step-regime-v1:T'")[0]
        self.assertNotEqual(row["status"], "DONE")               # never recorded as an (early) exhausted result

    def test_identity_helper_matches_the_ids_a_real_round_registers(self):
        from tests.test_step_discovery import series
        from quorum.evolution_store import EvolutionStore
        for fam in (sr,):
            db = sqlite3.connect(":memory:")
            led, store = ResearchLedger(db), EvolutionStore(db, baseline_markets=("STEP_INDEX",))
            sd.discovery_round(led, store, candles=series(21, n=3800), tf=300, symbol="STEP_INDEX", provider="DERIV_PUBLIC", now=1_800_000_000, spread=0.1, sims=20,
                               floor=spec.MIN_STOP_PRICE, fam=fam)
            tracked = {r[0] for r in db.execute("SELECT DISTINCT artifact_id FROM rl_states")}
            derived = set(ids(fam))
            self.assertTrue(tracked)
            self.assertTrue(tracked <= derived)                  # every candidate a real round tracked has an identity the precheck derives, byte for byte
            self.assertEqual(set(i.artifact_id if hasattr(i, "artifact_id") else i for i in
                                 [sd.candidate_artifact(c, symbol="STEP_INDEX", provider="DERIV_PUBLIC", tf=300, family_name=fam.FAMILY, floor=spec.MIN_STOP_PRICE)
                                  for c in fam.pool(spec.MIN_STOP_PRICE)]), derived)

    def test_original_family_identities_match_the_historic_construction(self):
        got = {sd.candidate_artifact(c, symbol="STEP_INDEX", provider="DERIV_PUBLIC", tf=300, family_name=sd.FAMILY, floor=spec.MIN_STOP_PRICE).artifact_id
               for c in sd.pool(spec.MIN_STOP_PRICE)}
        self.assertEqual(got, set(ids(None)))
        self.assertEqual(len(got), 60)


if __name__ == "__main__":
    unittest.main()
