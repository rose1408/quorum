import unittest
from quorum.d1 import SqliteD1
from quorum import lab_runner as lr


def seed(d, n, start=0, step=300, sym="XAUUSD"):
    d.query("CREATE TABLE IF NOT EXISTS quorum_candles(symbol TEXT,provider TEXT,timeframe_seconds INTEGER,epoch INTEGER,open REAL,high REAL,low REAL,close REAL,volume REAL,collected_at INTEGER DEFAULT 0,PRIMARY KEY(symbol,provider,timeframe_seconds,epoch))")
    for i in range(n):
        d.query("INSERT OR IGNORE INTO quorum_candles(symbol,provider,timeframe_seconds,epoch,open,high,low,close) VALUES (?,?,?,?,100,101,99,100.5)", [sym, "P", 300, start + i * step])


def full(d, limit):
    return [r["epoch"] for r in d.query("SELECT epoch FROM (SELECT epoch FROM quorum_candles WHERE symbol='XAUUSD' AND provider='P' AND timeframe_seconds=300 ORDER BY epoch DESC LIMIT ?) ORDER BY epoch", [limit])]


class CandleCacheTests(unittest.TestCase):
    def test_incremental_result_equals_full_read_and_reads_far_fewer_rows(self):
        d = SqliteD1()
        seed(d, 3000)
        t = [1000.0]
        clock = lambda: t[0]
        d.reads = 0
        first = lr.load_candles(d, "XAUUSD", "P", 300, 2500, clock=clock)
        cold = d.reads
        self.assertEqual([c.ts for c in first], full(d, 2500))
        warm_total = 0
        for k in range(1, 6):
            seed(d, 12, start=3000 * 300 + (k - 1) * 12 * 300)
            t[0] += 3600
            d.reads = 0
            got = lr.load_candles(d, "XAUUSD", "P", 300, 2500, clock=clock)
            warm_total += d.reads
            self.assertEqual([c.ts for c in got], full(d, 2500))      # identical to a fresh full read, window slides
        self.assertEqual(warm_total, 5 * (12 + lr.CANDLE_TAIL_OVERLAP))   # only new bars plus the small tail overlap were read
        self.assertEqual(cold, 2500)
        print(f"\nrows read: 6 full reads = {6 * 2500}; cached = {cold + warm_total}")

    def test_full_rebuild_after_the_reload_bound_picks_up_a_repaired_historical_bar(self):
        d = SqliteD1()
        seed(d, 100)
        t = [0.0]
        clock = lambda: t[0]
        lr.load_candles(d, "XAUUSD", "P", 300, 500, clock=clock)
        d.query("INSERT INTO quorum_candles(symbol,provider,timeframe_seconds,epoch,open,high,low,close) VALUES ('XAUUSD','P',300,150,100,101,99,100.5)")   # repair inside a gap
        t[0] += 3600
        self.assertNotIn(150, [c.ts for c in lr.load_candles(d, "XAUUSD", "P", 300, 500, clock=clock)])     # not yet: gap stays visible (fail-closed)
        t[0] += lr.CANDLE_FULL_RELOAD_SECONDS
        self.assertIn(150, [c.ts for c in lr.load_candles(d, "XAUUSD", "P", 300, 500, clock=clock)])

    def test_caches_are_per_backend_and_per_stream(self):
        a, b = SqliteD1(), SqliteD1()
        seed(a, 10)
        seed(b, 20)
        self.assertEqual(len(lr.load_candles(a, "XAUUSD", "P", 300)), 10)
        self.assertEqual(len(lr.load_candles(b, "XAUUSD", "P", 300)), 20)
        self.assertEqual(lr.load_candles(a, "NOPE", "P", 300), [])

    def test_late_revised_duplicate_and_restart(self):
        d = SqliteD1()
        seed(d, 200)
        t = [0.0]
        clock = lambda: t[0]
        lr.load_candles(d, "XAUUSD", "P", 300, 500, clock=clock)
        # late-arriving bar inside the tail overlap, and a revised recent bar
        d.query("INSERT INTO quorum_candles(symbol,provider,timeframe_seconds,epoch,open,high,low,close) VALUES ('XAUUSD','P',300,199*300+150,100,101,99,100.5)")
        d.query("INSERT INTO quorum_candles(symbol,provider,timeframe_seconds,epoch,open,high,low,close) VALUES ('XAUUSD','P',300,200*300,100,101,99,100.5)")
        d.query("UPDATE quorum_candles SET close=777 WHERE epoch=195*300")
        t[0] += 600
        got = lr.load_candles(d, "XAUUSD", "P", 300, 500, clock=clock)
        ts = [c.ts for c in got]
        self.assertEqual(ts, sorted(set(ts)))                               # no duplicate timestamps, ordered
        self.assertEqual(ts, full(d, 500))                                  # equals a full read
        self.assertEqual([c for c in got if c.ts == 195 * 300][0].close, 777)
        # restart = new process = empty cache: a cold read equals the warm one
        d.__dict__.pop("_candle_cache")
        self.assertEqual([(c.ts, c.close) for c in lr.load_candles(d, "XAUUSD", "P", 300, 500, clock=clock)], [(c.ts, c.close) for c in got])

    def test_providers_and_symbols_do_not_leak(self):
        d = SqliteD1()
        seed(d, 50)
        for i in range(50):
            d.query("INSERT INTO quorum_candles(symbol,provider,timeframe_seconds,epoch,open,high,low,close) VALUES ('XAUUSD','Q',300,?,1,2,0.5,1.5)", [i * 300 + 7])
        a = lr.load_candles(d, "XAUUSD", "P", 300, 100)
        b = lr.load_candles(d, "XAUUSD", "Q", 300, 100)
        d.query("INSERT INTO quorum_candles(symbol,provider,timeframe_seconds,epoch,open,high,low,close) VALUES ('XAUUSD','Q',300,999999,1,2,0.5,1.5)")
        a2 = lr.load_candles(d, "XAUUSD", "P", 300, 100)
        self.assertEqual([c.ts for c in a], [c.ts for c in a2])
        self.assertTrue(all(c.ts % 300 == 0 for c in a2) and all(c.ts % 300 == 7 for c in b))


if __name__ == "__main__":
    unittest.main()
