"""Pine v6 / Premium Fusion semantics on synthetic data. The proprietary v1.05 source is never committed; set
QUORUM_PREMIUM_FUSION_SRC and QUORUM_PREMIUM_FUSION_CSV to run the extra checks against the owner's files."""
import hashlib
import os
import unittest
from types import SimpleNamespace as C

from quorum.pine import PineError, PineUnsupported, parse, run_pine

T0 = 1_700_000_000
INST = {"mintick": 0.01, "pointvalue": 1, "qty_step": 0.0001}
HEAD = '//@version=6\nstrategy("t", overlay=true, default_qty_type=strategy.fixed, default_qty_value=1.0)\n'


def bars(n=10, tf=900, **over):
    out = [C(ts=T0 + i * tf, open=100, high=101, low=99, close=100) for i in range(n)]
    for i, (o, h, l, c) in over.items():
        out[i] = C(ts=out[i].ts, open=o, high=h, low=l, close=c)
    return out


class Exits(unittest.TestCase):
    SRC = HEAD + '''if bar_index == 2
    strategy.entry("L", strategy.long, comment="c")
strategy.exit("TP1", "L", qty_percent=75, limit=105, stop=95)
strategy.exit("RUN", "L", stop=95)
'''

    def test_partial_exit_reservation_and_runner(self):
        r = run_pine(self.SRC, self._bars(), 900, instrument=INST)
        self.assertEqual([(t["exit_id"], t["qty"], t["reason"]) for t in r.trades], [("TP1", 0.75, "limit"), ("RUN", 0.25, "stop")])
        self.assertTrue(all(t["entry_comment"] == "c" for t in r.trades))
        self.assertIsNone(r.open_position)

    def _bars(self):
        cs = bars()
        cs[6] = C(ts=cs[6].ts, open=100, high=106, low=99, close=105)
        cs[8] = C(ts=cs[8].ts, open=100, high=101, low=90, close=91)
        return cs

    def test_intrabar_path_nearer_extreme_first(self):
        cs = bars()
        cs[5] = C(ts=cs[5].ts, open=104, high=106, low=94, close=100)   # open nearer the high: limit first, then stop
        r = run_pine(self.SRC, cs, 900, instrument=INST)
        self.assertEqual([t["exit_id"] for t in r.trades], ["TP1", "RUN"])
        cs[5] = C(ts=cs[5].ts, open=96, high=106, low=94, close=100)    # open nearer the low: stops first, whole position
        r = run_pine(self.SRC, cs, 900, instrument=INST)
        self.assertEqual({t["reason"] for t in r.trades}, {"stop"})

    def test_gap_fills_at_open(self):
        cs = bars()
        cs[5] = C(ts=cs[5].ts, open=92, high=93, low=91, close=92)
        r = run_pine(self.SRC, cs, 900, instrument=INST)
        self.assertTrue(all(t["exit_price"] == 92 for t in r.trades))

    def test_slippage_is_adverse_on_stops_only(self):
        src = self.SRC.replace("default_qty_value=1.0", "default_qty_value=1.0, slippage=10")
        r = run_pine(src, self._bars(), 900, instrument=INST)
        px = {t["exit_id"]: t["exit_price"] for t in r.trades}
        self.assertEqual(px["TP1"], 105.0)
        self.assertAlmostEqual(px["RUN"], 94.9)

    def test_slippage_without_mintick_fails(self):
        src = self.SRC.replace("default_qty_value=1.0", "default_qty_value=1.0, slippage=10")
        with self.assertRaises(PineError):
            run_pine(src, self._bars(), 900)

    def test_unsupported_settings_fail_explicitly(self):
        for bad in ("pyramiding=3", "commission_value=1.0"):
            with self.assertRaises((PineUnsupported, PineError), msg=bad):
                run_pine(self.SRC.replace("default_qty_value=1.0", "default_qty_value=1.0, " + bad), self._bars(), 900, instrument=INST)


