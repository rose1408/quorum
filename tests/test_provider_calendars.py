import unittest
from quorum import market_calendar as cal
from quorum.data_qualification import assess


class C:
    def __init__(self, ts, p=100.0):
        self.ts, self.open, self.high, self.low, self.close = ts, p, p + 1, p - 1, p


class ProviderCalendars(unittest.TestCase):
    def test_only_the_evidenced_provider_gets_a_calendar(self):
        self.assertEqual(cal.calendar_for("XAUUSD", "BIQUOTE_AGGREGATE"), "NY17-v1")
        for provider in ("EXNESS_BID", "EXNESS_TICKS_BID", "COINBASE", "BINANCE", "OWNER_MT5_BID", "MT5_EXPORT_BID", "biquote_aggregate", ""):
            for sym in ("XAUUSD", "US30", "BTCUSD"):
                self.assertIsNone(cal.calendar_for(sym, provider), (provider, sym))
        self.assertIsNone(cal.calendar_for("BTCUSD", "BIQUOTE_AGGREGATE"))

    def test_assignment_requires_graded_evidence(self):
        with self.assertRaises(ValueError):
            cal._check_assignment({"provider": "X", "symbols": ("A",), "calendar": "NY17-v1", "valid_from": "2026-01-01", "grade": "GUESS", "evidence": "x"})
        with self.assertRaises(ValueError):
            cal._check_assignment({"provider": "X", "symbols": ("A",), "calendar": "NY17-v1", "valid_from": "2026-01-01", "grade": "PRIMARY", "evidence": " "})
        with self.assertRaises(ValueError):
            cal._check_assignment({"provider": "X", "symbols": ("A",), "calendar": "NY9-v9", "valid_from": "2026-01-01", "grade": "PRIMARY", "evidence": "e"})

    def test_weekend_gap_is_a_closure_only_where_a_calendar_is_assigned(self):
        tf = 900
        fri = 1767380700 - (1767380700 % tf)        # a Friday before the NY close; derived, not typed
        # find a Friday 16:45 New York bar and the Sunday 18:00 reopen bar
        t = fri
        while cal._parts(t)[0] != 5 or cal._parts(t)[1] != 16 * 3600 + 45 * 60:
            t += tf
        reopen = cal.open_at_or_after(t + tf)
        series = [C(t - i * tf) for i in range(1200, 0, -1)] + [C(t)] + [C(reopen + i * tf) for i in range(1200)]
        series = sorted(series, key=lambda c: c.ts)
        evidenced = assess(series, "XAUUSD", "BIQUOTE_AGGREGATE", tf, reopen + 10 ** 6)
        self.assertIn("WEEKEND", evidenced["classes"])
        self.assertIsNotNone(evidenced["calendar_evidence"])
        for provider in ("EXNESS_BID", "COINBASE", "OWNER_FEED_BID"):
            r = assess(series, "XAUUSD", provider, tf, reopen + 10 ** 6)
            self.assertNotIn("WEEKEND", r["classes"])
            self.assertIn("UNEXPLAINED_MISSING", r["classes"])
            self.assertIsNone(r["calendar_evidence"])
            self.assertNotEqual(r["verdict"], "QUALIFIED")


if __name__ == "__main__":
    unittest.main()
