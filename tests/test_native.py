import unittest
from quorum.native_feeds import deriv_snapshot
from quorum.instruments import Instrument, model_lots


class NativeTests(unittest.TestCase):
    def test_deriv_identity(self):
        def request(payload):
            return dict(msg_type="candles",req_id=1,echo_req=payload,
                        candles=[dict(epoch=300,open=1,high=2,low=1,close=2)])
        self.assertEqual(deriv_snapshot("STEP","stpRNG",300,request=request)["candles"][0]["epoch"],300)
        with self.assertRaises(ValueError):
            deriv_snapshot("STEP","stpRNG",300,request=lambda p:dict(error={"code":"x"}))

    def test_monetary_sizing_and_stale_evidence(self):
        i=Instrument("X","mt5_demo","USD",1000,.01,1,100,.01,100,.01,True)
        args=dict(symbol="X",currency="USD",now=1001,equity=1000,risk_fraction=.01,
                  entry=100,stop=99,adverse_price_buffer=.1,fees_per_lot=2,remaining_budget=10)
        result=model_lots(i,**args)
        self.assertEqual(result["lots"],.08)
        self.assertLessEqual(result["modeled_loss"],10)
        self.assertFalse(result["orders_enabled"])
        with self.assertRaises(ValueError):
            model_lots(i,**{**args,"now":2000})
        with self.assertRaises(ValueError):
            model_lots(i,**{**args,"currency":"EUR"})