class FailClosedMetadata(unittest.TestCase):
    def test_partial_exit_without_qty_step_fails(self):
        src = Exits.SRC
        cs = Exits._bars(None)
        with self.assertRaises(PineUnsupported):
            run_pine(src, cs, 900, instrument={"mintick": 0.01, "pointvalue": 1})

    def test_unsupported_order_calls_fail(self):
        for call in ('strategy.cancel("L")', 'strategy.order("L", strategy.long)', 'strategy.entry("L", strategy.long, limit=99)'):
            with self.assertRaises((PineUnsupported, PineError), msg=call):
                run_pine(HEAD + call + "\n", bars(), 900, instrument=INST)

    def test_reversal_closes_and_reopens_and_drops_exits(self):
        src = HEAD + '''if bar_index == 2
    strategy.entry("L", strategy.long)
if bar_index == 5
    strategy.entry("S", strategy.short)
strategy.exit("X", "L", stop=50)
'''
        r = run_pine(src, bars(), 900, instrument=INST)
        self.assertEqual([t["reason"] for t in r.trades], ["reverse"])
        self.assertEqual(r.open_position["side"], -1)

    def test_closedtrades_indexing(self):
        src = HEAD + '''if bar_index == 2
    strategy.entry("L", strategy.long)
strategy.exit("A", "L", qty_percent=50, limit=105)
strategy.exit("B", "L", limit=106)
'''
        cs = bars()
        cs[5] = C(ts=cs[5].ts, open=100, high=107, low=99, close=100)
        r = run_pine(src, cs, 900, instrument=INST)
        self.assertEqual([(t["exit_id"], t["qty"]) for t in r.trades], [("A", 0.5), ("B", 0.5)])


class Semantics(unittest.TestCase):
    def test_tuple_dmi_and_presentation_skipped(self):
        src = HEAD + '''[p, m, a] = ta.dmi(5, 5)
t = table.new(position.top_right, 1, 1)
table.cell(t, 0, 0, str.tostring(p))
if bar_index == 12 and p > m
    strategy.entry("L", strategy.long)
'''
        cs = [C(ts=T0 + i * 900, open=100 + i, high=102 + i, low=99 + i, close=101 + i) for i in range(30)]
        r = run_pine(src, cs, 900, instrument=INST)
        self.assertIsNotNone(r.open_position)

    def test_presentation_value_read_by_logic_is_rejected(self):
        src = HEAD + 't = table.new(position.top_right, 1, 1)\nif t > 0\n    strategy.entry("L", strategy.long)\n'
        with self.assertRaises((PineUnsupported, PineError)):
            run_pine(src, bars(), 900, instrument=INST)

    def test_unknown_function_rejected_even_if_dead(self):
        with self.assertRaises(PineUnsupported):
            parse(HEAD + "x = ta.madeup(1)\n")

    def test_v6_requires_real_bool(self):
        with self.assertRaises(PineError):
            run_pine(HEAD + "if 1\n    strategy.entry(\"L\", strategy.long)\n", bars(), 900, instrument=INST)

    def test_timeframe_and_timestamp(self):
        src = HEAD + '''if timeframe.in_seconds() == 900 and time >= timestamp("14 Nov 2023 22:13 +0000")
    strategy.entry("L", strategy.long)
'''
        r = run_pine(src, bars(), 900, instrument=INST)
        self.assertIsNotNone(r.open_position)

    def test_closedtrades_bookkeeping_drives_logic(self):
        src = HEAD + '''if bar_index == 2
    strategy.entry("L", strategy.long)
strategy.exit("TP1", "L", limit=105)
if strategy.closedtrades > 0 and bar_index == 7
    strategy.entry("M", strategy.long)
'''
        cs = bars()
        cs[5] = C(ts=cs[5].ts, open=100, high=106, low=99, close=100)
        r = run_pine(src, cs, 900, instrument=INST)
        self.assertEqual(r.open_position["entry_ts"], cs[8].ts)
        self.assertTrue(any(t["exit_id"] == "TP1" for t in r.trades))


class PresentationBlocks(unittest.TestCase):
    def test_diagnostic_locals_feeding_only_a_table_are_skipped(self):
        src = HEAD + '''var table tb = table.new(position.top_right, 2, 2)
if bar_index == 2
    strategy.entry("L", strategy.long)
if barstate.islast
    if bar_index > 0
        float avg = close / 2.0
        table.cell(tb, 0, 0, str.tostring(avg))
'''
        r = run_pine(src, bars(), 900, instrument=INST)
        self.assertIsNotNone(r.open_position)

    def test_local_read_by_logic_still_runs_and_guards_hold(self):
        src = HEAD + "float q = array.get(array.new_float(1), 5)\nstrategy.entry(\"L\", strategy.long)\n"
        with self.assertRaises((PineError, PineUnsupported)):
            run_pine(src, bars(), 900, instrument=INST)


