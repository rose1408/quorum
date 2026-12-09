import unittest
from types import SimpleNamespace as N
from quorum.aggregate import aggregate, crosscheck

B = 1_796_000_100 - 1_796_000_100 % 900     # an aligned M15 boundary


def bar(ts, o, h, l, c, v=None):
    return N(ts=ts, open=o, high=h, low=l, close=c, volume=v)


class AggregateTests(unittest.TestCase):
    def test_base_is_aligned(self):
        self.assertEqual(B % 900, 0)

    def test_complete_bucket_ohlc_and_provenance(self):
        src = [bar(B, 10, 12, 9, 11, 1), bar(B + 300, 11, 15, 10, 14, 2), bar(B + 600, 14, 14.5, 8, 9, 3)]
        out, rep = aggregate(src)
        self.assertEqual(len(out), 1)
        b = out[0]
        self.assertEqual((b.ts, b.open, b.high, b.low, b.close, b.volume), (B, 10, 15, 8, 9, 6))
        self.assertEqual(rep["interpolated"], 0)
        self.assertEqual(rep["incomplete_buckets"], 0)

    def test_missing_constituent_drops_bucket_never_fills(self):
        src = [bar(B, 1, 2, 1, 2), bar(B + 600, 2, 3, 2, 3)]               # middle bar missing
        out, rep = aggregate(src)
        self.assertEqual(out, [])
        self.assertEqual(rep["incomplete"][0]["have"], [0, 2])

    def test_partial_edges_dropped(self):
        src = [bar(B + 300, 1, 2, 1, 2), bar(B + 600, 2, 3, 2, 3)] + [bar(B + 900 + i * 300, 5, 6, 4, 5) for i in range(3)]
        out, rep = aggregate(src)
        self.assertEqual([x.ts for x in out], [B + 900])
        self.assertEqual(rep["incomplete_buckets"], 1)

    def test_off_grid_and_duplicates_are_counted_not_used(self):
        src = [bar(B, 1, 2, 1, 2), bar(B + 300, 2, 3, 2, 3), bar(B + 600, 3, 4, 3, 4), bar(B + 600, 9, 9, 9, 9), bar(B + 650, 1, 1, 1, 1)]
        out, rep = aggregate(src)
        self.assertEqual(len(out), 1)
        self.assertEqual((rep["off_grid_source_bars"], rep["duplicate_source_bars"]), (1, 1))
        self.assertEqual(out[0].close, 4)          # the first occurrence wins; the duplicate cannot change history

    def test_deterministic_and_volume_none_when_any_missing(self):
        src = [bar(B, 1, 2, 1, 2, 5), bar(B + 300, 2, 3, 2, 3, None), bar(B + 600, 3, 4, 3, 4, 1)]
        a, ra = aggregate(src)
        b, rb = aggregate(list(src))
        self.assertEqual(ra["digest"], rb["digest"])
        self.assertIsNone(a[0].volume)

    def test_bad_timeframes_rejected(self):
        with self.assertRaises(ValueError):
            aggregate([], 300, 400)
        with self.assertRaises(ValueError):
            aggregate([], 300, 300)

    def test_crosscheck_reports_identical_and_mismatch(self):
        d = [bar(B, 1, 2, 1, 2), bar(B + 900, 2, 3, 2, 3)]
        n = [bar(B, 1, 2, 1, 2), bar(B + 900, 2, 3.5, 2, 3), bar(B + 1800, 1, 1, 1, 1)]
        r = crosscheck(d, n)
        self.assertEqual((r["compared"], r["identical"], r["mismatched"], r["native_without_derived"]), (2, 1, 1, 1))
        self.assertEqual(r["examples"][0]["fields"], ["high"])


if __name__ == "__main__":
    unittest.main()
