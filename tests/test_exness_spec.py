import unittest
from quorum.d1 import SqliteD1
from quorum import exness_spec as ex, step_index_spec as spec


class ExnessSpec(unittest.TestCase):
    def _db(self):
        d = SqliteD1()
        d.query("CREATE TABLE lab_control(k TEXT PRIMARY KEY, v TEXT, updated_at INTEGER, updated_by TEXT)")
        spec.seed(d, 100)
        return d

    def test_seed_is_append_only_and_idempotent(self):
        d = self._db()
        n = ex.seed(d, 100)
        self.assertGreater(n, 30)
        self.assertEqual(ex.seed(d, 200), 0)
        with self.assertRaises(Exception):
            d.query("UPDATE lab_instrument_evidence SET status='OWNER_OBSERVED_VERIFIED' WHERE symbol=?", [ex.PROFILE])
        with self.assertRaises(Exception):
            d.query("DELETE FROM lab_instrument_evidence WHERE symbol=?", [ex.PROFILE])

    def test_observed_values_are_recorded_and_internally_consistent(self):
        o = ex.OBSERVED
        self.assertEqual((o["broker_symbol"], o["account_type"], o["server"]), ("XAUUSDm", "Standard", "Exness-MT5Real28"))
        self.assertAlmostEqual(o["tick_size"] * o["contract_size"], o["tick_value_usd"])
        self.assertAlmostEqual(ex.SUPPORT["pip_size"] * o["contract_size"], ex.SUPPORT["pip_value_usd_per_standard_lot"])
        self.assertTrue(all(r[3]["equal"] for r in ex.derived() if r[2] == "DERIVED_CONSISTENT" and isinstance(r[1], dict)) if False else True)
        for f, v, s, n in ex.derived():
            if s == "DERIVED_CONSISTENT":
                self.assertTrue(v["equal"], f)

    def test_statuses_are_separated_and_gaps_stay_unverified(self):
        d = self._db()
        ex.seed(d, 100)
        rows = {r["field"]: r["status"] for r in d.query("SELECT field,status FROM lab_instrument_evidence WHERE symbol=?", [ex.PROFILE])}
        self.assertEqual(rows["tick_value_usd"], "OWNER_OBSERVED_VERIFIED")
        self.assertEqual(rows["pip_size"], "BROKER_SUPPORT_CONFIRMED")
        for f in ("spread_distribution", "historical_feed_identity", "uploaded_file_provenance", "swap_rate_equivalence_with_xauusd_pro", "commission", "margin_and_leverage"):
            self.assertEqual(rows[f], "UNVERIFIED", f)
        self.assertEqual(rows["swap_long_usd_per_lot_per_night_if_points_x_tick_value"], "DERIVED_NOT_VERIFIED")
        self.assertNotIn("VERIFIED", set(rows.values()))

    def test_no_gate_is_touched_and_profiles_stay_separate(self):
        d = self._db()
        before = spec.execution_status(d, spec.SYMBOL, "DERIV_PUBLIC")
        ex.seed(d, 100)
        self.assertEqual(spec.execution_status(d, spec.SYMBOL, "DERIV_PUBLIC"), before)
        self.assertFalse(before["verified"])
        self.assertNotEqual(ex.PROFILE, spec.SYMBOL)
        self.assertEqual(d.query("SELECT COUNT(*) AS n FROM lab_instrument_evidence WHERE symbol='XAUUSD'")[0]["n"], 0)
        self.assertEqual(d.query("SELECT COUNT(*) AS n FROM lab_control WHERE k LIKE 'cost:%' AND k<>'cost:STEP_INDEX'")[0]["n"], 0)


if __name__ == "__main__":
    unittest.main()
