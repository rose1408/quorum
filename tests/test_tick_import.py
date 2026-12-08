import io
import json
import os
import tempfile
import unittest
import zipfile
import datetime as dt

from quorum import tick_import as ti
from quorum import exness_ticks as ex
from quorum.d1 import SqliteD1
from quorum.lab_runner import shared_schema, STRATEGY_SCHEMA

TODAY = dt.date(2026, 12, 8)
OK = ti.CONFIRM


class Resp(io.BytesIO):
    status = 200
    def __enter__(self): return self
    def __exit__(self, *a): return False


def month_zip(year, month, n=900, seed=1):
    import random
    rnd = random.Random(seed)
    ms = ex.parse_ts_ms("%04d-%02d-02T00:00:00.000Z" % (year, month))
    mid, rows = 2000.0, ['"Exness","Symbol","Timestamp","Bid","Ask"']
    for _ in range(n):
        ms += rnd.randint(1000, 60_000)
        mid += rnd.uniform(-0.5, 0.5)
        s, m = divmod(ms, 1000)
        d = dt.datetime.fromtimestamp(s, dt.timezone.utc)
        rows.append('"Exness","XAUUSD","%s.%03dZ",%.3f,%.3f' % (d.strftime("%Y-%m-%dT%H:%M:%S"), m, mid - 0.1, mid + 0.1))
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("Exness_XAUUSD_%04d_%02d.csv" % (year, month), "\n".join(rows) + "\n")
    return b.getvalue()


class Gate(unittest.TestCase):
    def test_no_confirmation_means_no_network(self):
        called = []
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ti.TickImportError):
                ti.run("XAUUSD", ["2026-10"], "bid", "", d, opener=lambda *a, **k: called.append(1), today=TODAY)
            with self.assertRaises(ti.TickImportError):
                ti.run("XAUUSD", ["2026-10"], "bid", "yes", d, opener=lambda *a, **k: called.append(1), today=TODAY)
        self.assertEqual(called, [])

    def test_plan_refuses_unsafe_requests(self):
        bad = [("BTCUSD", ["2026-10"], "bid"), ("XAUUSD", ["2026-10"], ""), ("XAUUSD", ["2026-12"], "bid"), ("XAUUSD", ["2027-01"], "bid"),
               ("XAUUSD", ["2026-08", "2026-10"], "bid"), ("XAUUSD", ["2026-10", "2026-09"], "bid"), ("XAUUSD", [], "bid"),
               ("XAUUSD", ["2026-%02d" % m for m in range(1, 8)], "bid"), ("XAUUSD", ["10/2026"], "bid")]
        for sym, months, price in bad:
            with self.assertRaises(ti.TickImportError, msg=(sym, months, price)):
                ti.plan(sym, months, price, OK, TODAY)
        self.assertEqual(ti.plan("XAUUSD", ["2026-09", "2026-10"], "mid", OK, TODAY), [(2026, 9), (2026, 10)])

    def test_host_and_redirect_and_size_cap(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ti.TickImportError):
                ti.fetch_to("https://evil.example.com/x.zip", os.path.join(d, "x"))
            with self.assertRaises(ti.TickImportError):
                ti.fetch_to("http://" + ti.HOST + "/x.zip", os.path.join(d, "x"))
            big = lambda req, timeout=0: Resp(b"x" * 5000)
            with self.assertRaises(ti.TickImportError):
                ti.fetch_to(ti.archive_url("XAUUSD", 2026, 10), os.path.join(d, "x"), cap=1000, opener=big)
            self.assertFalse(os.path.exists(os.path.join(d, "x")))      # partial file removed
            with self.assertRaises(ti.TickImportError):
                ti._NoRedirect().redirect_request(None, None, 302, "", {}, "https://elsewhere/")


class EndToEnd(unittest.TestCase):
    def test_two_months_into_a_dataset_with_provenance_and_cleanup(self):
        zips = {ti.archive_url("XAUUSD", 2026, 9): month_zip(2026, 9, seed=1), ti.archive_url("XAUUSD", 2026, 10): month_zip(2026, 10, seed=2)}
        seen = []
        def opener(req, timeout=0):
            seen.append(req.full_url)
            return Resp(zips[req.full_url])
        d1 = SqliteD1()
        for s in STRATEGY_SCHEMA + shared_schema():
            d1.query(s)
        with tempfile.TemporaryDirectory() as wd:
            res = ti.run("XAUUSD", ["2026-09", "2026-10"], "bid", OK, wd, backend=d1, now=1_770_000_000, opener=opener, today=TODAY)
            self.assertFalse(os.path.exists(os.path.join(wd, "zips")))     # archives deleted, only candles kept
            man = json.load(open(os.path.join(wd, "import", "manifest.json")))
        self.assertEqual(seen, list(zips))
        self.assertEqual(man["provider"], "EXNESS_TICKS_BID")
        self.assertTrue(man["finalised"])
        self.assertEqual(len(man["files"]), 2)
        self.assertEqual(res["downloaded_bytes"], sum(len(v) for v in zips.values()))
        rows = d1.query("SELECT provider,timeframe_seconds,bars,quality_json FROM lab_datasets ORDER BY timeframe_seconds")
        self.assertEqual([r["provider"] for r in rows], ["EXNESS_TICKS_BID"] * 2)
        rep = json.loads(rows[0]["quality_json"])
        self.assertEqual(rep["price_convention"], "bid")
        self.assertIn("none", rep["qualification"]["calendar"])             # no Exness calendar is assumed
        self.assertNotEqual(rep["qualification"]["verdict"], "QUALIFIED")   # synthetic gaps have no evidence
        self.assertEqual(len(rep["source_files"]), 2)
        again = ti.run  # the same inputs produce the same dataset id (idempotent)
        with tempfile.TemporaryDirectory() as wd:
            ti.run("XAUUSD", ["2026-09", "2026-10"], "bid", OK, wd, backend=d1, now=1_770_000_100, opener=opener, today=TODAY)
        self.assertEqual(d1.query("SELECT COUNT(*) n FROM lab_datasets")[0]["n"], 2)


if __name__ == "__main__":
    unittest.main()
