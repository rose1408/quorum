import sqlite3
import unittest
from quorum.evolution import register_strategy, create_challenger
from quorum.evolution_store import EvolutionStore

class StoreTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.store = EvolutionStore(self.db)
        self.parent = register_strategy(source="strategy('xau')", language="pine",
            symbol="XAUUSD", provider="DERIV_PUBLIC", timeframe=900, settings={})

    def test_roundtrip(self):
        self.store.save(self.parent)
        self.store.save(self.parent)
        self.assertEqual(EvolutionStore(self.db).load(self.parent.artifact_id), self.parent)

    def test_lineage(self):
        child = create_challenger(self.parent, source="strategy('changed')", settings={})
        with self.assertRaises(sqlite3.IntegrityError):
            self.store.save(child)
        self.store.save(self.parent)
        self.store.save(child)
        self.assertEqual(self.store.load(child.artifact_id), child)

    def test_evidence_dedup(self):
        self.store.save(self.parent)
        args = (self.parent.artifact_id, "holdout", "dataset-a", {"net": -1})
        self.assertEqual(self.store.record(*args), self.store.record(*args))
        self.assertEqual(self.db.execute("SELECT count(*) FROM evolution_evidence").fetchone()[0], 1)

    def test_step_import_blocked(self):
        step = register_strategy(source="strategy('step')", language="pine",
            symbol="STEP_INDEX", provider="DERIV_PUBLIC", timeframe=300, settings={})
        with self.assertRaises(ValueError):
            self.store.save(step)
