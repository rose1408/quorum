import unittest
from quorum.paper import new_account,advance,marked_equity
from quorum.types import Candle,Proposal,Side
from quorum.backtest import CostModel


class PaperTests(unittest.TestCase):
    def test_next_open_gap_and_restart(self):
        bars=[Candle(300,100,101,99,100),Candle(600,100,101,99.5,100),
              Candle(900,97,98,96,97)]
        def signal(h):
            return Proposal("X",Side.LONG,100,99,103,"test") if len(h)==1 else None
        costs=CostModel(spread=.1)
        state=new_account(1000,0)
        self.assertEqual(advance(state,bars,signal,costs,end=1),[])
        self.assertIsNotNone(state["pending"])
        self.assertEqual(advance(state,bars,signal,costs,end=2),[])
        self.assertIsNotNone(state["position"])
        events=advance(state,bars,signal,costs)
        self.assertEqual(len(events),1)
        self.assertEqual(events[0]["exit"],97)
        self.assertLess(events[0]["net_r"],-3)
        self.assertEqual(advance(state,bars,signal,costs),[])
        other=new_account(1000,0)
        advance(other,bars,signal,costs)
        self.assertEqual(state,other)

    def test_stop_before_target(self):
        bars=[Candle(300,100,100,100,100),Candle(600,100,105,95,100)]
        state=new_account(1000,0)
        events=advance(state,bars,lambda h:Proposal("X",Side.LONG,100,99,102,"test") if len(h)==1 else None,CostModel())
        self.assertEqual(events[0]["exit"],99)
        self.assertLess(marked_equity(state,bars[-1],CostModel()),1000)
