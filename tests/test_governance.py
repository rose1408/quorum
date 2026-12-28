"""Shared research governance: enforcement (not recordkeeping) across engines, atomic claims and reservations, fail-closed behaviour, legacy protection."""
import os
import sqlite3
import tempfile
import threading
import unittest
from unittest import mock

from quorum import governance as gov
from quorum.evolution import register_strategy
from quorum.research_ledger import ResearchError, ResearchLedger
from tests.test_pine_lab import SRC, walk

H = "a" * 64


def ledger():
    return ResearchLedger(sqlite3.connect(":memory:"))


def data(L, n=900, seed=3, provider="P", sym="XAUUSD"):
    cs = walk(seed, n)
    tr = L.register_dataset(symbol=sym, provider=provider, timeframe=300, candles=cs[:600], source="t", now=1)
    ho = L.register_dataset(symbol=sym, provider=provider, timeframe=300, candles=cs[600:], source="t", now=1)
    return tr, ho


def tracked(L, aid, engine, fp=None, now=1):
    rec = L.register_identity(aid, source_sha256="s" + aid[:4], semantic_fp=fp, now=now, engine=engine)
    L.open(aid, root_id=rec["lineage_root"], now=now)
    return rec


class CrossEngine(unittest.TestCase):
    def test_a_hypothesis_relocated_between_engines_shares_lineage_and_cannot_get_a_second_look(self):
        L = ledger()
        spec = {"family": "breakout", "n": 20}
        a = gov.register_spec(L, "a" * 64, spec, symbol="XAUUSD", provider="P", timeframe=300, engine="rule_runner", now=1)
        b = gov.register_spec(L, "b" * 64, spec, symbol="XAUUSD", provider="P", timeframe=300, engine="discovery", now=2)
        self.assertEqual((a["relation"], b["relation"]), ("NEW", "SEMANTIC_MATCH"))
        self.assertEqual(b["lineage_root"], a["lineage_root"])
        self.assertEqual(b["engine"], "discovery")
        L.open("a" * 64, root_id=a["lineage_root"], now=1)
        L.open("b" * 64, root_id=b["lineage_root"], now=2)
        tr, ho = data(L)
        L.consume_holdout("a" * 64, training_dataset=tr, holdout_dataset=ho, now=3, engine="rule_runner")
        with self.assertRaises(ResearchError):
            L.consume_holdout("b" * 64, training_dataset=tr, holdout_dataset=ho, now=4, engine="discovery")

    def test_different_spec_provider_or_timeframe_is_an_independent_lineage_with_its_own_look(self):
        L = ledger()
        base = gov.register_spec(L, "a" * 64, {"f": 1}, symbol="XAUUSD", provider="P", timeframe=300, engine="lab", now=1)
        for i, (spec, prov, tf) in enumerate(((  {"f": 2}, "P", 300), ({"f": 1}, "Q", 300), ({"f": 1}, "P", 900))):
            r = gov.register_spec(L, chr(98 + i) * 64, spec, symbol="XAUUSD", provider=prov, timeframe=tf, engine="lab", now=2)
            self.assertEqual(r["relation"], "NEW")
            self.assertNotEqual(r["lineage_root"], base["lineage_root"])

    def test_execution_assumptions_and_parameters_are_identity(self):
        L = ledger()
        a = gov.register_spec(L, "a" * 64, {"f": 1}, symbol="X", provider="P", timeframe=300, settings={"cost": 1}, engine="lab", now=1)
        b = gov.register_spec(L, "b" * 64, {"f": 1}, symbol="X", provider="P", timeframe=300, settings={"cost": 2}, engine="lab", now=1)
        self.assertEqual(b["relation"], "NEW")
        self.assertNotEqual(a["lineage_root"], b["lineage_root"])

    def test_fingerprint_collision_is_flagged_never_trusted_as_equivalence(self):
        L = ledger()
        with mock.patch.object(gov, "spec_fingerprint", return_value="c" * 64):
            a = gov.register_spec(L, "a" * 64, {"f": 1}, symbol="X", provider="P", timeframe=300, engine="v8", now=1)
            b = gov.register_spec(L, "b" * 64, {"f": 999}, symbol="X", provider="P", timeframe=300, engine="v12", now=2)
        self.assertEqual(b["relation"], "SEMANTIC_MATCH")
        self.assertFalse(b["same_source_sha"], "different source: surfaced for evaluation, not asserted equal")
        self.assertEqual(L.db.execute("SELECT COUNT(*) FROM rl_rejections").fetchone()[0], 0)


