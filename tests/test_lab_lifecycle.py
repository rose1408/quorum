"""Isolated synthetic acceptance of the whole Strategy Evolution Lab lifecycle (Batch 7). All data is synthetic; nothing here touches production evidence
and no genuine owner notification is produced."""
import sqlite3
import unittest
from unittest import mock

from quorum import pine_lab
from quorum.evolution import register_strategy
from quorum.evolution_store import EvolutionStore
from quorum.pine import parse
from quorum.pine_lab import generate_mutants, optimize_inputs, research_round
from quorum.pine_paper import PaperWatch
from quorum.research_alerts import emit, from_watch
from quorum.research_ledger import ResearchError, ResearchLedger
from tests.test_pine_lab import SRC, fresh, planted, run, walk
from tests.test_pine_paper import passed_candidate


def _alerts(db):
    return db.execute("SELECT COUNT(*) FROM rl_alerts").fetchone()[0] if db.execute("SELECT 1 FROM sqlite_master WHERE name='rl_alerts'").fetchone() else 0


class Immutability(unittest.TestCase):
    def test_original_and_challenger_artifacts_cannot_be_altered(self):
        db, L, S, cid = passed_candidate(self, planted(3))
        child = S.load(cid)
        parent_id = __import__("json").loads(child.manifest_json)["parent_id"]
        original = S.load(parent_id)
        self.assertIn("len = input.int(10", original.manifest_json)
        for art in (original, child):
            tampered = art.__class__(art.artifact_id, art.manifest_json.replace("pine", "pinX", 1))
            with self.assertRaises(ValueError):
                S.save(tampered)                                           # identity is the hash of the content
            db.execute("UPDATE evolution_artifacts SET manifest=? WHERE id=?", (art.manifest_json + " ", art.artifact_id))
            with self.assertRaises(ValueError):
                S.load(art.artifact_id)                                    # tampering in storage is detected on load
            db.execute("UPDATE evolution_artifacts SET manifest=? WHERE id=?", (art.manifest_json, art.artifact_id))
        self.assertEqual(S.load(parent_id), original)

    def test_an_improvement_is_a_new_artifact_with_lineage_never_an_overwrite(self):
        db, L, S, cid = passed_candidate(self, planted(3))
        child = S.load(cid)
        self.assertNotEqual(cid, __import__("json").loads(child.manifest_json)["parent_id"])
        self.assertEqual(L._root(cid), __import__("json").loads(child.manifest_json)["parent_id"])
        self.assertEqual(db.execute("SELECT COUNT(*) FROM evolution_artifacts").fetchone()[0], 2)


class Mutations(unittest.TestCase):
    def test_logic_mutations_change_the_program_and_parameter_search_changes_only_inputs(self):
        parsed = parse(SRC)
        logic = generate_mutants(parsed[0])
        self.assertTrue(logic)
        self.assertTrue(all(m.program != parsed[0] for m in logic))
        self.assertTrue(len({m.label() for m in logic}) == len(logic))
        self.assertTrue(any(m.label().startswith(("trend_filter", "session_filter", "time_stop")) for m in logic))
        self.assertEqual(parse(SRC)[0], parsed[0], "mutating never edits the original program")

    def test_a_logic_challenger_is_not_blocked_by_the_duplicate_check(self):
        db, L, S = fresh(self)
        with mock.patch.object(pine_lab, "HOLDOUT_REL_MARGIN", 0.0):
            rep = run(L, S, planted(3))
        self.assertEqual(rep["status"], "PASSED_RESEARCH_GATES")
        self.assertEqual(rep["lineage"]["relation"], "NEW")
        ident = L.identity(rep["candidate"])
        self.assertEqual(ident["relation"], "NEW")
        self.assertEqual(ident["lineage_root"], rep["lineage"]["lineage_root"])


class Comparison(unittest.TestCase):
    def test_original_versus_challenger_on_the_same_untouched_holdout(self):
        db, L, S = fresh(self)
        with mock.patch.object(pine_lab, "HOLDOUT_REL_MARGIN", 0.0):
            rep = run(L, S, planted(3))
        self.assertIn("holdout", rep)
        self.assertIn("baseline_holdout", rep)
        self.assertIn("stress", rep)
        rows = db.execute("SELECT kind,dataset_id FROM rl_experiments WHERE kind IN ('holdout','baseline_holdout')").fetchall()
        self.assertEqual(len({d for _, d in rows}), 1, "both were evaluated on the identical dataset")