class NoLeak(unittest.TestCase):
    """request.security with lookahead_on may only read a completed higher-timeframe bar."""
    SRC = HEAD + '''h = request.security(syminfo.tickerid, "60", close[1], lookahead=barmerge.lookahead_on)
if h > 100
    strategy.entry("L", strategy.long)
'''

    def test_future_htf_data_never_visible(self):
        base = [C(ts=T0 + i * 900 - (T0 % 3600), open=100, high=101, low=99, close=100) for i in range(40)]
        a = run_pine(self.SRC, base, 900, instrument=INST)
        mut = list(base)
        cut = 30
        for i in range(cut, 40):    # change only the future
            mut[i] = C(ts=base[i].ts, open=200, high=201, low=199, close=200)
        b = run_pine(self.SRC, mut, 900, instrument=INST)
        self.assertIsNone(a.open_position)
        # a changed future may only ever cause an entry at or after the first changed bar
        self.assertTrue(b.open_position is None or b.open_position["entry_ts"] >= base[cut].ts)

    def test_unsafe_lookahead_rejected(self):
        src = HEAD + 'h = request.security(syminfo.tickerid, "60", close, lookahead=barmerge.lookahead_on)\nstrategy.entry("L", strategy.long)\n'
        with self.assertRaises((PineUnsupported, PineError)):
            run_pine(src, bars(40), 900, instrument=INST)


@unittest.skipUnless(os.environ.get("QUORUM_PREMIUM_FUSION_SRC") and os.environ.get("QUORUM_PREMIUM_FUSION_CSV"), "owner files not provided")
class OriginalSource(unittest.TestCase):
    def test_original_parses_and_runs_without_modification(self):
        with open(os.environ["QUORUM_PREMIUM_FUSION_SRC"], "rb") as fh:
            raw = fh.read()
        digest = hashlib.sha256(raw).hexdigest()
        want = os.environ.get("QUORUM_PREMIUM_FUSION_SHA256")
        if want:
            self.assertEqual(digest, want)
        prog, info = parse(raw.decode("utf-8"))
        self.assertGreater(info["slice_report"]["presentation_statements"], 0)
        from quorum.data_import import parse_candles_csv
        with open(os.environ["QUORUM_PREMIUM_FUSION_CSV"], encoding="utf-8") as fh:
            lines = fh.read().splitlines()
        if not lines[0][:1].isalpha():
            lines.insert(0, "time,open,high,low,close,volume")
        parsed = parse_candles_csv("\n".join([lines[0]] + lines[-6000:]), tf=900)
        cs = parsed[0] if isinstance(parsed, tuple) else parsed
        with self.assertRaises(PineUnsupported):     # partial exits need an owner-supplied quantity step
            run_pine(raw.decode("utf-8"), cs, 900, instrument={"mintick": 0.01, "pointvalue": 100})
        res = run_pine(raw.decode("utf-8"), cs, 900, instrument={"mintick": 0.01, "pointvalue": 100, "qty_step": 0.0001})
        self.assertGreater(len(res.trades), 0)


if __name__ == "__main__":
    unittest.main()


