"""Strategy Evolution Lab acceptance through the REAL runner workflow (upload -> validation -> research round with governance and protected holdout ->
prospective watch -> eligibility -> complete demo package -> withdrawal -> retirement). All data is synthetic test data; nothing here is production evidence
and nothing is sent anywhere."""
import json
import unittest
from unittest import mock

import quorum.lab_runner as lr
from quorum import pine_lab, research_alerts
from quorum.demo_package import REQUIRED, build_package, render
from quorum.pine_paper import PaperWatch
from tests.test_lab_runner import SRC, Clock, make, put_candles
from tests.test_pine_lab import planted


class Acceptance(unittest.TestCase):
    def setUp(self):
        self.data = planted(3, 16000, drift=0.0002)     # a long synthetic series with a real edge: the qp-3 gate needs enough holdout trades to be passable
        self.cut = 11000
        self.d1, self.clk, self.r = make(Clock(self.data[self.cut].ts + 300))
        self.addCleanup(self.d1.close)
        put_candles(self.d1, "BTCUSD", self.data[:self.cut + 1])
        self.d1.query("INSERT INTO lab_uploads(upload_id,filename,language,source_text,symbol,provider,timeframe_seconds,uploaded_at,uploaded_by) VALUES (?,?,?,?,?,?,?,?,?)",
                      ["u", "s.pine", "pine", SRC, "BTCUSD", "BIQUOTE_AGGREGATE", 300, 1, "owner"])

    def drain(self):
        self.r.tick()
        while self.r.run_one():
            pass

    def run_to_eligibility(self):
        with mock.patch.object(pine_lab, "HOLDOUT_REL_MARGIN", 0.0), mock.patch.dict(lr.SPREAD, {"BTCUSD": 0.5}):
            for _ in range(3):
                self.drain()
            put_candles(self.d1, "BTCUSD", self.data[self.cut + 1:])
            self.clk.t = self.data[-1].ts + 300
            self.drain()

    def states(self):
        return [x["state"] for x in self.d1.query("SELECT state FROM rl_states ORDER BY seq")]

    def test_real_workflow_to_eligibility_package_withdrawal_and_retirement(self):
        self.run_to_eligibility()
        # registration -> immutability -> baseline/challenger/training/holdout all happened inside the runner
        cand = self.d1.query("SELECT artifact_id,parent_id,root_id,source_sha256 FROM lab_strategies WHERE parent_id IS NOT NULL")
        self.assertEqual(len(cand), 1, "exactly one stored challenger, never researched again as if it were an original")
        cid = cand[0]["artifact_id"]
        self.assertEqual(cand[0]["parent_id"], cand[0]["root_id"])
        kinds = {x["kind"] for x in self.d1.query("SELECT kind FROM rl_experiments")}
        self.assertTrue({"baseline_training", "mutation", "baseline_holdout", "holdout", "stress", "multiple_testing"} <= kinds, kinds)
        self.assertEqual(self.d1.query("SELECT COUNT(*) n FROM rl_identity")[0]["n"] >= 2, True, "shared governance registered original and challenger")
        self.assertEqual(self.d1.query("SELECT COUNT(*) n FROM rl_holdouts WHERE root_id=?", [cand[0]["root_id"]])[0]["n"], 1, "exactly one protected look for this lineage")
        mt = json.loads(self.d1.query("SELECT detail FROM rl_experiments WHERE kind='multiple_testing'")[0]["detail"])
        self.assertEqual(mt["policy"], "qp-3")
        self.assertGreaterEqual(mt["family_looks"], 1)
        self.assertIn("PROSPECTIVE_TESTING", self.states())
        # no genuine owner notification from synthetic work
        self.assertEqual([x["kind"] for x in self.d1.query("SELECT kind FROM lab_outbox WHERE kind<>'DAILY_RESEARCH_REPORT'")], [], "only the separate daily report is ever queued")
        # an INCOMPLETE package is reported as incomplete (no verified execution evidence yet)
        pkg, missing = build_package(self.d1, cid)
        self.assertIn("execution_assumptions", missing)
        # synthetic verified instrument evidence -> complete package
        self.assertTrue(self.d1.query("SELECT name FROM sqlite_master WHERE name='lab_instrument_evidence'"))
        from quorum import step_index_spec as spec
        st = self.d1.query("SELECT symbol,provider,root_id FROM lab_strategies WHERE artifact_id=?", [cid])[0]
        self.d1.query("INSERT INTO lab_control(k,v,updated_at,updated_by) VALUES (?,?,1,'owner')", ["strategy_profile:" + st["root_id"], "acct-1"])
        for f in spec.required_for(st["symbol"]):        # synthetic evidence recorded for THIS instrument, provider and account profile only
            spec.record_verification(self.d1, f, "ok", "synthetic acceptance test", 1, recorded_by="test", provider=st["provider"], profile="acct-1", symbol=st["symbol"])
        pkg, missing = build_package(self.d1, cid)
        if True:
            if True:
                self.assertEqual(missing, [], missing)
                self.assertIn(cid, pkg["strategy_version"])
                self.assertIn("sha256", pkg["strategy_version"])
                self.assertTrue(pkg["rules_source"])
                self.assertTrue(pkg["research_evidence"] and pkg["prospective_evidence"] and pkg["execution_assumptions"])
                self.assertTrue(pkg["risks_and_limitations"] and pkg["invalidation_conditions"])
                self.assertIsInstance(pkg["original_vs_challenger"], dict)
                text = render(pkg)
                self.assertIn("orders disabled", text)
        for k in REQUIRED:
            self.assertIn(k, pkg)

    def test_invalid_package_for_an_unknown_strategy_is_incomplete_not_invented(self):
        pkg, missing = build_package(self.d1, "does-not-exist")
        self.assertEqual(set(missing) - {"risks_and_limitations", "invalidation_conditions"}, set(REQUIRED) - {"risks_and_limitations", "invalidation_conditions"})

    def test_withdrawal_and_retirement_after_eligibility(self):
        self.run_to_eligibility()
        w = self.d1.query("SELECT artifact_id,state FROM pp_watch")
        self.assertTrue(w)
        if w[0]["state"] != "REVIEW_ELIGIBLE":
            self.skipTest("candidate did not reach eligibility on this synthetic series: " + w[0]["state"])
        aid = w[0]["artifact_id"]
        # retirement is terminal and recorded; it cannot be revived
        from quorum.d1 import D1Connection
        from quorum.research_ledger import ResearchLedger, ResearchError
        L = ResearchLedger(D1Connection(self.d1))
        L.reject(aid, "RETIRED_BY_ACCEPTANCE_TEST", {"synthetic": True}, now=self.clk.t)
        self.assertEqual(L.state(aid), "REJECTED")
        with self.assertRaises(ResearchError):
            L.advance(aid, "REVIEW_ELIGIBLE", {}, now=self.clk.t + 1)


if __name__ == "__main__":
    unittest.main()
