import unittest
from quorum.evolution import register_strategy, create_challenger

class EvolutionTests(unittest.TestCase):
    def baseline(self):
        return register_strategy(source="strategy('baseline')", language="pine",
            symbol="STEP_INDEX", provider="DERIV_PUBLIC", timeframe=300, settings={"length": 21})

    def test_identity(self):
        self.assertEqual(self.baseline(), self.baseline())

    def test_challenger(self):
        p = self.baseline()
        c = create_challenger(p, source="strategy('changed logic')", settings={"length": 21})
        self.assertNotEqual(p.artifact_id, c.artifact_id)
        self.assertIn(p.artifact_id, c.manifest_json)
        self.assertEqual(p, self.baseline())

    def test_noop(self):
        with self.assertRaises(ValueError):
            create_challenger(self.baseline(), source="strategy('baseline')", settings={"length": 21})

    def test_invalid_source(self):
        with self.assertRaises(ValueError):
            register_strategy(source="[]", language="rules-json", symbol="XAUUSD",
                provider="DERIV_PUBLIC", timeframe=900, settings={})

if __name__ == "__main__":
    unittest.main()
