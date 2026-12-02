import json
import tempfile
import unittest
from pathlib import Path
from quorum.learning import connect
from quorum.dashboard_pages import page_data,render_page
from quorum.portfolio_view import aligned_correlation


class DashboardInteractionTests(unittest.TestCase):
    def test_filter_escapes_and_matches(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"r.sqlite3"
            db=connect(path)
            with db:
                db.execute("INSERT INTO errors VALUES(1,'BTCUSD','test')")
                db.execute("INSERT INTO errors VALUES(2,'EURUSD','test')")
            db.close()
            data=page_data(path,"diagnostics")
            rendered=render_page("diagnostics",data,"BTCUSD")
            self.assertIn("BTCUSD",rendered)
            self.assertNotIn("EURUSD",rendered)
            rendered=render_page("diagnostics",data,'"><script>')
            self.assertNotIn("<script>",rendered)
            self.assertIn("No recorded evidence",rendered)

    def test_correlations_need_aligned_nonconstant_returns(self):
        candles=[{"ts":300*i,"close":100+i*i} for i in range(45)]
        a={"timeframe_s":300,"candles":candles}
        corr,n=aligned_correlation(a,a)
        self.assertEqual(n,44)
        self.assertAlmostEqual(corr,1)
        self.assertEqual(aligned_correlation(a,{**a,"timeframe_s":60}),(None,0))
