"""Scientific qualification policy qp-3: reproducible demonstrations under DEPENDENT returns, skewness, volatility clustering and correlated hypotheses.
qp-2 (sign-flip + Sidak) is reproduced here as the failing baseline so the reason for qp-3 stays on record. All data is synthetic."""
import math
import random
import sqlite3
import unittest

from quorum import governance
from quorum.research_ledger import ResearchLedger


def gen(kind, n, rng, mu=0.0):
    if kind == "iid":
        out = [rng.gauss(0, 1) for _ in range(n)]
    elif kind.startswith("ar1_"):
        phi, x, out = float(kind[4:]), 0.0, []
        for _ in range(n + 50):
            x = phi * x + rng.gauss(0, 1)
            out.append(x)
        out = out[50:]
    elif kind == "skew":                      # R-multiples: -1 (60%) / +1.5 (40%): mean 0, asymmetric
        out = [1.5 if rng.random() < 0.4 else -1.0 for _ in range(n)]
    elif kind == "volcluster":
        h, out = 1.0, []
        for _ in range(n + 50):
            r = math.sqrt(h) * rng.gauss(0, 1)
            h = 0.1 + 0.2 * r * r + 0.7 * h
            out.append(r)
        out = out[50:]
    elif kind == "overlap":                   # overlapping holding periods: each return shares 3 of 4 shocks
        z = [rng.gauss(0, 1) for _ in range(n + 3)]
        out = [sum(z[i:i + 4]) / 2 for i in range(n)]
    elif kind == "skew_ar":
        x, out = 0.0, []
        for _ in range(n + 50):
            x = 0.4 * x + (1.5 if rng.random() < 0.4 else -1.0)
            out.append(x)
        out = out[50:]
    return [x + mu for x in out]


def size(kind, n=40, reps=400, seed=1, fn=None, mu=0.0):
    rng = random.Random(seed)
    hit = 0
    for k in range(reps):
        r = gen(kind, n, rng, mu)
        hit += fn(r) is not None and fn(r) <= 0.05
    return hit / reps


qp3 = lambda r: governance.effective_n_ttest(r)[0]
qp2 = lambda r: governance.signflip_pvalue(r, seed=3, sims=300)


class Qp3SizeUnderDependence(unittest.TestCase):
    def test_qp3_holds_nominal_size_in_every_dependent_scenario(self):
        for kind in ("iid", "ar1_0.3", "ar1_0.6", "skew", "volcluster", "overlap", "skew_ar"):
            for n in (40, 120):
                s = size(kind, n=n, reps=400, seed=5, fn=qp3)
                self.assertLessEqual(s, 0.07, (kind, n, s))

    def test_qp2_baseline_was_anticonservative_under_serial_dependence(self):
        """This is why qp-2 was replaced: the sign-flip test rejects a true null far too often when returns are serially dependent."""
        self.assertGreater(size("ar1_0.6", reps=250, seed=5, fn=qp2), 0.09)
        self.assertGreater(size("overlap", reps=250, seed=5, fn=qp2), 0.12)

    def test_qp3_keeps_useful_power_for_a_real_independent_edge(self):
        self.assertGreater(size("iid", n=40, reps=300, seed=9, fn=qp3, mu=0.5), 0.6)

    def test_qp3_loses_power_under_dependence_by_design(self):
        dep = size("ar1_0.3", n=40, reps=300, seed=9, fn=qp3, mu=0.5)
        ind = size("iid", n=40, reps=300, seed=9, fn=qp3, mu=0.5)
        self.assertLess(dep, ind)


class Correction(unittest.TestCase):
    def test_bonferroni_is_alpha_over_k_and_stricter_than_sidak(self):
        self.assertAlmostEqual(governance.bonferroni_alpha(1), 0.05)
        self.assertAlmostEqual(governance.bonferroni_alpha(10), 0.005)
        self.assertLess(governance.bonferroni_alpha(10), governance.sidak_alpha(10))

    def test_t_tail_matches_known_values(self):
        self.assertAlmostEqual(governance._t_sf(0.0, 10), 0.5, places=6)
        self.assertAlmostEqual(governance._t_sf(1.812461, 10), 0.05, places=3)      # t(10) 95th percentile
        self.assertAlmostEqual(governance._t_sf(-1.812461, 10), 0.95, places=3)
        self.assertAlmostEqual(governance._t_sf(2.228139, 10), 0.025, places=3)

    def test_family_wise_error_is_controlled_over_correlated_searches(self):
        """Searches of 10 hypotheses that share one dependent return stream (correlated, shared data): uncorrected finds a 'discovery' often; corrected, at most ~5%."""
        rng = random.Random(21)
        searches, k = 150, 10
        unc = cor = 0
        for _ in range(searches):
            common = gen("ar1_0.4", 60, rng)
            ps = []
            for _j in range(k):
                own = gen("iid", 60, rng)
                ps.append(governance.effective_n_ttest([0.8 * a + 0.6 * b for a, b in zip(common, own)])[0])    # strongly correlated hypotheses
            unc += min(ps) <= 0.05
            cor += min(ps) <= governance.bonferroni_alpha(k)
        self.assertGreater(unc / searches, 0.08)
        self.assertLessEqual(cor / searches, 0.07)

    def test_a_marginal_result_passes_alone_and_fails_inside_a_big_family_and_a_real_edge_survives(self):
        r = gen("iid", 40, random.Random(11), mu=0.45)
        p = governance.effective_n_ttest(r)[0]
        self.assertLess(p, 0.05)
        self.assertTrue(governance.holdout_significance(r, family_looks=1)["significant"])
        self.assertFalse(governance.holdout_significance(r, family_looks=60)["significant"])
        edge = gen("iid", 150, random.Random(2), mu=0.7)
        self.assertTrue(governance.holdout_significance(edge, family_looks=20)["significant"])

    def test_degenerate_and_tiny_samples_never_qualify(self):
        self.assertFalse(governance.holdout_significance([1.0, 1.0], family_looks=1)["significant"])
        self.assertIsNone(governance.holdout_significance([1.0], family_looks=1)["p"])
        self.assertTrue(governance.holdout_significance([0.0] * 30, family_looks=1)["p"] == 1.0)


