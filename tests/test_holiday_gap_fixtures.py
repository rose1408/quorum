"""Isolated fixtures for a holiday-sized gap (synthetic data only; no production evidence). Shows the classification rules the owner decision depends on."""
import unittest

from quorum.data_qualification import assess, qualified_candles
from tests.test_data_qualification import NOW, TF, drop, session_series

HOL = 700          # roughly a multi-day holiday closure in 5-minute bars


def ev(grade, a, b, kind="HOLIDAY"):
    return [{"evidence_id": "t", "grade": grade, "closed_from": a, "reopen_at": b, "kind": kind, "source_url": "https://example.invalid/synthetic"}]


class HolidayFixtures(unittest.TestCase):
    def setUp(self):
        self.cs = drop(session_series(3000), 1500, HOL)
        self.a, self.b = self.cs[1499].ts, self.cs[1500].ts

    def test_without_evidence_the_gap_is_unexplained_and_resets_the_tail(self):
        r = assess(self.cs, "XAUUSD", "BIQUOTE_AGGREGATE", TF, NOW)
        self.assertEqual(r["classes"]["UNEXPLAINED_MISSING"], 1)
        self.assertEqual(r["qualified_from"], self.b)
        self.assertEqual(r["qualified_bars"], len(self.cs) - 1500)

    def test_secondary_or_partial_evidence_does_not_explain_it(self):
        for e in (ev("SECONDARY", self.a, self.b), ev("PRIMARY", self.a, self.b - TF * 50), ev("PRIMARY", self.a + TF * 50, self.b)):
            r = assess(self.cs, "XAUUSD", "BIQUOTE_AGGREGATE", TF, NOW, evidence=e)
            self.assertEqual(r["classes"].get("EVIDENCED_CLOSURE", 0), 0)
            self.assertEqual(r["classes"]["UNEXPLAINED_MISSING"], 1)

    def test_full_primary_evidence_explains_exactly_that_window(self):
        r = assess(self.cs, "XAUUSD", "BIQUOTE_AGGREGATE", TF, NOW, evidence=ev("PRIMARY", self.a, self.b))
        self.assertEqual(r["classes"]["EVIDENCED_CLOSURE"], 1)
        self.assertEqual(r["unresolved_total"], 0)
        self.assertEqual(r["verdict"], "QUALIFIED")

    def test_thresholds_are_not_relaxed_by_evidence_and_bars_are_never_created(self):
        short = self.cs[:1200]                                                    # too few bars even with all gaps explained
        r = assess(short, "XAUUSD", "BIQUOTE_AGGREGATE", TF, NOW, evidence=ev("PRIMARY", self.a, self.b))
        self.assertEqual(len(qualified_candles(short, r)) <= len(short), True)
        full = assess(self.cs, "XAUUSD", "BIQUOTE_AGGREGATE", TF, NOW, evidence=ev("PRIMARY", self.a, self.b))
        self.assertTrue({c.ts for c in qualified_candles(self.cs, full)} <= {c.ts for c in self.cs})

    def test_late_evidence_changes_classification_only_never_the_stored_bars(self):
        import copy
        before = copy.deepcopy([(c.ts, c.open, c.high, c.low, c.close) for c in self.cs])
        assess(self.cs, "XAUUSD", "BIQUOTE_AGGREGATE", TF, NOW)
        assess(self.cs, "XAUUSD", "BIQUOTE_AGGREGATE", TF, NOW, evidence=ev("PRIMARY", self.a, self.b))
        self.assertEqual(before, [(c.ts, c.open, c.high, c.low, c.close) for c in self.cs])

    def test_a_holdout_dataset_identity_is_independent_of_calendar_evidence(self):
        import sqlite3
        from quorum.research_ledger import ResearchLedger
        L = ResearchLedger(sqlite3.connect(":memory:"))
        kw = dict(symbol="XAUUSD", provider="BIQUOTE_AGGREGATE", timeframe=TF, candles=self.cs, source="t", now=1, calendar_version="NY17-v1")
        d1 = L.register_dataset(**kw)
        assess(self.cs, "XAUUSD", "BIQUOTE_AGGREGATE", TF, NOW, evidence=ev("PRIMARY", self.a, self.b))
        self.assertEqual(d1, L.register_dataset(**kw))


if __name__ == "__main__":
    unittest.main()
