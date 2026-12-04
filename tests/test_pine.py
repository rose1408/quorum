import datetime as dt
import math
import os
import unittest
from types import SimpleNamespace as C

from quorum.pine import (PineError, PineUnsupported, parse, run_pine, to_pine, strip_lines, parity, tz_offset)

FIX = os.path.join(os.path.dirname(__file__), "fixtures")
def _read(name):
    with open(os.path.join(FIX, name + ".pine"), encoding="utf-8") as fh:
        return fh.read()


HEAD = '//@version=5\nstrategy("t", overlay=true, process_orders_on_close=true)\n'


def wave(n, tf=300, t0=1_700_000_000):
    out = []
    for i in range(n):
        base = 100 + math.sin(i / 6) * 4 + math.sin(i / 17) * 2
        out.append(C(ts=t0 + i * tf, open=base, high=base + 1.5, low=base - 1.5, close=base + math.sin(i) * .6))
    return out


def reference_sma_cross(cs, n, fee=0.0):
    """Independent plain-Python implementation of the SMA strategy used in the Pine text below."""
    trades, pos, entry = [], 0, None
    for i, bar in enumerate(cs):
        if i + 1 < n:
            continue
        m = sum(c.close for c in cs[i - n + 1:i + 1]) / n
        if bar.close > m and pos == 0:
            pos, entry = 1, (bar.ts, bar.close)
        elif bar.close < m and pos == 1:
            trades.append({"entry_ts": entry[0], "entry_price": entry[1], "exit_ts": bar.ts, "exit_price": bar.close, "side": "long"})
            pos = 0
    return trades


SMA = HEAD + """len = input.int(8, "Len")
m = ta.sma(close, len)
if close > m and strategy.position_size == 0
    strategy.entry("L", strategy.long)
else if close < m
    strategy.close("L")
"""


class PineTests(unittest.TestCase):
    def test_parity_against_independent_reference(self):
        cs = wave(400)
        got = run_pine(SMA, cs, 300).trades
        ref = reference_sma_cross(cs, 8)
        self.assertGreater(len(ref), 10)
        self.assertTrue(parity(got, ref)["ok"], parity(got, ref))
        # an input override changes behaviour, and parity with the matching reference still holds
        got5 = run_pine(SMA, cs, 300, inputs={"Len": 5}).trades
        self.assertTrue(parity(got5, reference_sma_cross(cs, 5))["ok"])
        self.assertFalse(parity(got5, reference_sma_cross(cs, 8))["ok"])

    def test_no_lookahead_future_replacement(self):
        cs = wave(300)
        full = run_pine(SMA, cs, 300).trades
        cut = run_pine(SMA, cs[:200], 300).trades
        self.assertEqual([t for t in full if t["exit_ts"] <= cs[199].ts], cut[:len([t for t in full if t["exit_ts"] <= cs[199].ts])])
        altered = cs[:200] + [C(ts=c.ts, open=1, high=1, low=1, close=1) for c in cs[200:]]
        self.assertEqual(run_pine(SMA, altered, 300).trades[:len(cut)], cut)

    def test_unsupported_features_are_rejected_not_approximated(self):
        bad = {
            "while": HEAD + "while true\n    x = 1\n",
            "function": HEAD + "f(x) =>\n    x + 1\n",
            "matrix": HEAD + "a = matrix.new<float>(2, 2)\n",
            "other symbol": HEAD + 'x = request.security("EURUSD", "D", close)\n',
            "lookahead leak": HEAD + 'x = request.security(syminfo.tickerid, "D", close, lookahead = barmerge.lookahead_on)\n',
            "tuple": HEAD + "[a, b] = ta.macd(close, 12, 26, 9)\n",
            "unknown fn": HEAD + "x = ta.supertrend(3, 10)\nstrategy.entry('a', strategy.long)\n",
        }
        cs = wave(30)
        for name, src in bad.items():
            with self.assertRaises(PineUnsupported, msg=name):
                run_pine(src, cs, 300)
        with self.assertRaises(PineUnsupported):
            parse('//@version=5\nindicator("x")\nplot(close)\n')
        with self.assertRaises(PineUnsupported):
            parse('//@version=4\nstrategy("x")\n')
        with self.assertRaises(PineUnsupported):  # stateful ta inside a branch could give order-dependent values
            parse(HEAD + "if close > open\n    x = ta.ema(close, 5)\n")

    def test_never_executes_code(self):
        src = HEAD + 'x = __import__("os").system("echo pwned")\n'
        with self.assertRaises(PineError):
            run_pine(src, wave(5), 300)
        with self.assertRaises(PineError):
            parse("x" * 300_000)

    def test_round_trip_printing_is_exact(self):
        for text in (SMA, _read("us30_all_day_long")):
            prog, _ = parse(text)
            printed = to_pine(prog)
            prog2, _ = parse(printed)
            self.assertEqual(strip_lines(prog), strip_lines(prog2))
            self.assertEqual(printed, to_pine(prog2))

    def test_stop_and_limit_fill_rules_with_gaps(self):
        src = HEAD.replace("process_orders_on_close=true", "process_orders_on_close=false") + """if strategy.position_size == 0
    strategy.entry("L", strategy.long)
if strategy.position_size > 0
    strategy.exit("X", "L", stop = strategy.position_avg_price - 2, limit = strategy.position_avg_price + 3)
"""
        bars = [C(ts=0, open=100, high=101, low=99, close=100), C(ts=300, open=100, high=101, low=99, close=100),
                C(ts=600, open=96, high=97, low=95, close=96), C(ts=900, open=96, high=97, low=95, close=96)]
        r = run_pine(src, bars, 300)
        first = r.trades[0]
        # entry at the next open (100); stop 98 gapped through: filled at the open 96, not at 98
        self.assertEqual((first["entry_price"], first["exit_price"], first["reason"]), (100, 96, "stop"))

    def test_spread_is_charged_once_per_round_trip(self):
        cs = wave(200)
        free = run_pine(SMA, cs, 300).trades
        paid = run_pine(SMA, cs, 300, spread=0.4).trades
        self.assertEqual(len(free), len(paid))
        self.assertAlmostEqual(sum(t["pnl"] for t in free) - sum(t["pnl"] for t in paid), 0.4 * len(free))

    def test_repo_all_day_long_script_trades_on_the_right_manila_bars(self):
        src = _read("us30_all_day_long")
        t0 = dt.datetime(2026, 11, 30, tzinfo=dt.timezone.utc).timestamp()
        cs = [C(ts=int(t0 + i * 300), open=40000 + i, high=40010 + i, low=39990 + i, close=40005 + i) for i in range(1152)]
        trades = run_pine(src, cs, 300).trades
        self.assertGreaterEqual(len(trades), 3)
        manila = lambda ts: dt.datetime.fromtimestamp(ts + 8 * 3600, dt.timezone.utc)  # noqa: E731
        first = trades[0]
        # entry decided on the bar closing 07:05 Manila, exit on the bar closing 05:50 Manila the next day
        self.assertEqual((manila(first["entry_ts"] + 300).hour, manila(first["entry_ts"] + 300).minute), (7, 5))
        self.assertEqual((manila(first["exit_ts"] + 300).hour, manila(first["exit_ts"] + 300).minute), (5, 50))

    def test_repo_monday_dip_script_now_parses(self):
        parse(_read("us30_monday_dip"))  # arrays, slice and the safe request.security idiom are implemented; behaviour in test_pine_mtf

    def test_time_zones(self):
        self.assertEqual(tz_offset("Asia/Manila", 0), 28800)
        summer, winter = 1_782_000_000, 1_768_000_000  # June 2026, January 2026
        self.assertEqual((tz_offset("America/New_York", summer), tz_offset("America/New_York", winter)), (-14400, -18000))
        with self.assertRaises(PineUnsupported):
            tz_offset("Mars/Base", 0)


