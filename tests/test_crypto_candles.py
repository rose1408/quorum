import unittest

from quorum import crypto_candles as cc

T = 1_700_000_100        # divisible by 300


class Coinbase(unittest.TestCase):
    def rows(self):
        return [[T + 600, 99, 103, 100, 102, 1.5], [T + 300, 98, 102, 99, 100, 2.0], [T, 97, 101, 98, 99, 3.0]]

    def test_order_and_field_mapping(self):
        c, rep = cc.parse_coinbase(self.rows(), 300, T + 100_000)
        self.assertEqual([x.ts for x in c], [T, T + 300, T + 600])
        self.assertEqual((c[0].open, c[0].high, c[0].low, c[0].close), (98, 101, 97, 99))
        self.assertEqual((rep["provider"], rep["symbol"], rep["quote"]), ("COINBASE", "BTC-USD", "USD"))

    def test_forming_bar_dropped_and_duplicates_counted(self):
        c, rep = cc.parse_coinbase(self.rows() + [self.rows()[0]], 300, T + 650)
        self.assertEqual([x.ts for x in c], [T, T + 300])
        self.assertEqual((rep["duplicates"], rep["dropped_forming"]), (1, 1))

    def test_bad_rows_fail(self):
        with self.assertRaises(cc.CandleError):
            cc.parse_coinbase([[T + 1, 1, 2, 1, 2, 1]], 300, T + 9999)
        with self.assertRaises(cc.CandleError):
            cc.parse_coinbase([[T, 100, 90, 95, 96, 1]], 300, T + 9999)       # high below low


class Binance(unittest.TestCase):
    def test_klines(self):
        rows = [[T * 1000, "100", "103", "99", "102", "5", T * 1000 + 299999, "0", 1, "0", "0", "0"],
                [(T + 300) * 1000, "102", "104", "101", "103", "4", (T + 300) * 1000 + 299999, "0", 1, "0", "0", "0"]]
        c, rep = cc.parse_binance(rows, 300, T + 301)
        self.assertEqual(len(c), 1)
        self.assertEqual((rep["provider"], rep["symbol"], rep["quote"]), ("BINANCE", "BTCUSDT", "USDT"))

    def test_usd_and_usdt_never_combine(self):
        _, a = cc.parse_coinbase([[T, 97, 101, 98, 99, 3.0]], 300, T + 999)
        _, b = cc.parse_binance([[T * 1000, "98", "101", "97", "99", "3", 0]], 300, T + 999)
        with self.assertRaises(cc.CandleError):
            cc.assert_same_instrument(a, b)
        cc.assert_same_instrument(a, a)


class Planning(unittest.TestCase):
    def test_requests_are_bounded_and_contiguous(self):
        p = cc.plan_coinbase(T, T + 300 * 650, 300)
        self.assertEqual(len(p), 3)
        self.assertTrue(all(x["end"] - x["start"] <= 300 * 300 for x in p))
        self.assertEqual(p[0]["end"], p[1]["start"])
        q = cc.plan_binance(T, T + 300 * 2500, 300)
        self.assertEqual([x["limit"] for x in q], [1000, 1000, 1000])
        self.assertEqual(q[0]["interval"], "5m")


if __name__ == "__main__":
    unittest.main()
