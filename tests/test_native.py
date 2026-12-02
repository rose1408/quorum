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

    def test_mt5_demo_metadata_and_closed_bars(self):
        from types import SimpleNamespace as N
        from quorum.native_feeds import mt5_snapshot
        from pathlib import Path
        class Fake:
            ACCOUNT_TRADE_MODE_DEMO=0
            ORDER_TYPE_BUY=0
            ORDER_TYPE_SELL=1
            TIMEFRAME_M5=5
            def initialize(self,*a,**k): return True
            def shutdown(self): pass
            def account_info(self): return N(trade_mode=0,company="Demo",server="Demo-Server",currency="USD")
            def symbol_info(self,s): return N(name=s,trade_tick_size=.01,trade_tick_value_loss=1,
                trade_contract_size=100,volume_min=.01,volume_max=10,volume_step=.01)
            def symbol_info_tick(self,s): return N(time=1000,bid=100,ask=100.01)
            def order_calc_profit(self,*a): return -1
            def copy_rates_from_pos(self,s,tf,pos,count):
                assert pos==1
                return [{"time":300,"open":100,"high":101,"low":99,"close":100}]
        spec={"provider":"deriv_mt5","provider_symbol":"X","symbol":"X","timeframe_s":300,
              "terminal_path":str(Path.cwd()/"terminal"),"expected_company":"Demo","expected_server":"Demo-Server"}
        snap,inst=mt5_snapshot(spec,mt5=Fake(),now=1000)
        self.assertEqual(snap["candles"][0]["epoch"],300)
        self.assertTrue(inst.terminal_calculation_confirmed)
        with self.assertRaises(ValueError):
            mt5_snapshot({**spec,"expected_server":"wrong"},mt5=Fake(),now=1000)
