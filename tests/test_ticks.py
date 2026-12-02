import os
import tempfile
import unittest
import zipfile

from quorum import ticks

HEADER = '"Exness","Symbol","Timestamp","Bid","Ask"\n'
ROWS = [
    '"Exness","XAUUSD","2026-01-05T00:00:01.100Z",2000.0,2000.4\n',
    '"Exness","XAUUSD","2026-01-05T00:02:00.000Z",2001.5,2001.9\n',
    '"Exness","XAUUSD","2026-01-05T00:04:59.900Z",1999.0,1999.4\n',
    '"Exness","XAUUSD","2026-01-05T00:05:00.000Z",2003.0,2003.4\n',   # starts the next bar
    '"Exness","XAUUSD","2026-01-05T00:06:00.000Z",2004.0,2004.4\n',   # forming bar, must not be emitted
]


def write(text, name="t.csv"):
    d = tempfile.mkdtemp()
    p = os.path.join(d, name)
    with open(p, "w", newline="") as f:
        f.write(text)
    return p


class TickTests(unittest.TestCase):
    def test_bid_bars_exclude_the_forming_bar(self):
        c = ticks.candles_from_ticks(ticks.read_ticks(write(HEADER + "".join(ROWS))), 300)
        self.assertEqual(c, [[1767571200, 2000.0, 2001.5, 1999.0, 1999.0]])

    def test_mid_price_and_zip_and_column_order(self):
        body = "Timestamp,Ask,Bid\n" + "".join("%s,%s,%s\n" % (r.split(",")[2].strip('"'), r.split(",")[4].strip(), r.split(",")[3]) for r in ROWS)
        d = tempfile.mkdtemp()
        z = os.path.join(d, "x.zip")
        with zipfile.ZipFile(z, "w") as zf:
            zf.writestr("ticks.csv", body)
        c = ticks.candles_from_ticks(ticks.read_ticks(z), 300, "mid")
        self.assertAlmostEqual(c[0][1], 2000.2)

    def test_utc_offset_shifts_epochs(self):
        a = list(ticks.read_ticks(write(HEADER + ROWS[0])))[0][0]
        b = list(ticks.read_ticks(write(HEADER + ROWS[0]), utc_offset_hours=2))[0][0]
        self.assertEqual(a - b, 7200)

    def test_bad_ticks_skipped_and_disorder_rejected(self):
        bad = HEADER + '"E","X","2026-01-05T00:00:01Z",2000,1999\n' + ROWS[0]
        self.assertEqual(len(list(ticks.read_ticks(write(bad)))), 1)
        with self.assertRaises(ValueError):
            ticks.candles_from_ticks([(10, 1, 1), (5, 1, 1)], 300)

    def test_missing_columns_fail_loudly(self):
        with self.assertRaises(ValueError):
            list(ticks.read_ticks(write("a,b\n1,2\n")))

    def test_compare_reports_difference(self):
        r = ticks.compare([[0, 1, 1, 1, 100.0], [300, 1, 1, 1, 101.0]], [[0, 1, 1, 1, 99.0], [300, 1, 1, 1, 101.0]])
        self.assertEqual(r["matched"], 2)
        self.assertAlmostEqual(r["mean_diff"], 0.5)


if __name__ == "__main__":
    unittest.main()