class WarmupSeeding(unittest.TestCase):
    """ta.ema/rma/rsi/atr seed from the SMA of the first `n` values and are na before it (TradingView), checked against a plain reference."""
    N = 5

    def setUp(self):
        import math
        from quorum.pine import Interpreter
        self.cs = [C(ts=T0 + i * 900, open=100, high=100 + 2 + math.sin(i), low=100 - 2 - math.cos(i),
                     close=100 + 3 * math.sin(i / 3) + (i % 4)) for i in range(40)]
        prog, info = parse(HEAD + "strategy.entry(\"L\", strategy.long)\n")
        self.it = Interpreter(prog, info, self.cs, 900)

    def ref(self, xs, n, alpha, seed="sma"):
        out, prev = [None] * len(xs), None
        for i, x in enumerate(xs):
            if x is None:
                continue
            valid = [v for v in xs[max(0, i - n + 1):i + 1]]
            if prev is None and seed == "first":
                prev = x
                out[i] = prev
            elif prev is None:
                if len(valid) == n and all(v is not None for v in valid):
                    prev = sum(valid) / n
                    out[i] = prev
            else:
                prev = alpha * x + (1 - alpha) * prev
                out[i] = prev
        return out

    def val(self, name, j, src=("name", "close")):
        v = self.it.recursive(name, (src,) if name != "ta.atr" else (("num", self.N),), self.N, j)
        return None if v != v else v

    def test_ema_rma_seed_and_na(self):
        closes = [c.close for c in self.cs]
        for name, alpha, seed in (("ta.ema", 2 / (self.N + 1), "first"), ("ta.rma", 1 / self.N, "sma")):
            self.setUp()
            ref = self.ref(closes, self.N, alpha, seed)
            got = [self.val(name, j) for j in range(len(closes))]
            for j in range(self.N - 1):
                if seed == "sma":
                    self.assertIsNone(got[j], f"{name} must be na during warm-up (bar {j})")
                else:
                    self.assertIsNotNone(got[j], f"{name} starts at the first bar")
            if seed == "first":
                self.assertEqual(got[0], closes[0])
            for g, r in zip(got, ref):
                if r is None:
                    self.assertIsNone(g)
                else:
                    self.assertAlmostEqual(g, r, places=9)

    def test_atr_uses_rma_of_true_range(self):
        c = self.cs
        tr = [c[0].high - c[0].low] + [max(c[k].high - c[k].low, abs(c[k].high - c[k - 1].close), abs(c[k].low - c[k - 1].close)) for k in range(1, len(c))]
        ref = self.ref(tr, self.N, 1 / self.N)
        for j in range(len(c)):
            g = self.val("ta.atr", j)
            self.assertTrue((g is None) == (ref[j] is None))
            if g is not None:
                self.assertAlmostEqual(g, ref[j], places=9)

    def test_rsi_first_value_after_n_changes(self):
        closes = [c.close for c in self.cs]
        up = [None] + [max(closes[i] - closes[i - 1], 0) for i in range(1, len(closes))]
        dn = [None] + [max(closes[i - 1] - closes[i], 0) for i in range(1, len(closes))]
        ru, rd = self.ref(up, self.N, 1 / self.N), self.ref(dn, self.N, 1 / self.N)
        for j in range(len(closes)):
            g = self.val("ta.rsi", j)
            if ru[j] is None:
                self.assertIsNone(g, f"bar {j}")
            else:
                want = 100.0 if rd[j] == 0 else 100 - 100 / (1 + ru[j] / rd[j])
                self.assertAlmostEqual(g, want, places=9)
        self.assertIsNone(self.val("ta.rsi", self.N - 1))
        self.assertIsNotNone(self.val("ta.rsi", self.N))


class ZeroQuantityPartialExit(unittest.TestCase):
    """A partial exit whose quantity floors to zero at the supplied step can never fill. The position then stays open with no error, so the
    interpreter counts these bars in its diagnostics (observability only; trades are unchanged)."""
    SRC = '//@version=6\nstrategy("t", overlay=true, default_qty_type=strategy.fixed, default_qty_value=0.01)\n' + '''if bar_index == 2
    strategy.entry("L", strategy.long)
strategy.exit("TP1", "L", qty_percent=75, limit=105, stop=95)
strategy.exit("RUN", "L", stop=95)
'''

    def _cs(self):
        cs = bars()
        cs[6] = C(ts=cs[6].ts, open=100, high=106, low=99, close=105)
        return cs

    def _run(self, step):
        from quorum.pine import Interpreter
        prog, info = parse(self.SRC)
        it = Interpreter(prog, info, self._cs(), 900, instrument={"mintick": 0.01, "qty_step": step})
        return it, it.run()

    def test_unfillable_partial_exit_is_counted_and_trades_unchanged(self):
        it, res = self._run(0.01)
        self.assertGreater(it.diag["zero_qty_exit_bars"], 0)
        self.assertEqual(it.diag["entry_fills"], 1)
        self.assertEqual([t for t in res.trades], [])             # same outcome as before: position never closes at this step

    def test_finer_step_fills_and_counter_stays_zero(self):
        it, res = self._run(0.0001)
        self.assertEqual(it.diag["zero_qty_exit_bars"], 0)
        self.assertTrue(res.trades)
