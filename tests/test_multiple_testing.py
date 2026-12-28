"""Multiple-testing enforcement (qualification policy qp-2): reproducible synthetic demonstrations."""
import random
import sqlite3
import unittest

from quorum import governance
from quorum.research_ledger import ResearchLedger


def noise(n, seed, mu=0.0):
    r = random.Random(seed)
    return [r.gauss(mu, 1.0) for _ in range(n)]


class Correction(unittest.TestCase):
    def test_sidak_values(self):
        self.assertAlmostEqual(governance.sidak_alpha(1), 0.05)
        self.assertAlmostEqual(governance.sidak_alpha(10), 1 - 0.95 ** 0.1)
        self.assertLess(governance.sidak_alpha(10), governance.sidak_alpha(2))
        self.assertAlmostEqual(governance.sidak_alpha(0), 0.05)

    def test_deterministic_for_a_seed(self):
        r = noise(30, 1, 0.3)
        self.assertEqual(governance.signflip_pvalue(r, seed=5, sims=500), governance.signflip_pvalue(r, seed=5, sims=500))
        self.assertIsNone(governance.signflip_pvalue([1.0], seed=1))

    def test_a_real_edge_survives_a_large_family_noise_does_not(self):
        edge = governance.holdout_significance(noise(80, 2, 0.8), family_looks=20, seed=3)
        self.assertTrue(edge["significant"], edge)
        weak = governance.holdout_significance(noise(30, 4, 0.0), family_looks=1, seed=3)
        self.assertEqual(weak["policy"], "qp-2")

    def test_the_same_marginal_result_passes_alone_and_fails_inside_a_big_family(self):
        r = noise(40, 11, 0.4)
        p = governance.signflip_pvalue(r, seed=1)
        self.assertLess(p, 0.05)                           # marginal evidence
        lone = governance.holdout_significance(r, family_looks=1, seed=1)
        many = governance.holdout_significance(r, family_looks=60, seed=1)
        self.assertTrue(lone["significant"])
        self.assertFalse(many["significant"])

    def test_family_wise_false_positive_rate_is_controlled_under_the_null(self):
        """200 repeated searches of 10 null strategies each: uncorrected, a search of 10 finds a 'significant' one ~40% of the time; corrected, ~5% or less."""
        uncorrected = corrected = 0
        searches, k = 200, 10
        for s in range(searches):
            ps = [governance.signflip_pvalue(noise(30, 1000 * s + j), seed=j, sims=300) for j in range(k)]
            uncorrected += min(ps) <= 0.05
            corrected += min(ps) <= governance.sidak_alpha(k)
        self.assertGreater(uncorrected / searches, 0.25)
        self.assertLess(corrected / searches, 0.12)


class FamilyAccounting(unittest.TestCase):
    def ledger_with_looks(self, n, symbol="X", provider="P"):
        db = sqlite3.connect(":memory:")
        L = ResearchLedger(db)
        for i in range(n):
            db.execute("INSERT INTO rl_holdouts(root_id,artifact_id,symbol,provider,timeframe,start_ts,end_ts,dataset_id,at) VALUES (?,?,?,?,?,?,?,?,?)",
                       (f"r{i}", f"a{i}", symbol, provider, 300, 1, 2, f"d{i}", 1))
        return db

    def test_family_is_instrument_and_provider_not_everything(self):
        db = self.ledger_with_looks(7)
        self.assertEqual(governance.look_count(db, "X", "P"), 7)
        self.assertEqual(governance.look_count(db, "Y", "P"), 0)       # an unrelated family is not penalised
        self.assertEqual(governance.look_count(db, "X", "Q"), 0)       # a different provider feed is a separate family

    def test_history_is_not_invented_and_reassessment_is_read_only(self):
        db = self.ledger_with_looks(0)
        db.execute("INSERT INTO rl_states(artifact_id,root_id,state,at,evidence) VALUES ('old','old','STRESS_TESTED',1,'{}')")
        before = db.execute("SELECT COUNT(*) FROM rl_states").fetchone()[0]
        rep = governance.reassess_report(db)
        self.assertEqual(rep["writes"], 0)
        self.assertEqual(rep["candidates"][0]["qp2_assessment"], "INSUFFICIENT_RECORD")
        self.assertEqual(rep["candidates"][0]["qualified_under"], "qp-1")
        self.assertEqual(db.execute("SELECT COUNT(*) FROM rl_states").fetchone()[0], before)


if __name__ == "__main__":
    unittest.main()
