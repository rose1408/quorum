import tempfile
import unittest
from pathlib import Path

from quorum.agents.risk_manager import AccountState, RiskManager, RiskLimits
from quorum.backtest import CostModel
from quorum.learning import connect, fingerprint, profile_from
from quorum.types import Candle, Proposal, Side, Vote


class FoundationTests(unittest.TestCase):
    def setUp(self):
        self.p = Proposal("X", Side.LONG, 100, 99, 102, "test")

    def test_costs_inside_budget(self):
        v = RiskManager().review(self.p, AccountState(1000), CostModel(spread=.2))
        self.assertEqual(v.vote, Vote.APPROVE)
        self.assertLessEqual(v.metrics["modeled_loss"], 10)
        self.assertAlmostEqual(v.size, 10 / 1.2)

    def test_existing_risk_unknown(self):
        v = RiskManager(RiskLimits(max_open_positions=2)).review(self.p, AccountState(1000, open_positions=1))
        self.assertEqual(v.vote, Vote.REJECT)

    def test_daily_budget(self):
        v = RiskManager().review(self.p, AccountState(1000, daily_pnl=-28))
        self.assertAlmostEqual(v.size, 2)

    def test_nonfinite_rejected(self):
        self.assertEqual(RiskManager().review(self.p, AccountState(float("nan"))).vote, Vote.REJECT)

    def test_fingerprint_detects_revision(self):
        a = [Candle(1, 1, 2, 1, 2)]
        self.assertNotEqual(fingerprint(a), fingerprint([Candle(1, 1, 3, 1, 2)]))

    def test_database_reopens(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "research.sqlite3"
            db = connect(path)
            db.execute("INSERT INTO errors VALUES(1,'X','test')")
            db.commit()
            db.close()
            db = connect(path)
            self.assertEqual(db.execute("SELECT count(*) FROM errors").fetchone()[0], 1)
            db.close()

    def test_explicit_costs(self):
        with self.assertRaises(ValueError):
            profile_from({"profile": "forex", "source": "export", "costs":
                          dict(spread=0, slippage=0, fee=0, overnight_pct=0)})
