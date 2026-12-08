import json
import os
import random
import tempfile
import unittest
import zipfile

from quorum import exness_ticks as ex

HEAD = '"Exness","Symbol","Timestamp","Bid","Ask"\n'
BASE = ex.parse_ts_ms("2026-01-05T00:00:00.000Z")


def iso(ms):
    s, m = divmod(ms, 1000)
    import datetime as dt
    d = dt.datetime.fromtimestamp(s, dt.timezone.utc)
    return d.strftime("%Y-%m-%dT%H:%M:%S") + ".%03dZ" % m


def row(ms, bid, ask, sym="XAUUSD"):
    return '"Exness","%s","%s",%s,%s\n' % (sym, iso(ms), bid, ask)


def synth(n=600, seed=3):
    rnd, ms, mid, out = random.Random(seed), BASE, 2000.0, []
    for _ in range(n):
        ms += rnd.randint(500, 40_000)
        mid += rnd.uniform(-0.6, 0.6)
        sp = round(rnd.choice([0.2, 0.25, 0.3, 0.4]), 2)
        out.append((ms, round(mid - sp / 2, 3), round(mid + sp / 2, 3)))
    return out


def write(d, name, ticks, header=True):
    p = os.path.join(d, name)
    with open(p, "w", newline="") as f:
        if header:
            f.write(HEAD)
        for ms, b, a in ticks:
            f.write(row(ms, b, a))
    return p


