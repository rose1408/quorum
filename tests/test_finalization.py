import json
import tempfile
import unittest
from pathlib import Path
from quorum.learning import connect
from quorum.paper import new_account,advance
from quorum.backtest import CostModel
from quorum.types import Candle,Proposal,Side
from quorum.learning_trials import evaluate_trials
from quorum.profiles import PROFILES


class FinalizationTests(unittest.TestCase):
    def test_financing_unknown_horizon_blocks_virtual_entry(self):
        bars=[Candle(100,100,101,99,100),Candle(200,100,101,99.5,100)]
        state=new_account(1000,0)
        advance(state,bars,lambda h:Proposal("X",Side.LONG,100,99,103,"test"),CostModel(overnight_pct=.01))
        self.assertIsNone(state["position"])

    def test_halted_account_still_manages_protected_open_position(self):
        bars=[Candle(100,100,101,99,100),Candle(200,100,101,99.5,100),Candle(300,97,98,96,97)]
        state=new_account(1000,0)
        signal=lambda h:Proposal("X",Side.LONG,100,99,103,"test") if len(h)==1 else None
        advance(state,bars,signal,CostModel(),end=2)
        state["halt"]=True
        events=advance(state,bars,signal,CostModel())
        self.assertEqual(len(events),1)
        self.assertIsNone(state["position"])

    def test_trial_cannot_use_history_before_freeze(self):
        with tempfile.TemporaryDirectory() as folder:
            db=connect(Path(folder)/"r.sqlite3")
            with db:
                db.execute("INSERT INTO research VALUES(1,'X','p','d',1,100,1000,'{}')")
                arm={"family":None,"params":None,"exam_passed":False}
                db.execute("INSERT INTO learning_trials VALUES(1,1000,1,?,NULL)",
                           (json.dumps(dict(adaptive=arm,control=arm,window_bars=2,minimum_closed_trades=1)),))
                candles=[Candle(t,100,101,99,100) for t in (100,200,300,1100)]
                evaluate_trials(db,"X","p",candles,PROFILES["step"],(),1000,1200)
                self.assertIsNone(db.execute("SELECT result FROM learning_trials").fetchone()[0])
                candles.append(Candle(1400,100,101,99,100))
                evaluate_trials(db,"X","p",candles,PROFILES["step"],(),1000,1500)
                result=json.loads(db.execute("SELECT result FROM learning_trials").fetchone()[0])
                self.assertEqual(result["start"],1100)
                self.assertEqual(result["outcome"],"insufficient_trades")
            db.close()