class DocumentedLimitsAreBlockers(unittest.TestCase):
    """qp-3's documented limits are enforced: evidence outside the validated range cannot qualify, however good the p-value looks."""

    def test_small_sample_cannot_qualify_even_with_a_huge_edge(self):
        r = [1.0 + 0.01 * i for i in range(20)]
        sig = governance.holdout_significance(r, family_looks=1)
        self.assertIn("SMALL_SAMPLE", sig["validity_blockers"])
        self.assertFalse(sig["significant"])

    def test_negative_skew_cannot_qualify_but_positive_skew_is_not_blocked(self):
        neg = [-8.0 if i in (7, 31, 58) else 0.4 for i in range(80)]       # rare large losses
        sig = governance.holdout_significance(neg, family_looks=1)
        self.assertIn("NEGATIVE_SKEW", sig["validity_blockers"])
        self.assertFalse(sig["significant"])
        pos = [8.0 if i in (7, 31, 58) else -0.1 for i in range(80)]       # rare large wins: the test was measured conservative here
        self.assertNotIn("NEGATIVE_SKEW", governance.holdout_significance(pos, family_looks=1)["validity_blockers"])

    def test_negative_skew_inflation_that_justifies_the_blocker_is_reproducible(self):
        rng = random.Random(9)
        hit = sum((governance.effective_n_ttest([(1.0 if rng.random() < 0.9 else -9.0) for _ in range(54)])[0] or 1) <= 0.05 for _ in range(800))
        self.assertGreater(hit / 800, 0.06)       # nominal 5%: this is the inflation the blocker prevents
        rng = random.Random(9)
        hit = sum((governance.effective_n_ttest([(9.0 if rng.random() < 0.1 else -1.0) for _ in range(54)])[0] or 1) <= 0.05 for _ in range(800))
        self.assertLess(hit / 800, 0.03)          # positive skew is conservative, hence not blocked

    def test_higher_order_dependence_cannot_qualify(self):
        data = [1.0 if i % 3 == 0 else -0.2 for i in range(60)]          # a lag-3 cycle that a lag-1 model cannot see
        sig = governance.holdout_significance(data, family_looks=1)
        self.assertIn("HIGHER_ORDER_DEPENDENCE", sig["validity_blockers"])
        self.assertFalse(sig["significant"])

    def test_clean_evidence_has_no_blockers_and_can_qualify(self):
        data = gen("iid", 150, random.Random(2), mu=0.7)
        sig = governance.holdout_significance(data, family_looks=5)
        self.assertEqual(sig["validity_blockers"], [])
        self.assertTrue(sig["significant"])

    def test_blockers_are_not_triggered_by_the_simulated_null_scenarios(self):
        rng = random.Random(3)
        hits = sum(bool(governance.validity_blockers(gen("ar1_0.3", 60, rng))) for _ in range(200))
        self.assertLess(hits / 200, 0.35)        # lag-2..5 noise screen must not block most ordinary evidence


class FamilyAccounting(unittest.TestCase):
    def ledger_with_looks(self, n, symbol="X", provider="P"):
        db = sqlite3.connect(":memory:")
        ResearchLedger(db)
        for i in range(n):
            db.execute("INSERT INTO rl_holdouts(root_id,artifact_id,symbol,provider,timeframe,start_ts,end_ts,dataset_id,at) VALUES (?,?,?,?,?,?,?,?,?)",
                       (f"r{i}", f"a{i}", symbol, provider, 300, 1, 2, f"d{i}", 1))
        return db

    def test_family_is_instrument_and_provider_not_everything(self):
        db = self.ledger_with_looks(7)
        self.assertEqual(governance.look_count(db, "X", "P"), 7)
        self.assertEqual(governance.look_count(db, "Y", "P"), 0)
        self.assertEqual(governance.look_count(db, "X", "Q"), 0)

    def test_history_is_not_invented_and_reassessment_is_read_only(self):
        db = self.ledger_with_looks(0)
        db.execute("INSERT INTO rl_states(artifact_id,root_id,state,at,evidence) VALUES ('old','old','STRESS_TESTED',1,'{}')")
        before = db.execute("SELECT COUNT(*) FROM rl_states").fetchone()[0]
        rep = governance.reassess_report(db)
        self.assertEqual(rep["writes"], 0)
        self.assertEqual(rep["candidates"][0]["current_policy_assessment"], "INSUFFICIENT_RECORD")
        self.assertEqual(rep["candidates"][0]["qualified_under"], "qp-1")
        self.assertEqual(db.execute("SELECT COUNT(*) FROM rl_states").fetchone()[0], before)


if __name__ == "__main__":
    unittest.main()