class AtomicClaims(unittest.TestCase):
    def test_duplicate_experiment_requests_one_winner_then_completed(self):
        L = ledger()
        kw = dict(lineage_root="r" * 64, kind="train", dataset_id="d", params={"s": 1}, now=1000)
        c1 = gov.claim_experiment(L.db, engine="lab", artifact_id="x", **kw)
        c2 = gov.claim_experiment(L.db, engine="discovery", artifact_id="y", **kw)
        self.assertTrue(c1["granted"])
        self.assertEqual((c2["granted"], c2["reason"]), (False, "IN_PROGRESS"))
        gov.finish_experiment(L.db, c1, engine="lab", artifact_id="x", now=1001)
        c3 = gov.claim_experiment(L.db, engine="v12", artifact_id="z", **kw)
        self.assertEqual((c3["granted"], c3["reason"]), (False, "ALREADY_COMPLETED"))
        other = gov.claim_experiment(L.db, engine="lab", artifact_id="x", **{**kw, "params": {"s": 2}})
        self.assertTrue(other["granted"], "different parameters are a different experiment")

    def test_interrupted_claims_expire_or_are_aborted_so_research_can_recover(self):
        L = ledger()
        kw = dict(lineage_root="r" * 64, kind="train", dataset_id="d", now=1000)
        c1 = gov.claim_experiment(L.db, engine="lab", artifact_id="x", **kw)
        self.assertFalse(gov.claim_experiment(L.db, engine="lab", artifact_id="x", **kw)["granted"])
        gov.finish_experiment(L.db, c1, engine="lab", artifact_id="x", now=1001, aborted=True)
        self.assertTrue(gov.claim_experiment(L.db, engine="lab", artifact_id="x", **kw)["granted"])
        crashed = gov.claim_experiment(L.db, engine="lab", artifact_id="x", **{**kw, "dataset_id": "e"})
        self.assertTrue(gov.claim_experiment(L.db, engine="lab", artifact_id="x", **{**kw, "dataset_id": "e", "now": 1000 + gov.CLAIM_LEASE_SECONDS + 5})["granted"])

    def test_concurrent_claims_from_different_engines_elect_exactly_one(self):
        path = os.path.join(tempfile.mkdtemp(), "g.db")
        ResearchLedger(sqlite3.connect(path))
        out, errs = [], []

        def w(i):
            try:
                c = sqlite3.connect(path, timeout=30, isolation_level=None)
                c.execute("BEGIN IMMEDIATE")
                r = gov.claim_experiment(c, engine=f"e{i}", artifact_id=f"a{i}", lineage_root="r" * 64, kind="k", dataset_id="d", now=5000)
                c.execute("COMMIT")
                out.append(r["granted"])
            except Exception as e:
                errs.append(repr(e))
        ts = [threading.Thread(target=w, args=(i,)) for i in range(8)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(errs, [])
        self.assertEqual(sum(out), 1)

    def test_concurrent_holdout_requests_from_one_lineage_only_one_proceeds(self):
        path = os.path.join(tempfile.mkdtemp(), "h.db")
        db0 = sqlite3.connect(path)
        L0 = ResearchLedger(db0)
        tr, ho = data(L0)
        for i in range(4):
            rec = L0.register_identity(f"{i}" * 64, source_sha256=f"s{i}", semantic_fp="f" * 64, now=1, engine=f"e{i}")
            L0.open(f"{i}" * 64, root_id=rec["lineage_root"], now=1)
        db0.commit()
        db0.close()
        res = []

        def w(i):
            c = sqlite3.connect(path, timeout=30, isolation_level=None)
            L = ResearchLedger(c)
            try:
                c.execute("BEGIN IMMEDIATE")
                L.consume_holdout(f"{i}" * 64, training_dataset=tr, holdout_dataset=ho, now=10 + i, engine=f"e{i}")
                c.execute("COMMIT")
                res.append("ok")
            except ResearchError:
                c.execute("COMMIT")
                res.append("refused")
        ts = [threading.Thread(target=w, args=(i,)) for i in range(4)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(sorted(res), ["ok", "refused", "refused", "refused"])
        self.assertEqual(sqlite3.connect(path).execute("SELECT COUNT(*) FROM rl_holdouts").fetchone()[0], 1)


class FailClosed(unittest.TestCase):
    def _setup(self):
        L = ledger()
        tracked(L, "a" * 64, "lab", fp="f" * 64)
        tr, ho = data(L)
        return L, tr, ho

    def test_registry_unavailable_refuses_holdout_and_leaves_no_trace_of_a_look(self):
        L, tr, ho = self._setup()
        with mock.patch.object(gov, "holdout_permission", side_effect=sqlite3.OperationalError("boom")):
            with self.assertRaises(ResearchError) as cm:
                L.consume_holdout("a" * 64, training_dataset=tr, holdout_dataset=ho, now=3)
        self.assertIn("GOVERNANCE_UNAVAILABLE", str(cm.exception))
        self.assertEqual(L.db.execute("SELECT COUNT(*) FROM rl_holdouts").fetchone()[0], 0)

    def test_registry_unavailable_refuses_promotion(self):
        L = ledger()
        tracked(L, "a" * 64, "lab", fp="f" * 64)
        L.advance("a" * 64, "VALIDATED", {"parser_ok": True, "parity_ok": True}, now=2)
        tr, ho = data(L)
        L.advance("a" * 64, "BACKTESTED", {"training_dataset": tr, "net_r": 1.0, "trades": 5}, now=3)
        L.consume_holdout("a" * 64, training_dataset=tr, holdout_dataset=ho, now=4)
        with mock.patch.object(gov, "promotion_permission", side_effect=RuntimeError("down")):
            with self.assertRaises(ResearchError) as cm:
                L.advance("a" * 64, "STRESS_TESTED", {"stress_net_r": 0.5}, now=5)
        self.assertIn("GOVERNANCE_UNAVAILABLE", str(cm.exception))
        self.assertEqual(L.state("a" * 64), "BACKTESTED")
        L.advance("a" * 64, "STRESS_TESTED", {"stress_net_r": 0.5}, now=6)       # registry back: normal operation resumes

    def test_a_corrupted_identity_row_closes_protected_data_and_promotion(self):
        L = ledger()
        rec = tracked(L, "a" * 64, "lab", fp="f" * 64)
        L.db.execute("DROP TRIGGER rl_identity_no_update")
        L.db.execute("UPDATE rl_identity SET relation='???'")
        tr, ho = data(L)
        with self.assertRaises(ResearchError) as cm:
            L.consume_holdout("a" * 64, training_dataset=tr, holdout_dataset=ho, now=3)
        self.assertIn("REGISTRY_CORRUPT", str(cm.exception))
        self.assertFalse(gov.promotion_permission(L.db, "a" * 64)["allowed"])

    def test_registry_failure_does_not_touch_unrelated_data_collection(self):
        # governance lives only in the research ledger; the candle store and collectors never import it
        import pathlib
        for f in ("data.py", "providers.py", "native_feeds.py", "crypto_candles.py"):
            self.assertNotIn("governance", (pathlib.Path(gov.__file__).parent / f).read_text(encoding="utf-8"))


class Historical(unittest.TestCase):
    def test_legacy_spent_holdout_blocks_an_overlapping_fresh_look_by_an_unrelated_record(self):
        L = ledger()
        L.open("old" + "0" * 61, now=1)                                    # pre-registry record, no identity row
        tr, ho = data(L)
        L.consume_holdout("old" + "0" * 61, training_dataset=tr, holdout_dataset=ho, now=2)
        tracked(L, "b" * 64, "discovery", fp="e" * 64)
        with self.assertRaises(ResearchError) as cm:
            L.consume_holdout("b" * 64, training_dataset=tr, holdout_dataset=ho, now=3)
        self.assertIn("HISTORICAL_LINEAGE_UNCERTAIN", str(cm.exception))

    def test_reconcile_report_is_read_only_and_states_uncertainty(self):
        L = ledger()
        L.open("old" + "0" * 61, now=1)
        tracked(L, "b" * 64, "lab", fp="e" * 64)
        before = [L.db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("rl_states", "rl_identity", "rl_holdouts", "rl_reservations")]
        r = gov.reconcile_report(L.db)
        self.assertEqual((r["tracked"], r["registered"], r["legacy_unregistered"], r["writes"]), (2, 1, 1, 0))
        self.assertEqual(before, [L.db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("rl_states", "rl_identity", "rl_holdouts", "rl_reservations")])

    def test_existing_records_are_never_rewritten_by_registration(self):
        L = ledger()
        L.open("old" + "0" * 61, now=1)
        L.reject("old" + "0" * 61, "R", {"x": 1}, now=2)
        n = L.db.execute("SELECT COUNT(*) FROM rl_rejections").fetchone()[0]
        tracked(L, "b" * 64, "lab", fp="e" * 64)
        self.assertEqual(L.db.execute("SELECT COUNT(*) FROM rl_rejections").fetchone()[0], n)
        self.assertEqual(L.state("old" + "0" * 61), "REJECTED")


class MultipleTesting(unittest.TestCase):
    def test_look_count_pools_engines_on_one_instrument_and_provider_only(self):
        L = ledger()
        for i, (eng, sym, prov) in enumerate((("lab", "XAUUSD", "P"), ("discovery", "XAUUSD", "P"), ("rule_runner", "XAUUSD", "Q"), ("lab", "US30", "P"))):
            aid = chr(97 + i) * 64
            tracked(L, aid, eng, fp=format(i + 1, 'x') * 64)
            tr, ho = data(L, seed=10 + i, provider=prov, sym=sym)
            L.consume_holdout(aid, training_dataset=tr, holdout_dataset=ho, now=5 + i, engine=eng)
        self.assertEqual(gov.look_count(L.db, "XAUUSD", "P"), 2)           # lab + discovery pooled
        self.assertEqual(gov.look_count(L.db, "XAUUSD", "Q"), 1)           # a different provider is another family
        self.assertEqual(gov.look_count(L.db, "US30", "P"), 1)

    def test_discovery_penalty_can_only_grow_with_lab_looks(self):
        from quorum import step_discovery as sd
        L = ledger()
        self.assertEqual(sd._holdout_looks(L, "XAUUSD", "P"), 0)
        tracked(L, "a" * 64, "lab", fp="f" * 64)
        tr, ho = data(L)
        L.consume_holdout("a" * 64, training_dataset=tr, holdout_dataset=ho, now=3)
        self.assertEqual(sd._holdout_looks(L, "XAUUSD", "P"), 0, "this look is the one being taken; the caller adds 1")
        L.record_experiment("a" * 64, "discovery_holdout", "RECORDED", {}, now=4)
        L.record_experiment("a" * 64, "discovery_holdout", "RECORDED", {}, now=4)
        self.assertEqual(sd._holdout_looks(L, "XAUUSD", "P"), 2, "the older discovery-wide counter stays as a floor")

    def test_discovery_stops_when_looks_cannot_be_counted(self):
        from quorum import step_discovery as sd

        class Bad:
            class db:
                @staticmethod
                def execute(*a, **k):
                    raise sqlite3.OperationalError("down")
        with self.assertRaises(ValueError):
            sd._holdout_looks(Bad, "X", "P")
        with self.assertRaises(ValueError):
            sd._burned_end(Bad, "X", "P", 300)


if __name__ == "__main__":
    unittest.main()
