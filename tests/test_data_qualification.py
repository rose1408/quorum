import datetime as dt
import unittest
from types import SimpleNamespace as C

from quorum import market_calendar as cal
from quorum.data_qualification import assess, qualified_candles, MIN_QUALIFIED_BARS

TF = 300
START = int(dt.datetime(2026, 12, 1, 6, 0, tzinfo=dt.timezone.utc).timestamp())      # Tuesday, inside open time
NOW = START + 10 * 86400


def session_series(n, start=START):
    """Bars exactly as the Biquote feed shapes them: every open 5-minute slot, daily break and weekend omitted."""
    out, t = [], start
    for _ in range(n):
        out.append(C(ts=t, open=100.0, high=101.0, low=99.0, close=100.5))
        t = cal.next_bar(t, TF)
    return out


def drop(cs, i, k):
    return cs[:i] + cs[i + k:]


class AssessTests(unittest.TestCase):
    def test_clean_session_data_is_qualified_and_closures_are_classified(self):
        r = assess(session_series(2000), "XAUUSD", "BIQUOTE_AGGREGATE", TF, NOW)
        self.assertEqual(r["verdict"], "QUALIFIED")
        self.assertEqual(r["unresolved_total"], 0)
        self.assertGreater(r["classes"]["DAILY_BREAK"], 3)
        self.assertGreaterEqual(r["classes"]["WEEKEND"], 1)

    def test_a_missing_run_is_unexplained_and_disqualifies_windows_spanning_it(self):
        cs = drop(session_series(2500), 300, 4)
        r = assess(cs, "XAUUSD", "BIQUOTE_AGGREGATE", TF, NOW)
        self.assertEqual(r["classes"]["UNEXPLAINED_MISSING"], 1)
        self.assertEqual(r["verdict"], "QUALIFIED_TAIL_ONLY")
        self.assertEqual(r["qualified_from"], cs[300].ts)
        tail = qualified_candles(cs, r)
        self.assertEqual(tail[0].ts, cs[300].ts)
        self.assertEqual(len(tail), len(cs) - 300)
        self.assertTrue({c.ts for c in tail} <= {c.ts for c in cs}, "no bar was created or interpolated")

    def test_a_hole_near_the_end_leaves_too_little_clean_data(self):
        cs = drop(session_series(1500), 1400, 4)
        r = assess(cs, "XAUUSD", "BIQUOTE_AGGREGATE", TF, NOW)
        self.assertEqual((r["verdict"], r["reason"]), ("NOT_QUALIFIED", "UNRESOLVED_DEFECTS_AND_TAIL_TOO_SHORT"))
        self.assertEqual(qualified_candles(cs, r), [])

    def test_only_primary_or_owner_evidence_explains_an_early_close(self):
        cs = drop(session_series(2500), 300, 40)
        a, b = cs[299].ts, cs[300].ts
        ev = lambda grade: [{"grade": grade, "closed_from": a, "reopen_at": b, "kind": "EARLY_CLOSE", "source_url": "https://example.test/schedule"}]
        self.assertEqual(assess(cs, "XAUUSD", "BIQUOTE_AGGREGATE", TF, NOW, evidence=ev("SECONDARY"))["classes"], {"DAILY_BREAK": mock_daily(cs), "WEEKEND": mock_weekend(cs), "UNEXPLAINED_MISSING": 1})
        ok = assess(cs, "XAUUSD", "BIQUOTE_AGGREGATE", TF, NOW, evidence=ev("PRIMARY"))
        self.assertEqual(ok["classes"]["EVIDENCED_CLOSURE"], 1)
        self.assertEqual(ok["verdict"], "QUALIFIED")
        self.assertEqual(ok["gaps"][0]["evidence"]["grade"], "PRIMARY") if ok["gaps"][0]["class"] == "EVIDENCED_CLOSURE" else None
        short = [{"grade": "OWNER_CONFIRMED", "closed_from": a, "reopen_at": b - TF, "kind": "HOLIDAY", "source_url": "x"}]
        self.assertEqual(assess(cs, "XAUUSD", "BIQUOTE_AGGREGATE", TF, NOW, evidence=short)["classes"].get("EVIDENCED_CLOSURE", 0), 0,
                         "evidence must cover the whole gap")

    def test_provider_that_has_no_data_after_a_repair_attempt_is_recorded_but_still_disqualifying(self):
        cs = drop(session_series(2500), 300, 4)
        gap_from = cs[299].ts + TF
        repairs = [{"from_epoch": gap_from, "end_epoch": cs[300].ts, "status": "GAP_REPAIR_EMPTY_UNVERIFIED"}]
        r = assess(cs, "XAUUSD", "BIQUOTE_AGGREGATE", TF, NOW, repairs=repairs)
        self.assertEqual(r["classes"]["PROVIDER_HAS_NO_DATA"], 1)
        self.assertEqual(r["verdict"], "QUALIFIED_TAIL_ONLY")
        for status in ("GAP_REPAIR_EMPTY_UNVERIFIED:2", "PROVIDER_HAS_NO_DATA"):      # the bounded-retry statuses are recorded the same way
            again = assess(cs, "XAUUSD", "BIQUOTE_AGGREGATE", TF, NOW, repairs=[dict(repairs[0], status=status)])
            self.assertEqual(again["classes"]["PROVIDER_HAS_NO_DATA"], 1)
            self.assertEqual(again["verdict"], "QUALIFIED_TAIL_ONLY")

    def test_nearby_collection_errors_are_context_never_an_explanation(self):
        cs = drop(session_series(2500), 300, 4)
        ev = [{"event_type": "COLLECTION_ERROR", "component": "XAUUSD:300", "created_at": cs[299].ts + 400}]
        r = assess(cs, "XAUUSD", "BIQUOTE_AGGREGATE", TF, NOW, events=ev)
        g = [g for g in r["gaps"] if g["class"] == "UNEXPLAINED_MISSING"][0]
        self.assertEqual(g["nearby_collection_errors"], 1)

    def test_wrong_timestamps_and_corrupt_bars_are_defects(self):
        cs = session_series(2500)
        cs[100] = C(ts=cs[100].ts + 7, open=100, high=101, low=99, close=100.5)                 # off the 5-minute grid
        cs[200] = C(ts=cs[200].ts, open=100, high=99, low=98, close=100.5)                     # high below open/close
        r = assess(cs, "XAUUSD", "BIQUOTE_AGGREGATE", TF, NOW)
        self.assertEqual(r["classes"]["OFF_GRID_TIMESTAMP"], 1)
        self.assertEqual(r["classes"]["INVALID_OHLC"], 1)
        self.assertNotEqual(r["verdict"], "QUALIFIED")
        inside = session_series(1500) + [C(ts=cal.next_bar(START, TF) , open=1, high=1, low=1, close=1)]
        inside = sorted(inside, key=lambda c: c.ts)
        closed = int(dt.datetime(2026, 12, 2, 22, 5, tzinfo=dt.timezone.utc).timestamp())      # inside the 17:00 ET break
        bar = C(ts=closed, open=100, high=101, low=99, close=100.5)
        r2 = assess(sorted(session_series(1500) + [bar], key=lambda c: c.ts), "XAUUSD", "BIQUOTE_AGGREGATE", TF, NOW)
        self.assertEqual(r2["classes"]["BAR_INSIDE_CLOSED_TIME"], 1)

    def test_a_24_7_feed_has_no_calendar_so_every_gap_needs_evidence(self):
        cs = [C(ts=START + i * TF, open=100.0, high=101.0, low=99.0, close=100.5) for i in range(2500)]
        r = assess(drop(cs, 300, 3), "BTCUSD", "BIQUOTE_AGGREGATE", TF, NOW)
        self.assertEqual(r["classes"], {"UNEXPLAINED_MISSING": 1})
        self.assertEqual(assess(cs, "BTCUSD", "BIQUOTE_AGGREGATE", TF, NOW)["verdict"], "QUALIFIED")

    def test_minimum_history_is_enforced(self):
        r = assess(session_series(MIN_QUALIFIED_BARS - 1), "XAUUSD", "BIQUOTE_AGGREGATE", TF, NOW)
        self.assertEqual((r["verdict"], r["reason"]), ("NOT_QUALIFIED", "TOO_FEW_BARS"))
        self.assertEqual(assess([], "XAUUSD", "BIQUOTE_AGGREGATE", TF, NOW)["reason"], "NO_DATA")


def mock_daily(cs):
    return sum(1 for a, b in zip(cs, cs[1:]) if b.ts - a.ts > TF and cal.classify_gap(a.ts, b.ts, TF) == "CLOSURE" and cal.closure_kind(a.ts, TF) == "DAILY_BREAK")


def mock_weekend(cs):
    return sum(1 for a, b in zip(cs, cs[1:]) if b.ts - a.ts > TF and cal.classify_gap(a.ts, b.ts, TF) == "CLOSURE" and cal.closure_kind(a.ts, TF) == "WEEKEND")


if __name__ == "__main__":
    unittest.main()
