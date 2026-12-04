import sqlite3
import unittest
from types import SimpleNamespace as C

from quorum.research_ledger import ResearchLedger, ResearchError


def bars(start, n, step=300):
    return [C(ts=start + i * step, open=100 + i, high=101 + i, low=99 + i, close=100.5 + i) for i in range(n)]


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.L = ResearchLedger(self.db)
        self.train = self.L.register_dataset(symbol="XAUUSD", provider="P", timeframe=300, candles=bars(0, 100),
                                             source="test", now=1, calendar_version="NY17-v1")
        self.hold = self.L.register_dataset(symbol="XAUUSD", provider="P", timeframe=300, candles=bars(100 * 300, 50),
                                            source="test", now=1, calendar_version="NY17-v1")
        self.L.open("A", now=2)

    def to_backtested(self, a="A"):
        self.L.advance(a, "VALIDATED", {"parser_ok": True, "parity_ok": True}, now=3)
        self.L.advance(a, "BACKTESTED", {"training_dataset": self.train, "net_r": 4.0, "trades": 30}, now=4)

    def test_dataset_identity_is_content_hash(self):
        again = self.L.register_dataset(symbol="XAUUSD", provider="P", timeframe=300, candles=bars(0, 100), source="x", now=9,
                                        calendar_version="NY17-v1")
        other_calendar = self.L.register_dataset(symbol="XAUUSD", provider="P", timeframe=300, candles=bars(0, 100),
                                                 source="x", now=9, calendar_version=None)
        self.assertEqual(again, self.train)
        self.assertNotEqual(other_calendar, self.train)
        with self.assertRaises(ResearchError):
            self.L.register_dataset(symbol="X", provider="P", timeframe=300, candles=bars(0, 3)[::-1], source="x", now=1)

    def test_states_cannot_be_skipped_or_revived(self):
        with self.assertRaises(ResearchError):
            self.L.advance("A", "BACKTESTED", {}, now=3)
        with self.assertRaises(ResearchError):
            self.L.advance("A", "VALIDATED", {"parser_ok": True}, now=3)  # parity not verified
        self.to_backtested()
        self.L.reject("A", "OVERFIT", {"why": "neighbors negative"}, now=5)
        self.assertEqual(self.L.state("A"), "REJECTED")
        with self.assertRaises(ResearchError):
            self.L.advance("A", "STRESS_TESTED", {"stress_net_r": 1}, now=6)

    def test_holdout_used_once_per_lineage_even_by_a_child(self):
        self.to_backtested()
        self.L.consume_holdout("A", training_dataset=self.train, holdout_dataset=self.hold, now=5)
        self.L.open("B", root_id="A", now=6)
        with self.assertRaises(ResearchError):
            self.L.consume_holdout("B", training_dataset=self.train, holdout_dataset=self.hold, now=7)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM rl_holdouts").fetchone()[0], 1)
        refused = self.db.execute("SELECT outcome FROM rl_experiments").fetchall()
        self.assertEqual(refused, [("REFUSED_REUSE",)])

    def test_overlapping_holdout_is_leakage_and_rejects(self):
        overlap = self.L.register_dataset(symbol="XAUUSD", provider="P", timeframe=300, candles=bars(50 * 300, 60),
                                          source="t", now=1, calendar_version="NY17-v1")
        with self.assertRaises(ResearchError):
            self.L.consume_holdout("A", training_dataset=self.train, holdout_dataset=overlap, now=3)
        self.assertEqual(self.L.state("A"), "REJECTED")
        self.assertEqual(self.db.execute("SELECT reason FROM rl_rejections").fetchone()[0], "LEAKAGE")

    def test_stress_requires_consumed_holdout(self):
        self.to_backtested()
        with self.assertRaises(ResearchError):
            self.L.advance("A", "STRESS_TESTED", {"stress_net_r": 2}, now=6)
        self.L.consume_holdout("A", training_dataset=self.train, holdout_dataset=self.hold, now=5)
        self.L.advance("A", "STRESS_TESTED", {"stress_net_r": 2}, now=6)

    def full_path(self):
        self.to_backtested()
        self.L.consume_holdout("A", training_dataset=self.train, holdout_dataset=self.hold, now=5)
        self.L.advance("A", "STRESS_TESTED", {"stress_net_r": 2}, now=6)
        self.L.advance("A", "PROSPECTIVE_TESTING",
                       {"frozen_at": 10, "data_end": 9, "session_calendar_version": "NY17-v1"}, now=10)

    def test_prospective_cannot_precede_freeze_or_have_few_trades(self):
        self.full_path()
        base = {"first_observation_ts": 11, "trades": 25, "net_r": 3.0, "stress_net_r": 1.0, "human_review_required": True}
        for bad in ({"first_observation_ts": 10}, {"trades": 5}, {"net_r": -1}, {"stress_net_r": 0}, {"halt": True},
                    {"human_review_required": False}):
            with self.assertRaises(ResearchError, msg=str(bad)):
                self.L.advance("A", "REVIEW_ELIGIBLE", {**base, **bad}, now=20)
        self.L.advance("A", "REVIEW_ELIGIBLE", base, now=20)
        self.assertEqual(self.L.state("A"), "REVIEW_ELIGIBLE")
        self.assertFalse(self.L.summary()["orders_enabled"])

    def test_freeze_must_not_include_future_data_or_miss_calendar(self):
        self.to_backtested()
        self.L.consume_holdout("A", training_dataset=self.train, holdout_dataset=self.hold, now=5)
        self.L.advance("A", "STRESS_TESTED", {"stress_net_r": 2}, now=6)
        with self.assertRaises(ResearchError):
            self.L.advance("A", "PROSPECTIVE_TESTING", {"frozen_at": 10, "data_end": 11, "always_open": True}, now=10)
        with self.assertRaises(ResearchError):
            self.L.advance("A", "PROSPECTIVE_TESTING", {"frozen_at": 10, "data_end": 9}, now=10)

    def test_evidence_is_append_only(self):
        self.to_backtested()
        self.L.record_experiment("A", "mutation", "NEGATIVE", {"net_r": -2}, now=7)
        self.L.reject("A", "OVERFIT", {}, now=8)
        for sql in ("UPDATE rl_experiments SET outcome='POSITIVE'", "DELETE FROM rl_experiments",
                    "DELETE FROM rl_states", "UPDATE rl_datasets SET bars=1", "DELETE FROM rl_rejections"):
            with self.assertRaises(sqlite3.DatabaseError, msg=sql):
                self.db.execute(sql)


if __name__ == "__main__":
    unittest.main()