def reference(ticks, tf, price, final):
    """Independent brute-force aggregation."""
    buckets = {}
    for ms, b, a in ticks:
        buckets.setdefault(ms // (tf * 1000) * tf, []).append((b, a, (b + a) / 2))
    keys = sorted(buckets)
    if not final:
        keys = keys[:-1]
    idx = {"bid": 0, "ask": 1, "mid": 2}[price]
    out = []
    for k in keys:
        v = [x[idx] for x in buckets[k]]
        out.append((k, v[0], max(v), min(v), v[-1]))
    return out


class Timestamps(unittest.TestCase):
    def test_millisecond_exact(self):
        self.assertEqual(ex.parse_ts_ms("1970-01-01T00:00:01.100Z"), 1100)
        self.assertEqual(ex.parse_ts_ms('"2026-01-05T00:00:00Z"'), BASE)

    def test_rejects_non_utc_or_garbage(self):
        for bad in ("2026-01-05 00:00:00", "2026-01-05T00:00:00+02:00", "2026-13-05T00:00:00Z", "x"):
            with self.assertRaises(ex.TickError, msg=bad):
                ex.parse_ts_ms(bad)


class Aggregation(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.t = synth()

    def run_import(self, price, files=None, out=None, final=False):
        files = files or [write(self.d, "a.csv", self.t)]
        return ex.import_files(files, symbol="XAUUSD", price=price, out_dir=out or os.path.join(self.d, "o"), final=final)

    def test_matches_reference_for_every_convention_and_tf(self):
        for price in ex.CONVENTIONS:
            out = os.path.join(self.d, "o_" + price)
            self.run_import(price, out=out, final=False)
            for tf in (300, 900):
                got = [(r["t"], r["o"], r["h"], r["l"], r["c"]) for r in ex.load_candles(out, tf)]
                want = reference(self.t, tf, price, False)
                self.assertEqual(len(got), len(want))
                for g, w in zip(got, want):
                    for x, y in zip(g, w):
                        self.assertAlmostEqual(x, y, places=9)

    def test_forming_bar_not_emitted_until_final(self):
        a = len(ex.load_candles(self._imp(False), 300))
        b = len(ex.load_candles(self._imp(True, "f"), 300))
        self.assertEqual(b, a + 1)

    def _imp(self, final, name="n"):
        out = os.path.join(self.d, name)
        self.run_import("bid", out=out, final=final)
        return out

    def test_m15_is_consistent_with_m5(self):
        out = self._imp(True)
        m5 = {r["t"]: r for r in ex.load_candles(out, 300)}
        for r in ex.load_candles(out, 900):
            parts = [m5[t] for t in (r["t"], r["t"] + 300, r["t"] + 600) if t in m5]
            self.assertEqual(r["h"], max(p["h"] for p in parts))
            self.assertEqual(r["l"], min(p["l"] for p in parts))
            self.assertEqual(r["ticks"], sum(p["ticks"] for p in parts))

    def test_bid_ask_and_spread_retained(self):
        out = self._imp(True)
        r = ex.load_candles(out, 300)[0]
        self.assertGreater(r["ask_ohlc"][0], r["bid_ohlc"][0])
        self.assertTrue(0 < r["spread_min"] <= r["spread_mean"] <= r["spread_max"])

    def test_no_gap_filling(self):
        ticks = [(BASE + 1000, 100.0, 100.2), (BASE + 3_000_000, 101.0, 101.2), (BASE + 3_000_500, 101.1, 101.3)]
        p = write(self.d, "g.csv", ticks)
        out = os.path.join(self.d, "gap")
        ex.import_files([p], symbol="XAUUSD", price="bid", out_dir=out, final=True)
        ts = [r["t"] for r in ex.load_candles(out, 300)]
        self.assertEqual(len(ts), 2)

    def test_convention_must_be_explicit(self):
        for bad in (None, "", "last"):
            with self.assertRaises(ex.TickError):
                ex.import_files([write(self.d, "z.csv", self.t)], symbol="XAUUSD", price=bad, out_dir=os.path.join(self.d, "e"))
        with self.assertRaises(ex.TickError):
            ex.to_candles([], "weird")
        self.assertNotEqual(ex.provider_id("bid"), ex.provider_id("mid"))


class Validation(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def test_bad_ticks_counted_not_repaired(self):
        p = os.path.join(self.d, "b.csv")
        with open(p, "w") as f:
            f.write(HEAD)
            f.write(row(BASE + 1, 100, 100.2))
            f.write(row(BASE + 2, 100, 99.0))            # crossed
            f.write(row(BASE + 3, 0, 1))                  # non positive
            f.write('"Exness","XAUUSD","%s",abc,1\n' % iso(BASE + 4))   # non numeric
            f.write(row(BASE, 100, 100.2))                # earlier than the last accepted tick
        with self.assertRaises(ex.TickError):
            ex.import_files([p], symbol="XAUUSD", price="bid", out_dir=os.path.join(self.d, "o"))
        # remove the backwards row: counters
        with open(p, "w") as f:
            f.write(HEAD + row(BASE + 1, 100, 100.2) + row(BASE + 1, 100, 100.2) + row(BASE + 2, 100, 99.0) + row(BASE + 3, 0, 1)
                    + '"Exness","XAUUSD","%s",abc,1\n' % iso(BASE + 4) + row(BASE + 5, 100.1, 100.3))
        m = ex.import_files([p], symbol="XAUUSD", price="bid", out_dir=os.path.join(self.d, "o2"))
        q = m["quality"]
        self.assertEqual((q["ticks"], q["duplicates"], q["bad_crossed"], q["bad_non_positive"], q["bad_non_numeric"]), (2, 1, 1, 1, 1))

    def test_other_symbol_and_missing_columns_fail(self):
        p = write(self.d, "s.csv", [(BASE + 1, 1, 2)])
        with self.assertRaises(ex.TickError):
            ex.import_files([p], symbol="US30", price="bid", out_dir=os.path.join(self.d, "x"))
        q = os.path.join(self.d, "m.csv")
        open(q, "w").write("a,b\n1,2\n")
        with self.assertRaises(ex.TickError):
            ex.import_files([q], symbol="XAUUSD", price="bid", out_dir=os.path.join(self.d, "y"))

    def test_local_time_text_fails(self):
        p = os.path.join(self.d, "l.csv")
        open(p, "w").write(HEAD + '"Exness","XAUUSD","2026-01-05 00:00:01",1,2\n')
        with self.assertRaises(ex.TickError):
            ex.import_files([p], symbol="XAUUSD", price="bid", out_dir=os.path.join(self.d, "z"))


class ResumeAndProvenance(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.t = synth(800)

    def test_split_files_equal_single_file(self):
        half = len(self.t) // 2
        a, b = write(self.d, "m1.csv", self.t[:half]), write(self.d, "m2.csv", self.t[half:])
        whole = write(self.d, "w.csv", self.t)
        o1, o2 = os.path.join(self.d, "split"), os.path.join(self.d, "whole")
        ex.import_files([a, b], symbol="XAUUSD", price="mid", out_dir=o1, final=True)
        ex.import_files([whole], symbol="XAUUSD", price="mid", out_dir=o2, final=True)
        for tf in (300, 900):
            self.assertEqual(ex.load_candles(o1, tf), ex.load_candles(o2, tf))

    def test_resume_after_partial_run(self):
        half = len(self.t) // 2
        a, b = write(self.d, "m1.csv", self.t[:half]), write(self.d, "m2.csv", self.t[half:])
        o = os.path.join(self.d, "r")
        ex.import_files([a], symbol="XAUUSD", price="bid", out_dir=o)          # interrupted after the first file
        m = ex.import_files([a, b], symbol="XAUUSD", price="bid", out_dir=o, final=True)
        o2 = os.path.join(self.d, "full")
        ex.import_files([a, b], symbol="XAUUSD", price="bid", out_dir=o2, final=True)
        self.assertEqual(ex.load_candles(o, 300), ex.load_candles(o2, 300))
        self.assertEqual(len(m["files"]), 2)

    def test_changed_source_refused_and_manifest_hashed(self):
        a = write(self.d, "m1.csv", self.t[:100])
        o = os.path.join(self.d, "o")
        m = ex.import_files([a], symbol="XAUUSD", price="bid", out_dir=o)
        self.assertEqual(m["files"][0]["sha256"], ex.sha256_file(a))
        self.assertEqual(m["provider"], "EXNESS_TICKS_BID")
        self.assertEqual(m["timezone"], "UTC")
        with open(a, "a") as f:
            f.write(row(self.t[99][0] + 1, 1, 2))
        with self.assertRaises(ex.TickError):
            ex.import_files([a], symbol="XAUUSD", price="bid", out_dir=o)

    def test_different_parameters_need_new_directory(self):
        a = write(self.d, "m1.csv", self.t[:100])
        o = os.path.join(self.d, "o")
        ex.import_files([a], symbol="XAUUSD", price="bid", out_dir=o)
        with self.assertRaises(ex.TickError):
            ex.import_files([a], symbol="XAUUSD", price="ask", out_dir=o)

    def test_zip_with_two_members_streams(self):
        z = os.path.join(self.d, "Exness_XAUUSD_2026_01.zip")
        with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("part1.csv", HEAD + "".join(row(*x) for x in self.t[:300]))
            zf.writestr("part2.csv", HEAD + "".join(row(*x) for x in self.t[300:]))
        o = os.path.join(self.d, "z")
        m = ex.import_files([z], symbol="XAUUSD", price="bid", out_dir=o, final=False)
        self.assertEqual(m["files"][0]["members"], ["part1.csv", "part2.csv"])
        want = reference(self.t, 300, "bid", False)
        self.assertEqual(len(ex.load_candles(o, 300)), len(want))


class DatasetBridge(unittest.TestCase):
    def test_round_trip_through_dataset_store_and_unfinalised_refused(self):
        from quorum.d1 import SqliteD1
        from quorum.data_import import DatasetStore
        d = tempfile.mkdtemp()
        p = write(d, "a.csv", synth(400))
        o = os.path.join(d, "o")
        ex.import_files([p], symbol="XAUUSD", price="bid", out_dir=o)
        with self.assertRaises(ex.TickError):
            ex.dataset_args(o, 300)
        ex.import_files([p], symbol="XAUUSD", price="bid", out_dir=o, final=True)
        args = ex.dataset_args(o, 300)
        self.assertEqual(args["provider"], "EXNESS_TICKS_BID")
        store = DatasetStore(SqliteD1())
        res = store.put(now=1, by="test", **args)
        self.assertTrue(res["complete"])
        cs, meta = store.load(res["dataset_id"])
        self.assertEqual(len(cs), len(args["candles"]))
        self.assertEqual(meta["provider"], "EXNESS_TICKS_BID")


if __name__ == "__main__":
    unittest.main()
