import base64
import hashlib
import json
import unittest

from quorum.data_import import DatasetStore
from quorum.lab_files import STALE_SECONDS, sweep_stale
from tests.test_lab_runner import make, Clock, T0

CH = 150000
NOW = T0 + 10_000_000


def candle_csv(n=1500, tf=300, start=1_767_571_200, bad=()):
    rows = ["time,open,high,low,close"]
    for i in range(n):
        t = start + i * tf
        px = 100 + (i % 7) * 0.1
        rows.append("%s,%.2f,%.2f,%.2f,%.2f" % (t, px, px + 0.5, px - 0.5, px + 0.1))
    for b in bad:
        rows.append(b)
    return ("\n".join(rows) + "\n").encode()


TRADES = ("Trade #,Type,Date/Time,Signal,Price USD\n" + "".join(
    "%d,Exit long,2026-01-05 %02d:30,x,101\n%d,Entry long,2026-01-05 %02d:00,x,100\n" % (i, i % 20, i, i % 20) for i in range(1, 6))).encode()


def worker_upload(d1, data, *, kind="CANDLES", symbol="XAUUSD", provider="MT5_EXPORT", tf=300, off=0, conv="bid", fixture=0,
                  declared_sha=None, created=NOW - 10, status="PENDING_VALIDATION", corrupt=False):
    """Insert exactly what the Worker leaves behind after start/chunk/finish."""
    fid = hashlib.sha256(data + provider.encode() + symbol.encode() + str(created).encode()).hexdigest()[:32]
    n = -(-len(data) // CH)
    d1.query("INSERT INTO lab_files(file_id,kind,filename,size_bytes,sha256,chunk_count,symbol,provider,timeframe_seconds,utc_offset_seconds,"
             "price_convention,meta_json,fixture,created_at,uploaded_by,status) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
             [fid, kind, "x.csv", len(data), declared_sha or hashlib.sha256(data).hexdigest(), n, symbol, provider,
              tf if kind == "CANDLES" else None, off, conv if kind == "CANDLES" else None, "{}", fixture, created, "owner", status])
    for i in range(n):
        part = data[i * CH:(i + 1) * CH]
        sha = hashlib.sha256(part).hexdigest()
        stored = base64.b64encode(b"x" * 10).decode() if (corrupt and i == 0) else base64.b64encode(part).decode()
        d1.query("INSERT INTO lab_file_chunks VALUES (?,?,?,?,?)", [fid, i, len(part), sha, stored])
    return fid


def run_all(r):
    r.tick()
    out = []
    while True:
        s = r.run_one()
        if s is None:
            return out
        out.append(s)


def status(d1, fid):
    return d1.query("SELECT status,reason,dataset_id FROM lab_files WHERE file_id=?", [fid])[0]


class Imports(unittest.TestCase):
    def test_candle_file_becomes_immutable_dataset_with_qualification(self):
        d1, clk, r = make()
        fid = worker_upload(d1, candle_csv())
        run_all(r)
        s = status(d1, fid)
        self.assertEqual(s["status"], "IMPORTED")
        cs, meta = DatasetStore(d1).load(s["dataset_id"])
        self.assertEqual(len(cs), 1500)
        self.assertEqual(meta["provider"], "MT5_EXPORT_BID")
        rep = json.loads(meta["quality_json"])
        self.assertEqual(rep["declared_utc_offset_seconds"], 0)
        self.assertEqual(rep["price_convention"], "bid")
        self.assertIn(rep["qualification"]["verdict"], ("QUALIFIED", "NOT_QUALIFIED", "QUALIFIED_TAIL_ONLY"))
        self.assertEqual(meta["raw_sha256"], hashlib.sha256(candle_csv()).hexdigest())
        self.assertEqual(d1.query("SELECT COUNT(*) n FROM lab_file_chunks")[0]["n"], 0)       # transport freed
        self.assertTrue(d1.query("SELECT * FROM lab_quality_reports WHERE dataset_key=?", ["dataset:" + s["dataset_id"]]))

    def test_unexplained_gap_is_not_qualified_not_hidden(self):
        d1, clk, r = make()
        data = candle_csv(1200) + candle_csv(50, start=1_767_571_200 + 1300 * 300)[len(b"time,open,high,low,close\n"):]
        fid = worker_upload(d1, data)
        run_all(r)
        rep = json.loads(d1.query("SELECT quality_json FROM lab_datasets")[0]["quality_json"])
        self.assertEqual(rep["qualification"]["verdict"], "QUALIFIED_TAIL_ONLY" if rep["qualification"]["qualified_bars"] >= 1000 else "NOT_QUALIFIED")
        self.assertEqual(rep["qualification"]["classes"].get("UNEXPLAINED_MISSING"), 1)

    def test_price_conventions_never_share_a_dataset_id(self):
        d1, clk, r = make()
        a = worker_upload(d1, candle_csv(), conv="bid")
        b = worker_upload(d1, candle_csv(), conv="ask", created=NOW - 9)
        run_all(r)
        self.assertNotEqual(status(d1, a)["dataset_id"], status(d1, b)["dataset_id"])

    def test_fixture_is_labelled_and_never_a_real_target(self):
        d1, clk, r = make()
        fid = worker_upload(d1, candle_csv(), symbol="FIXTURE_GOLD", fixture=1)
        run_all(r)
        m = d1.query("SELECT symbol,provider FROM lab_datasets")[0]
        self.assertEqual((m["symbol"], m["provider"]), ("FIXTURE_GOLD", "FIXTURE_MT5_EXPORT_BID"))
        from quorum.lab_runner import TARGETS
        self.assertNotIn(m["symbol"], [t[0] for t in TARGETS])
        self.assertEqual(d1.query("SELECT COUNT(*) n FROM lab_outbox WHERE kind<>'DAILY_RESEARCH_REPORT'")[0]["n"], 0)

    def test_corrupt_piece_and_wrong_declared_hash_are_rejected_and_kept(self):
        d1, clk, r = make()
        a = worker_upload(d1, candle_csv(), corrupt=True)
        b = worker_upload(d1, candle_csv(), declared_sha="0" * 64, created=NOW - 8)
        run_all(r)
        for f in (a, b):
            self.assertEqual(status(d1, f)["status"], "REJECTED")
        self.assertGreater(d1.query("SELECT COUNT(*) n FROM lab_file_chunks")[0]["n"], 0)
        DatasetStore(d1)
        self.assertEqual(d1.query("SELECT COUNT(*) n FROM lab_datasets")[0]["n"], 0)

    def test_unusable_content_is_rejected_with_a_reason(self):
        d1, clk, r = make()
        ids = [worker_upload(d1, b"a,b\n1,2\n", created=NOW - 7), worker_upload(d1, b"\xff\xfe\x00bad", created=NOW - 6),
               worker_upload(d1, candle_csv(5, tf=60, start=1_767_571_207), created=NOW - 5)]            # off the M5 grid: every row refused
        run_all(r)
        for f in ids:
            s = status(d1, f)
            self.assertEqual(s["status"], "REJECTED", s)
            self.assertTrue(s["reason"])

    def test_timezone_offset_is_applied_exactly(self):
        d1, clk, r = make()
        text = b"time,open,high,low,close\n" + b"\n".join(b"2026-01-05 %02d:%02d,1,2,0.5,1.5" % (m // 60, m % 60) for m in range(0, 1500, 5)) + b"\n"
        fid = worker_upload(d1, text, off=7200)
        run_all(r)
        cs, _ = DatasetStore(d1).load(status(d1, fid)["dataset_id"])
        self.assertEqual(cs[0].ts, 1_767_571_200 - 7200)

    def test_trade_list_is_stored_immutably(self):
        d1, clk, r = make()
        fid = worker_upload(d1, TRADES, kind="TRADES")
        run_all(r)
        self.assertEqual(status(d1, fid)["status"], "IMPORTED")
        row = d1.query("SELECT trade_count,sha256 FROM lab_trade_lists")[0]
        self.assertEqual((row["trade_count"], row["sha256"]), (5, hashlib.sha256(TRADES).hexdigest()))
        with self.assertRaises(Exception):
            d1.query("UPDATE lab_trade_lists SET trade_count=1")

    def test_import_is_idempotent_and_survives_reprocessing(self):
        d1, clk, r = make()
        fid = worker_upload(d1, candle_csv())
        run_all(r)
        clk.t += 3600
        run_all(r)
        self.assertEqual(d1.query("SELECT COUNT(*) n FROM lab_datasets")[0]["n"], 1)
        self.assertEqual(status(d1, fid)["status"], "IMPORTED")


class Sweep(unittest.TestCase):
    def test_stale_uploads_are_aborted_and_free_their_pieces(self):
        d1, clk, r = make()
        old = worker_upload(d1, candle_csv(), status="UPLOADING", created=NOW - STALE_SECONDS - 5)
        fresh = worker_upload(d1, candle_csv(), status="UPLOADING", created=NOW - 60, provider="OTHER_FEED")
        self.assertEqual(sweep_stale(d1, None, NOW), 1)
        self.assertEqual(status(d1, old)["status"], "ABORTED")
        self.assertEqual(status(d1, fresh)["status"], "UPLOADING")
        self.assertEqual(d1.query("SELECT COUNT(*) n FROM lab_file_chunks WHERE file_id=?", [old])[0]["n"], 0)


if __name__ == "__main__":
    unittest.main()
