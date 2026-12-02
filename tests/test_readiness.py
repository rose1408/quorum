import tempfile
import unittest
from pathlib import Path
from quorum.learning import connect
from quorum.readiness import inspect
from quorum.security_check import source_findings


class ReadinessTests(unittest.TestCase):
    def test_empty_db_cannot_be_ready(self):
        with tempfile.TemporaryDirectory() as folder:
            db=connect(Path(folder)/"r.sqlite3")
            report=inspect(db,{"markets":[]},1000)
            self.assertFalse(report["production_ready"])
            self.assertFalse(report["orders_enabled"])
            self.assertEqual(report["prospective_completed_candidates"],0)
            self.assertTrue(all(not x["configured"] for x in report["coverage"]))
            db.close()

    def test_forbidden_calls_detected(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder)
            (root/"quorum").mkdir()
            (root/"quorum"/"bad.py").write_text("mt5.order_send({})",encoding="utf-8")
            self.assertEqual(source_findings(root)[0][2],"order_send")
