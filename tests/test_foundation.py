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

    def test_bridge_deduplicates_and_blocks_revisions(self):
        from quorum.feed_bridge import ingest
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "candles.csv"
            candle = {"epoch": 300, "open": 1, "high": 2, "low": 1, "close": 2}
            snap = {"granularity_seconds": 300, "candles": [candle]}
            self.assertEqual(ingest(snap, path, 300, now=600), 1)
            self.assertEqual(ingest(snap, path, 300, now=600), 0)
            with self.assertRaises(ValueError):
                ingest({"granularity_seconds": 300, "candles": [{**candle, "high": 3}]}, path, 300, now=600)

    def test_bridge_ignores_open_candle(self):
        from quorum.feed_bridge import ingest
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "candles.csv"
            candle = {"epoch": 300, "open": 1, "high": 2, "low": 1, "close": 2}
            self.assertEqual(ingest({"granularity_seconds": 300, "candles": [candle]}, path, 300, now=599), 0)
            self.assertFalse(path.exists())

    def test_reconciles_existing_exposures(self):
        from quorum.agents.risk_manager import ExistingExposure
        account = AccountState(1000, open_positions=1, existing_risk=5,
                               exposures=(ExistingExposure("Y", Side.SHORT, 5),))
        self.assertEqual(account.reconciled_risk(), 5)
        self.assertEqual(RiskManager(RiskLimits(max_open_positions=2)).review(self.p, account).vote, Vote.APPROVE)
        account.existing_risk = 1
        self.assertEqual(RiskManager(RiskLimits(max_open_positions=2)).review(self.p, account).vote, Vote.REJECT)