if __name__ == "__main__":
    unittest.main()


class HostileInputTests(unittest.TestCase):
    """Security regressions: hostile uploads must fail as clean PineError, never crash or hang the host."""
    CS = [C(ts=i * 300, open=100, high=101, low=99, close=100 + (i % 3)) for i in range(60)]

    def reject(self, body):
        with self.assertRaises(PineError):
            run_pine(HEAD + body, self.CS, 300)

    def test_deep_nesting_is_rejected(self):
        self.reject("x = " + "(" * 3000 + "1" + ")" * 3000 + "\n")
        self.reject("x = " + "-" * 5000 + "1\n")
        self.reject("x = " + "not " * 5000 + "true\n")
        self.reject("x = close" + "[1]" * 3000 + "\n")
        self.reject("x = " + "true ? 1 : " * 2000 + "2\n")

    def test_reasonable_nesting_still_works(self):
        run_pine(HEAD + "x = " + "(" * 30 + "1" + ")" * 30 + "\n", self.CS, 300)

    def test_arithmetic_edge_cases_do_not_crash(self):
        run_pine(HEAD + "a = math.pow(10, 400)\nb = math.pow(-8, 0.5)\nc = 1 / 0\nd = 5 % 0\ne = math.sqrt(-1)\nf = math.log(0)\n", self.CS, 300)

    def test_computation_budget_stops_runaway_scripts(self):
        from quorum import pine
        src = HEAD + "x = ta.sma(close, 5000)\ny = ta.stdev(close, 5000)\n"
        with mock.patch.object(pine, "MAX_OPS", 1000):
            with self.assertRaises(PineError):
                run_pine(src, wave(300), 300)

    def test_hostile_text_never_reaches_python_execution(self):
        for body in ('x = __import__("os").system("id")\n', 'x = eval("1+1")\n', 'x = open("/etc/passwd")\n', "x = (lambda: 1)()\n",
                     'import os\n', 'x = "a".__class__\n'):
            self.reject(body)


from unittest import mock  # noqa: E402
