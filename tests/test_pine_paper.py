import sqlite3
import tempfile
import unittest
from types import SimpleNamespace as C
from unittest import mock

from quorum import pine_lab
from quorum.evolution_store import EvolutionStore
from quorum.pine_paper import PaperWatch
from quorum.research_ledger import ResearchLedger
from tests.test_pine_lab import SRC, planted, run


def passed_candidate(case, data, db=None):
    db = db or sqlite3.connect(":memory:")
    case.addCleanup(db.close)
    L, S = ResearchLedger(db), EvolutionStore(db)
    with mock.patch.object(pine_lab, "HOLDOUT_REL_MARGIN", 0.0):
        rep = run(L, S, data)
    case.assertEqual(rep["status"], "PASSED_RESEARCH_GATES", rep)
    return db, L, S, rep["candidate"]


class PaperTests(unittest.TestCase):
    def setUp(self):
        self.data = planted(3, 9000)
        self.cut = 6000                               # freeze here; the rest arrives later
        self.freeze = self.data[self.cut].ts

    def test_cannot_start_unless_research_gates_passed(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        L, S = ResearchLedger(db), EvolutionStore(db)
        _, _, _, cid = passed_candidate(self, self.data[:6000])
        w = PaperWatch(db, L, S)
        with self.assertRaises(ValueError):
            w.start("0" * 64, self.data, now=self.freeze, spread=0.5)

    def test_only_trades_entering_after_freeze_count_and_reruns_are_idempotent(self):
        db, L, S, cid = passed_candidate(self, self.data[:self.cut])
        w = PaperWatch(db, L, S)
        w.start(cid, self.data[:self.cut + 1], now=self.freeze, spread=0.5)
        self.assertEqual(L.state(cid), "PROSPECTIVE_TESTING")
        now = self.data[6999].ts + 300
        self.assertEqual(w.step(cid, self.data[:7000], now=now), "ACTIVE")
        n1 = w.status(cid)["trades"]
        self.assertGreater(n1, 0)
        self.assertEqual(w.step(cid, self.data[:7000], now=now), "ACTIVE")
        self.assertEqual(w.status(cid)["trades"], n1)
        self.assertGreater(db.execute("SELECT MIN(entry_ts) FROM pp_trades").fetchone()[0], self.freeze)

    def test_enough_positive_prospective_trades_make_it_review_eligible_only(self):
        db, L, S, cid = passed_candidate(self, self.data[:self.cut])
        w = PaperWatch(db, L, S)
        w.start(cid, self.data[:self.cut + 1], now=self.freeze, spread=0.5)
        self.assertEqual(w.step(cid, self.data, now=self.data[-1].ts + 300), "REVIEW_ELIGIBLE")
        self.assertEqual(L.state(cid), "REVIEW_ELIGIBLE")
        self.assertGreaterEqual(w.status(cid)["trades"], 20)
        evidence = db.execute("SELECT evidence FROM rl_states WHERE state='REVIEW_ELIGIBLE'").fetchone()[0]
        self.assertIn('"human_review_required":true', evidence)
        self.assertEqual(w.step(cid, self.data, now=self.data[-1].ts + 600), "REVIEW_ELIGIBLE")   # still observed and still eligible while the evidence holds

    def test_eligibility_is_withdrawn_when_the_evidence_deteriorates(self):
        from unittest import mock
        from quorum import pine_paper
        db, L, S, cid = passed_candidate(self, self.data[:self.cut])
        w = PaperWatch(db, L, S)
        w.start(cid, self.data[:self.cut + 1], now=self.freeze, spread=0.5)
        self.assertEqual(w.step(cid, self.data, now=self.data[-1].ts + 300), "REVIEW_ELIGIBLE")
        n_trades = w.status(cid)["trades"]
        with mock.patch.object(pine_paper, "MAX_LOSS_STREAK", 1), mock.patch.object(pine_paper, "MAX_DRAWDOWN", 0.0):
            self.assertEqual(w.step(cid, self.data, now=self.data[-1].ts + 900), "SUSPENDED")
        self.assertEqual(w.status(cid)["state"], "SUSPENDED")
        self.assertEqual(w.status(cid)["trades"], n_trades, "no trade is rewritten or removed")
        self.assertEqual(L.state(cid), "REVIEW_ELIGIBLE", "the append-only research ledger keeps its history")
        self.assertEqual(db.execute("SELECT COUNT(*) FROM rl_experiments WHERE kind='eligibility_withdrawn'").fetchone()[0], 1)
        self.assertEqual(w.step(cid, self.data, now=self.data[-1].ts + 1200), "SUSPENDED")     # terminal: a changed strategy is a new version
        from quorum.research_alerts import from_watch
        # never told the owner it was eligible -> recorded only; after a genuine eligibility notice -> a separate blocker
        self.assertTrue(from_watch(db, cid, "SUSPENDED", w.status(cid), now=self.data[-1].ts + 1300))
        self.assertEqual(db.execute("SELECT kind FROM rl_alerts").fetchone()[0], "ELIGIBILITY_WITHDRAWN_RECORDED")
        from quorum.research_alerts import emit
        emit(db, "DEMO_REVIEW_ELIGIBLE", cid, "eligible", now=self.data[-1].ts + 100)

    def test_edge_that_disappears_after_freeze_is_not_eligible(self):
        db, L, S, cid = passed_candidate(self, self.data[:self.cut])
        w = PaperWatch(db, L, S)
        w.start(cid, self.data[:self.cut + 1], now=self.freeze, spread=0.5)
        import random
        r, p, later = random.Random(99), self.data[self.cut].close, []
        for c in self.data[self.cut + 1:]:
            o, p = p, p * (1 + r.gauss(0, 0.0015))
            later.append(C(ts=c.ts, open=o, high=max(o, p) * 1.0002, low=min(o, p) * 0.9998, close=p))
        result = w.step(cid, self.data[:self.cut + 1] + later, now=self.data[-1].ts + 300)
        self.assertNotEqual(result, "REVIEW_ELIGIBLE")
        self.assertNotEqual(L.state(cid), "REVIEW_ELIGIBLE")

    def test_revised_history_halts_and_rejects(self):
        db, L, S, cid = passed_candidate(self, self.data[:self.cut])
        w = PaperWatch(db, L, S)
        w.start(cid, self.data[:self.cut + 1], now=self.freeze, spread=0.5)
        edited = list(self.data)
        edited[100] = C(ts=edited[100].ts, open=1, high=2, low=1, close=1.5)
        self.assertEqual(w.step(cid, edited, now=self.data[-1].ts + 300), "HALTED")
        self.assertEqual(L.state(cid), "REJECTED")
        self.assertEqual(db.execute("SELECT reason FROM pp_watch").fetchone()[0], "HISTORY_REVISED")

    def test_bad_data_pauses_without_creating_evidence(self):
        db, L, S, cid = passed_candidate(self, self.data[:self.cut])
        w = PaperWatch(db, L, S)
        w.start(cid, self.data[:self.cut + 1], now=self.freeze, spread=0.5)
        broken = list(self.data)
        b = broken[7000]
        broken[7000] = C(ts=b.ts, open=b.open, high=b.low - 5, low=b.high + 5, close=b.close)   # high below low
        self.assertEqual(w.step(cid, broken, now=self.data[-1].ts + 300), "PAUSED_DATA_QUALITY")
        self.assertEqual(w.status(cid)["trades"], 0)
        self.assertEqual(L.state(cid), "PROSPECTIVE_TESTING")

    def test_open_bar_is_never_used(self):
        db, L, S, cid = passed_candidate(self, self.data[:self.cut])
        w = PaperWatch(db, L, S)
        w.start(cid, self.data[:self.cut + 1], now=self.freeze, spread=0.5)
        w.step(cid, self.data[:6400], now=self.data[6399].ts + 10)       # last bar not closed yet
        self.assertLess(w.status(cid)["last_ts"], self.data[6399].ts)

    def test_state_survives_restart_on_disk(self):
        with tempfile.TemporaryDirectory() as d:
            path = d + "/q.sqlite3"
            db = sqlite3.connect(path)
            L, S = ResearchLedger(db), EvolutionStore(db)
            with mock.patch.object(pine_lab, "HOLDOUT_REL_MARGIN", 0.0):
                rep = run(L, S, self.data[:self.cut])
            cid = rep["candidate"]
            w = PaperWatch(db, L, S)
            w.start(cid, self.data[:self.cut + 1], now=self.freeze, spread=0.5)
            w.step(cid, self.data[:7500], now=self.data[7499].ts + 300)
            before = w.status(cid)
            db.commit()
            db.close()
            db2 = sqlite3.connect(path)
            try:
                w2 = PaperWatch(db2, ResearchLedger(db2), EvolutionStore(db2))
                self.assertEqual(w2.status(cid), before)
                w2.step(cid, self.data, now=self.data[-1].ts + 300)
                self.assertGreaterEqual(w2.status(cid)["trades"], before["trades"])
            finally:
                db2.close()

    def test_prospective_trades_are_append_only(self):
        db, L, S, cid = passed_candidate(self, self.data[:self.cut])
        w = PaperWatch(db, L, S)
        w.start(cid, self.data[:self.cut + 1], now=self.freeze, spread=0.5)
        w.step(cid, self.data, now=self.data[-1].ts + 300)
        if w.status(cid)["trades"]:
            with self.assertRaises(sqlite3.DatabaseError):
                db.execute("UPDATE pp_trades SET ret=1")
            with self.assertRaises(sqlite3.DatabaseError):
                db.execute("DELETE FROM pp_trades")


if __name__ == "__main__":
    unittest.main()
