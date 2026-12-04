"""Arrays, loops, persistent variables and request.security (no look-ahead). Reference checks are independent Python
re-implementations; they prove the interpreter matches the written rule, NOT that it matches TradingView."""
import datetime as dt
import random
import unittest
from pathlib import Path
from types import SimpleNamespace as C

from quorum.pine import PineError, PineUnsupported, parse, run_pine

HEAD = '//@version=5\nstrategy("t", overlay=true, process_orders_on_close=true)\n'
FIX = Path(__file__).parent / "fixtures"


def walk(days, seed=5, start=dt.datetime(2026, 9, 7, tzinfo=dt.timezone.utc), tf=300):
    r, p, out = random.Random(seed), 35000.0, []
    t0 = int(start.timestamp())
    for i in range(days * 86400 // tf):
        o = p
        p *= 1 + r.gauss(0, 0.0006)
        out.append(C(ts=t0 + i * tf, open=o, high=max(o, p) * 1.0002, low=min(o, p) * 0.9998, close=p))
    return out


class ArrayAndLoopTests(unittest.TestCase):
    def test_array_push_size_avg_and_loop_sum(self):
        src = HEAD + '''var a = array.new_float()
array.push(a, close)
total = 0.0
for i = 0 to array.size(a) - 1
    total := total + array.get(a, i)
if array.size(a) == 3 and strategy.position_size == 0
    strategy.entry("L", strategy.long, comment = str.tostring(total))
'''
        cs = walk(1)
        res = run_pine(src, cs, 300)
        self.assertEqual(res.trades[0]["entry_ts"] if res.trades else res.open_position["entry_ts"], cs[2].ts)  # size reaches 3 on the third bar; filled on that close

    def test_array_bounds_and_size_limits_fail_closed(self):
        with self.assertRaises(PineError):
            run_pine(HEAD + 'a = array.new_float(2)\nx = array.get(a, 5)\n', walk(1), 300)
        with self.assertRaises(PineError):
            run_pine(HEAD + 'a = array.new_float(99999999)\n', walk(1), 300)
        with self.assertRaises(PineError):
            run_pine(HEAD + 'for i = 0 to 1000000\n    x = i\n', walk(1), 300)

    def test_persistent_var_survives_bars_and_plain_var_resets(self):
        src = HEAD + '''var n = 0
n := n + 1
m = 0
m := m + 1
if n == 10 and m == 1 and strategy.position_size == 0
    strategy.entry("L", strategy.long)
'''
        cs = walk(1)
        res = run_pine(src, cs, 300)
        t = res.trades[0] if res.trades else res.open_position
        self.assertEqual(t["entry_ts"], cs[9].ts)  # n reaches 10 on the tenth bar

    def test_method_style_calls_are_not_silently_accepted_when_unknown(self):
        with self.assertRaises(PineUnsupported):
            run_pine(HEAD + 'x = foo.bar(close)\n', walk(1), 300)


class SecurityTests(unittest.TestCase):
    SRC = HEAD + '''h = request.security(syminfo.tickerid, "60", close)
if not na(h) and strategy.position_size == 0
    strategy.entry("L", strategy.long, comment = str.tostring(h))
'''

    def hourly_closes(self, cs):
        out = {}
        for c in cs:
            out[c.ts // 3600 * 3600] = c.close
        return out

    def probe(self, cs, expr='close', tf='"60"'):
        """Value of request.security as seen at every base bar, captured via a var array."""
        src = HEAD + f'var seen = array.new_float()\nh = request.security(syminfo.tickerid, {tf}, {expr})\narray.push(seen, nz(h, -1))\n'
        from quorum.pine import Interpreter
        program, info = parse(src)
        it = Interpreter(program, info, cs, 300)
        it.run()
        return it.cur["seen"]

    def test_htf_value_appears_only_when_the_hour_has_closed(self):
        cs = walk(1)
        seen = self.probe(cs)
        hourly = self.hourly_closes(cs)
        for i, c in enumerate(cs):
            last_in_hour = (c.ts + 300) % 3600 == 0
            hour = c.ts // 3600 * 3600
            if last_in_hour:
                self.assertEqual(seen[i], hourly[hour])  # the closed hour is visible on its own last bar
            else:
                prev = hour - 3600
                self.assertEqual(seen[i], hourly.get(prev, -1), i)  # earlier bars still see the previous closed hour

    def test_future_data_cannot_change_past_values(self):
        cs = walk(2)
        full = self.probe(cs)
        cut = 288 + 17
        altered = cs[:cut] + [C(ts=c.ts, open=1, high=1, low=1, close=1) for c in cs[cut:]]
        part = self.probe(altered)
        self.assertEqual(full[:cut], part[:cut])

    def test_lookahead_on_only_in_the_safe_previous_bar_form(self):
        cs = walk(3)
        safe = self.probe(cs, 'close[1], lookahead = barmerge.lookahead_on', '"D"')
        day_close = {}
        for c in cs:
            day_close[c.ts // 86400] = c.close
        for i, c in enumerate(cs):
            self.assertEqual(safe[i], day_close.get(c.ts // 86400 - 1, -1))
        with self.assertRaises(PineUnsupported):
            self.probe(cs, 'close, lookahead = barmerge.lookahead_on', '"D"')

    def test_other_symbols_and_bad_timeframes_are_rejected(self):
        cs = walk(1)
        for src in (HEAD + 'x = request.security("EURUSD", "60", close)\n',
                    HEAD + 'x = request.security(syminfo.tickerid, "3", close)\n',   # 3 min < 5 min base
                    HEAD + 'x = request.security(syminfo.tickerid, "7", close)\n',   # not a multiple of 5 min
                    HEAD + 'x = request.security_lower_tf(syminfo.tickerid, "1", close)\n'):
            with self.assertRaises(PineUnsupported):
                run_pine(src, cs, 300)

    def test_htf_indicator_with_input_length(self):
        src = HEAD + '''len = input.int(3, "Len")
m = request.security(syminfo.tickerid, "60", ta.sma(close, len))
if not na(m) and close > m and strategy.position_size == 0
    strategy.entry("L", strategy.long)
'''
        res = run_pine(src, walk(2), 300)
        self.assertIsNotNone(res)


class MondayDipFixture(unittest.TestCase):
    """The repo's US30 Monday-dip rule, checked against an independent re-implementation of the written rule."""
    MA = 25

    def reference(self, cs):
        manila = lambda ts: dt.datetime.fromtimestamp(ts, dt.timezone.utc) + dt.timedelta(hours=8)  # noqa: E731
        closes, cur_day, last, fired, pos, trades = [], None, None, False, False, []
        for c in cs:
            close_time = c.ts + 300
            m = manila(close_time)
            wd, mn = (m.weekday() + 1) % 7 + 1, m.hour * 60 + m.minute  # Pine: Sunday=1
            in_window = (wd == 2 and mn >= 7 * 60 + 4) or (wd == 3 and mn < 7 * 60)
            day_id = (c.ts + 8 * 3600 - 7 * 3600) // 86400
            if cur_day is None:
                cur_day = day_id
            elif day_id != cur_day:
                closes.append(last)
                cur_day = day_id
            last = c.close
            ma = sum(closes[-self.MA:]) / self.MA if len(closes) >= self.MA else None
            if not in_window:
                fired = False
            if in_window and ma is not None and c.close < ma and not fired and not pos:
                pos, fired = True, True
                trades.append(c.ts)
            exit_due = wd >= 5 or (wd == 4 and mn >= 4 * 60 + 55)
            if exit_due and pos:
                pos = False
        return trades

    def test_entries_match_the_independent_reference(self):
        src = (FIX / "us30_monday_dip.pine").read_text()
        cs = walk(90)
        res = run_pine(src, cs, 300, inputs={"Average length (days)": 25})
        got = [t["entry_ts"] for t in res.trades] + ([res.open_position["entry_ts"]] if res.open_position else [])
        want = self.reference(cs)
        self.assertGreaterEqual(len(want), 3)
        self.assertEqual(got, want)

    def test_never_more_than_one_entry_per_week(self):
        src = (FIX / "us30_monday_dip.pine").read_text()
        res = run_pine(src, walk(90), 300)
        weeks = [t["entry_ts"] // (7 * 86400) for t in res.trades]
        self.assertEqual(len(weeks), len(set(weeks)))


if __name__ == "__main__":
    unittest.main()
