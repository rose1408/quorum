import json
import shutil
import subprocess
import unittest
from pathlib import Path

from quorum import market_calendar as mc

ROOT = Path(__file__).resolve().parents[1]
TF = 300


class MarketCalendarTests(unittest.TestCase):
    def test_known_boundaries_winter_and_summer(self):
        import datetime as dt
        u = lambda *a: int(dt.datetime(*a, tzinfo=dt.timezone.utc).timestamp())
        # winter: 22:00 UTC break start (17:00 EST), reopen 23:00 UTC
        self.assertTrue(mc.is_open(u(2026, 12, 2, 21, 55)))
        self.assertFalse(mc.is_open(u(2026, 12, 2, 22, 0)))
        self.assertTrue(mc.is_open(u(2026, 12, 2, 23, 0)))
        # summer (EDT): break 21:00-22:00 UTC
        self.assertFalse(mc.is_open(u(2026, 7, 8, 21, 30)))
        self.assertTrue(mc.is_open(u(2026, 7, 8, 22, 0)))
        # weekend: Friday 17:00 ET to Sunday 18:00 ET
        self.assertFalse(mc.is_open(u(2026, 12, 5, 22, 0)))
        self.assertFalse(mc.is_open(u(2026, 12, 6, 12, 0)))
        self.assertTrue(mc.is_open(u(2026, 12, 6, 23, 0)))

    def test_classification_never_excuses_what_it_cannot_explain(self):
        import datetime as dt
        u = lambda *a: int(dt.datetime(*a, tzinfo=dt.timezone.utc).timestamp())
        self.assertEqual(mc.classify_gap(u(2026, 12, 2, 21, 55), u(2026, 12, 2, 23, 0), TF), "CLOSURE")
        self.assertEqual(mc.closure_kind(u(2026, 12, 2, 21, 55), TF), "DAILY_BREAK")
        self.assertEqual(mc.classify_gap(u(2026, 12, 4, 21, 55), u(2026, 12, 6, 23, 0), TF), "CLOSURE")
        self.assertEqual(mc.closure_kind(u(2026, 12, 4, 21, 55), TF), "WEEKEND")
        # a Friday that stops at 18:10 UTC (early close candidate) is MISSING, not a closure
        self.assertEqual(mc.classify_gap(u(2026, 11, 27, 18, 10), u(2026, 11, 29, 23, 0), TF), "MISSING")
        self.assertEqual(mc.classify_gap(u(2026, 12, 1, 20, 0), u(2026, 12, 1, 20, 25), TF), "MISSING")
        # a bar inside the daily break contradicts the calendar
        self.assertEqual(mc.classify_gap(u(2026, 12, 2, 21, 55), u(2026, 12, 2, 22, 0), TF), "MISMATCH")

    @unittest.skipUnless(shutil.which("node"), "node not available")
    def test_matches_the_javascript_calendar_the_worker_uses(self):
        script = (
            "import('./cloud/session-calendar.mjs').then(m=>{const out=[];"
            "for(let t=1767225600;t<1830297600;t+=1800*7+300){out.push([t,m.isOpen(t)?1:0,m.NY17.next(t,300),m.NY17.next(t,900)]);}"
            "const pairs=[];for(let t=1790000000;t<1805000000;t+=86400*3+3300){const a=Math.floor(t/300)*300;"
            "for(const d of [300,600,3300+300,172800,200000])pairs.push([a,a+d,m.classifyGap(a,a+d,300)]);}"
            "console.log(JSON.stringify({out,pairs}));})")
        res = subprocess.run(["node", "-e", script], cwd=ROOT, capture_output=True, text=True, check=True)
        data = json.loads(res.stdout)
        for t, o, n5, n15 in data["out"]:
            self.assertEqual(int(mc.is_open(t)), o, t)
            self.assertEqual(mc.next_bar(t, 300), n5, t)
            self.assertEqual(mc.next_bar(t, 900), n15, t)
        for a, b, kind in data["pairs"]:
            self.assertEqual(mc.classify_gap(a, b, 300), kind, (a, b))
        self.assertGreater(len(data["out"]), 4000)


if __name__ == "__main__":
    unittest.main()