class FullLifecycle(unittest.TestCase):
    def setUp(self):
        self.data = planted(3, 9000)
        self.cut = 6000
        self.freeze = self.data[self.cut].ts

    def test_qualify_observe_review_withdraw_without_any_genuine_notification(self):
        db, L, S, cid = passed_candidate(self, self.data[:self.cut])
        w = PaperWatch(db, L, S)
        w.start(cid, self.data[:self.cut + 1], now=self.freeze, spread=0.5)
        self.assertEqual(L.state(cid), "PROSPECTIVE_TESTING")
        self.assertEqual(w.step(cid, self.data, now=self.data[-1].ts + 300), "REVIEW_ELIGIBLE")
        self.assertEqual(L.state(cid), "REVIEW_ELIGIBLE")
        self.assertEqual(_alerts(db), 0, "nothing is emitted until an alert is explicitly raised")
        self.assertEqual(len(db.execute("SELECT 1 FROM rl_states WHERE artifact_id=? AND state='REVIEW_ELIGIBLE'", (cid,)).fetchall()), 1)

    def test_retired_candidates_cannot_be_revived(self):
        db, L, S, cid = passed_candidate(self, self.data[:self.cut])
        L.reject(cid, "RETIRED_BY_TEST", {"why": "synthetic"}, now=5)
        self.assertEqual(L.state(cid), "REJECTED")
        with self.assertRaises(ResearchError):
            L.advance(cid, "PROSPECTIVE_TESTING", {"frozen_at": 1, "data_end": 0, "always_open": True}, now=6)
        w = PaperWatch(db, L, S)
        with self.assertRaises(Exception):
            w.start(cid, self.data[:self.cut + 1], now=self.freeze, spread=0.5)

    def test_interrupted_research_recovers_without_a_second_holdout(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        L, S = ResearchLedger(db), EvolutionStore(db)

        class Boom(Exception):
            pass
        real = L.record_experiment

        def crash_after_the_holdout_look(artifact_id, kind, *a, **k):
            if kind == "stress":
                raise Boom()
            return real(artifact_id, kind, *a, **k)
        with mock.patch.object(L, "record_experiment", side_effect=crash_after_the_holdout_look), mock.patch.object(pine_lab, "HOLDOUT_REL_MARGIN", 0.0):
            with self.assertRaises(Boom):
                run(L, S, planted(3))
        spent = db.execute("SELECT COUNT(*) FROM rl_holdouts").fetchone()[0]
        self.assertEqual(spent, 1, "the look at the holdout was recorded before the crash")
        with mock.patch.object(pine_lab, "HOLDOUT_REL_MARGIN", 0.0):
            rep = run(L, S, planted(3))                                  # the restart
        self.assertEqual(db.execute("SELECT COUNT(*) FROM rl_holdouts").fetchone()[0], 1, "recovery never takes a second look")
        self.assertIn(rep["status"], ("ALREADY_RESEARCHED", "REFUSED"))

    def test_unsupported_constructs_are_reported_and_leave_no_candidate(self):
        db, L, S = fresh(self)
        rep = research_round(L, S, source='//@version=5\nstrategy("x")\nm = matrix.new<float>(2,2)\n', candles=walk(1), tf=300, symbol="XAUUSD",
                             provider="P", now=1, spread=0.5)
        self.assertEqual(rep["status"], "UNSUPPORTED")
        self.assertEqual(db.execute("SELECT COUNT(*) FROM rl_states").fetchone()[0], 0)

    def test_synthetic_work_is_isolated_from_owner_notifications(self):
        db, L, S, cid = passed_candidate(self, self.data[:self.cut])
        self.assertEqual(_alerts(db), 0)
        self.assertFalse(db.execute("SELECT 1 FROM sqlite_master WHERE name='lab_outbox'").fetchone())


class PredeclaredComparison(unittest.TestCase):
    def test_challenger_is_chosen_on_training_before_the_holdout_is_revealed_and_tuning_cannot_reuse_it(self):
        db, L, S = fresh(self)
        data = planted(3)
        with mock.patch.object(pine_lab, "HOLDOUT_REL_MARGIN", 0.0):
            rep = run(L, S, data)
        self.assertEqual(rep["status"], "PASSED_RESEARCH_GATES")
        order = [r[0] for r in db.execute("SELECT kind FROM rl_experiments ORDER BY seq")]
        first_holdout = min(order.index(k) for k in ("holdout", "baseline_holdout") if k in order)
        self.assertTrue(all(k in ("baseline_training", "mutation", "neighbour", "duplicate_hypothesis") for k in order[:first_holdout]),
                        "everything that selected the challenger happened on training data, before the holdout")
        self.assertEqual(db.execute("SELECT COUNT(*) FROM rl_holdouts").fetchone()[0], 1)
        # a tuning attempt after the reveal (different cost assumption, same hypothesis, same data) cannot obtain the revealed holdout again
        with mock.patch.object(pine_lab, "HOLDOUT_REL_MARGIN", 0.0):
            again = run(L, S, data, spread=0.7)
        self.assertNotEqual(again["status"], "PASSED_RESEARCH_GATES")
        self.assertEqual(db.execute("SELECT COUNT(*) FROM rl_holdouts").fetchone()[0], 1, "no second look at the revealed holdout")


if __name__ == "__main__":
    unittest.main()
