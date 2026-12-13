import csv, datetime as dt, io, unittest
from types import SimpleNamespace as C

from quorum.d1 import SqliteD1
from quorum.data_import import (DatasetStore, ImportError_, MIN_PARITY_TRADES, dataset_id, parity_report, parse_candles_csv,
                                parse_tv_trades)
from quorum.pine import run_pine
from tests.test_pine_mtf import walk


def to_csv(cs, fmt="epoch", drop=()):
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["time", "open", "high", "low", "close", "volume"])
    for i, c in enumerate(cs):
        if i in drop:
            continue
        t = c.ts if fmt == "epoch" else dt.datetime.fromtimestamp(c.ts, dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        w.writerow([t, c.open, c.high, c.low, c.close, 0])
    return out.getvalue()


class CandleImport(unittest.TestCase):
    def test_roundtrip_hash_and_clean_report(self):
        cs = walk(2)
        got, rep = parse_candles_csv(to_csv(cs), tf=300)
        self.assertEqual(rep["verdict"], "CLEAN")
        self.assertEqual(dataset_id("X", "P", 300, got), dataset_id("X", "P", 300, cs))
        self.assertNotEqual(dataset_id("Y", "P", 300, got), dataset_id("X", "P", 300, got))

    def test_gaps_duplicates_and_bad_rows_are_reported_not_hidden(self):
        cs = walk(1)
        text = to_csv(cs, drop={10, 11, 12})
        text += "1788739800,1,1,1,1,0\n"                      # exact duplicate? (different values -> conflict) handled below
        with self.assertRaises(ImportError_):
            parse_candles_csv(text, tf=300)
        good = to_csv(cs, drop={10, 11, 12}) + to_csv(cs[:1]).split("\n", 1)[1]  # exact duplicate of the first bar
        got, rep = parse_candles_csv(good + "abc,1,2,3,4,0\n" + f"{cs[5].ts + 7},1,1,1,1,0\n", tf=300)
        self.assertEqual((rep["gap_count"], rep["missing_bars_unclassified"], rep["exact_duplicates_dropped"]), (1, 3, 1))
        self.assertEqual(rep["rejected"], {"unparseable_row": 1, "not_on_timeframe_grid": 1})
        self.assertEqual(rep["verdict"], "USABLE_WITH_WARNINGS")

    def test_inconsistent_ohlc_and_nonpositive_rejected(self):
        text = "time,open,high,low,close\n1800000000,10,9,8,9\n1800000300,0,1,0,1\n1800000600,10,11,9,10\n"
        got, rep = parse_candles_csv(text, tf=300)
        self.assertEqual(len(got), 1)
        self.assertEqual(rep["rejected"], {"inconsistent_ohlc": 1, "non_finite_or_non_positive": 1})

    def test_naive_times_use_the_stated_offset_and_iso_offsets_win(self):
        text = "time,open,high,low,close\n2026-01-01 08:00:00,1,1,1,1\n2026-01-01T08:05:00+08:00,1,1,1,1\n"
        got, _ = parse_candles_csv(text, tf=300, utc_offset_seconds=8 * 3600)
        self.assertEqual([c.ts for c in got], [1767225600, 1767225900])

    def test_header_and_size_guards(self):
        for bad in ("", "a,b\n1,2\n", "time,open,high,low,close\x00\n"):
            with self.assertRaises(ImportError_):
                parse_candles_csv(bad, tf=300)


class DatasetStoreTests(unittest.TestCase):
    def setUp(self):
        self.d1 = SqliteD1()
        self.addCleanup(self.d1.close)

    def test_chunked_storage_is_resumable_idempotent_and_verified(self):
        cs = walk(5)
        store = DatasetStore(self.d1)
        kw = dict(symbol="US30", provider="P", tf=300, candles=cs, report={"raw_sha256": "r"}, source="t", now=1, by="o")
        a = store.put(max_chunks=2, **kw)
        self.assertEqual((a["written_chunks"], a["complete"]), (2, False))
        with self.assertRaises(ImportError_):
            store.load(a["dataset_id"])  # header row absent until complete
        b = store.put(max_chunks=10, **kw)
        self.assertTrue(b["complete"])
        self.assertEqual(store.put(**kw)["written_chunks"], 0)  # idempotent
        got, meta = store.load(a["dataset_id"])
        self.assertEqual([c.close for c in got], [c.close for c in cs])
        self.assertEqual(meta["chunks"], 5)

    def test_tampering_is_detected_and_rows_are_immutable(self):
        cs = walk(2)
        store = DatasetStore(self.d1)
        did = store.put(symbol="X", provider="P", tf=300, candles=cs, report={}, source="t", now=1, by="o")["dataset_id"]
        with self.assertRaises(Exception):
            self.d1.query("UPDATE lab_dataset_chunks SET n=1")
        self.d1.query("DROP TRIGGER lab_chunks_no_update")  # simulate a privileged tamper
        self.d1.query("UPDATE lab_dataset_chunks SET payload=payload||'x' WHERE chunk_no=0")
        with self.assertRaises(Exception):
            store.load(did)


SRC = '''//@version=5
strategy("cross", overlay=true, process_orders_on_close=true)
f = ta.sma(close, 5)
s = ta.sma(close, 20)
if ta.crossover(f, s) and strategy.position_size == 0
    strategy.entry("L", strategy.long)
if ta.crossunder(f, s) and strategy.position_size > 0
    strategy.close("L")
'''


def fake_tv_export(trades, offset=0):
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Trade #", "Type", "Date/Time", "Signal", "Price USD"])
    fmt = lambda t: dt.datetime.fromtimestamp(t + offset, dt.timezone.utc).strftime("%Y-%m-%d %H:%M")  # noqa: E731
    for n, t in enumerate(trades, 1):
        w.writerow([n, f"Exit {t['side']}", fmt(t["exit_ts"]), "x", t["exit_price"]])
        w.writerow([n, f"Entry {t['side']}", fmt(t["entry_ts"]), "x", t["entry_price"]])
    return out.getvalue()


class TradingViewParity(unittest.TestCase):
    """The 'export' here is generated from the interpreter itself, so these tests prove the plumbing (parsing, time zones,
    status rules) and nothing about TradingView. Real parity needs a real export; see docs."""

    def setUp(self):
        self.cs = walk(60, seed=11)
        self.res = run_pine(SRC, self.cs, 300)
        self.assertGreater(len(self.res.trades), MIN_PARITY_TRADES)

    def report(self, trades_csv, **kw):
        tv, rep = parse_tv_trades(trades_csv, utc_offset_seconds=kw.pop("offset", 0))
        return parity_report(source=SRC, candles=self.cs, tf=300, tv_trades=tv, tv_report=rep, dataset="d", **kw)

    def test_matching_export_is_verified_only_with_enough_trades(self):
        r = self.report(fake_tv_export(self.res.trades), price_tol=1e-6)
        self.assertEqual(r["status"], "EXTERNALLY_VERIFIED")
        few = self.report(fake_tv_export(self.res.trades[:5]))
        self.assertEqual(few["status"], "MATCH_BUT_TOO_FEW_TRADES")

    def test_timezone_offset_is_applied(self):
        off = 8 * 3600
        self.assertEqual(self.report(fake_tv_export(self.res.trades, off), offset=off)["status"], "EXTERNALLY_VERIFIED")
        self.assertEqual(self.report(fake_tv_export(self.res.trades, off), offset=0)["status"], "MISMATCH")

    def test_any_difference_is_a_mismatch(self):
        t = [dict(x) for x in self.res.trades]
        t[3]["exit_price"] += 0.5
        r = self.report(fake_tv_export(t), price_tol=1e-6)
        self.assertEqual(r["status"], "MISMATCH")
        self.assertIn("trade 4 exit_price", r["differences"][0])

    def test_no_export_never_reports_parity(self):
        r = parity_report(source=SRC, candles=self.cs, tf=300, tv_trades=[], tv_report={"export_sha256": ""}, dataset="d")
        self.assertEqual(r["status"], "NO_EXTERNAL_DATA")

    def test_bad_exports_rejected(self):
        for bad in ("a,b\n1,2\n", "Trade #,Type,Date/Time,Price\n1,Entry sideways,2026-01-01 00:00,1\n", ""):
            with self.assertRaises(ImportError_):
                parse_tv_trades(bad, utc_offset_seconds=0)


if __name__ == "__main__":
    unittest.main()


class ChunkSupersession(unittest.TestCase):
    """A corrupted stored chunk is recovered append-only: the original row stays, a supersession row (checksums, offset) is
    added, the dataset id is unchanged, and the content-hash check still gates the load."""
    def setUp(self):
        import base64, hashlib, json, zlib
        self.hashlib, self.b64, self.zlib, self.json = hashlib, base64, zlib, json
        self.b = SqliteD1()
        self.store = DatasetStore(self.b)
        self.cs = walk(3)
        self.did = self.store.put(symbol="X", provider="P", tf=300, candles=self.cs, report={"raw_sha256": "r"}, source="t",
                                  now=1, by="t")["dataset_id"]
        self.good = self.b.query("SELECT payload FROM lab_dataset_chunks WHERE dataset_id=? AND chunk_no=0", [self.did])[0]["payload"]

    def corrupt(self):
        # emulate production: raw INSERT of a damaged copy under the same key is impossible (immutable); build the dataset
        # with a damaged chunk by editing the in-memory test DB through its connection with triggers dropped (test only)
        self.b.db.execute("DROP TRIGGER lab_chunks_no_update")
        bad = self.good[:20] + ("3" if self.good[20] != "3" else "9") + self.good[21:]
        self.b.db.execute("UPDATE lab_dataset_chunks SET payload=? WHERE dataset_id=? AND chunk_no=0", (bad, self.did))
        return bad

    def supersede(self, payload, rev=1):
        sha = lambda x: self.hashlib.sha256(x.encode()).hexdigest()
        self.b.query("INSERT INTO lab_dataset_chunk_recoveries VALUES (?,?,?,?,?,?,?,?,?,?)",
                     [self.did, 0, rev, payload, sha(payload), sha(self.corrupt_payload), len(self.corrupt_payload), "{}", 2, "t"])

    def test_corrupt_chunk_fails_closed_then_loads_through_supersession(self):
        self.corrupt_payload = self.corrupt()
        with self.assertRaises(Exception):
            self.store.load(self.did)
        self.supersede(self.good)
        out, meta = self.store.load(self.did)
        self.assertEqual(len(out), len(self.cs))
        self.assertEqual(meta["superseded_chunks"], [0])
        self.assertEqual(self.b.query("SELECT payload FROM lab_dataset_chunks WHERE dataset_id=? AND chunk_no=0", [self.did])[0]["payload"],
                         self.corrupt_payload)            # original evidence untouched

    def test_wrong_or_tampered_supersession_cannot_load(self):
        self.corrupt_payload = self.corrupt()
        other = self.b64.b64encode(self.zlib.compress(self.json.dumps([[1, 1, 1, 1, 1]]).encode())).decode()
        self.supersede(other)                                # valid zlib, wrong content: dataset id check refuses
        with self.assertRaises(ImportError_):
            self.store.load(self.did)

    def test_supersession_rows_are_append_only(self):
        self.corrupt_payload = self.corrupt()
        self.supersede(self.good)
        with self.assertRaises(Exception):
            self.b.query("UPDATE lab_dataset_chunk_recoveries SET payload='x'")
        with self.assertRaises(Exception):
            self.b.query("DELETE FROM lab_dataset_chunk_recoveries")
        with self.assertRaises(Exception):
            self.supersede(self.good)                         # same revision cannot be written twice

    def test_intact_dataset_unaffected(self):
        out, meta = self.store.load(self.did)
        self.assertEqual(meta["superseded_chunks"], [])
        self.assertEqual(dataset_id("X", "P", 300, out), self.did)

    def test_faulty_attempt_is_superseded_by_a_later_revision_not_edited(self):
        self.corrupt_payload = self.corrupt()
        sha = lambda v: self.hashlib.sha256(v.encode()).hexdigest()
        # revision 1 is a faulty record: payload does not match its own checksum -> ignored, never trusted
        self.b.query("INSERT INTO lab_dataset_chunk_recoveries VALUES (?,?,?,?,?,?,?,?,?,?)",
                     [self.did, 0, 1, self.corrupt_payload, sha(self.good), sha(self.corrupt_payload), 1, "{}", 2, "t"])
        with self.assertRaises(Exception):
            self.store.load(self.did)
        self.supersede(self.good, rev=2)
        out, meta = self.store.load(self.did)
        self.assertEqual(len(out), len(self.cs))
        self.assertEqual(self.b.query("SELECT COUNT(*) n FROM lab_dataset_chunk_recoveries")[0]["n"], 2)
