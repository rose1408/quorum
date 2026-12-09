import unittest
from quorum import ctrader_export as ex, step_discovery as sd


class Export(unittest.TestCase):
    def test_every_candidate_generates_lint_clean_code_with_orders_off_and_the_floor(self):
        for c in sd.pool():
            code = ex.cbot(c)
            self.assertEqual(ex.structural_check(code), [], c.label)
            self.assertIn("DefaultValue = false", code)
            self.assertIn("Account.IsLive", code)
            self.assertIn("UNCOMPILED_UNVERIFIED", code)
            self.assertEqual(ex.structural_check(ex.indicator(c)), [], c.label)

    def test_survivor_export_has_no_indicator_stub(self):
        out = ex.export_for_survivor(sd.pool()[0], {"status": "PASSED_RESEARCH_GATES"})
        self.assertNotIn("indicator_cs", out)

    def test_indicator_cannot_trade(self):
        self.assertNotIn("ExecuteMarketOrder", ex.indicator(sd.pool()[0]))

    def test_floor_is_eight_pips(self):
        self.assertIn("MinStopPips = 8", ex.cbot(sd.pool()[0]))

    def test_only_survivors_are_exported(self):
        c = sd.pool()[0]
        self.assertIsNone(ex.export_for_survivor(c, {"status": "REJECTED"}))
        self.assertEqual(ex.export_for_survivor(c, {"status": "PASSED_RESEARCH_GATES"})["status"], "UNCOMPILED_UNVERIFIED")

    def test_lint_catches_unsafe_generator_output(self):
        bad = "class A { ExecuteOrders ExecuteMarketOrder( "
        self.assertTrue(ex.structural_check(bad))


if __name__ == "__main__":
    unittest.main()
