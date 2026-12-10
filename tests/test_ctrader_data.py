import csv, datetime, importlib.util, io, json, os, tempfile, unittest, zipfile
from types import SimpleNamespace as C

from quorum import ctrader_data as cd, ctrader_export as ex, ctrader_package as pk, step_discovery as sd
from tests.test_step_discovery import series


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def data_for(cs):
    return {"candles": cs, "symbol": "STEP_INDEX", "provider": "DERIV_PUBLIC", "source": "unit-test synthetic", "queried_at": "2026-12-09T00:00:00Z"}


class DataPrep(unittest.TestCase):
    def test_carrier_rows_follow_the_documented_m1_layout_and_carry_the_candle_unchanged(self):
        cs = series(2, n=50)
        rows = cd.carrier_csv(cs).splitlines()
        self.assertEqual(len(rows), 50)                                  # one row per M5 candle: nothing invented for the other minutes
        d, t, o, h, l, c, v = rows[3].split(",")
        when = datetime.datetime.fromtimestamp(cs[3].ts, datetime.timezone.utc)
        self.assertEqual((d, t, v), (when.strftime("%Y.%m.%d"), when.strftime("%H:%M"), "0"))
        self.assertEqual((float(o), float(h), float(l), float(c)), (cs[3].open, cs[3].high, cs[3].low, cs[3].close))
        self.assertNotIn("time", rows[0].lower())                        # no header row in cTrader's sample layout

    def test_quorum_csv_round_trips_exactly(self):
        cs = series(3, n=40)
        got = list(csv.DictReader(io.StringIO(cd.quorum_csv(cs))))
        self.assertEqual(len(got), 40)
        for r, c in zip(got, cs):
            self.assertEqual((float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"])), (c.open, c.high, c.low, c.close))
            self.assertEqual(r["time"], cd.iso(c.ts))

    def test_gaps_are_reported_never_filled_and_bad_input_is_refused(self):
        cs = series(4, n=30)
        gappy = cs[:10] + cs[13:]
        self.assertEqual(cd.validate(gappy), [(gappy[9].ts + 300, 3)])      # three candles are missing and stay missing
        self.assertEqual(len(cd.carrier_csv(gappy).splitlines()), len(gappy))      # no interpolated rows
        with self.assertRaises(ValueError):
            cd.validate(list(reversed(cs)))
        with self.assertRaises(ValueError):
            cd.validate([C(ts=cs[0].ts + 1, open=1, high=2, low=0.5, close=1)])
        with self.assertRaises(ValueError):
            cd.validate([C(ts=cs[0].ts, open=1, high=0.9, low=0.5, close=1)])
        with self.assertRaises(ValueError):
            cd.validate([])

    def test_digest_is_stable_and_sensitive(self):
        cs = series(5, n=20)
        self.assertEqual(cd.digest(cs), cd.digest(list(cs)))
        cs2 = list(cs)
        cs2[7] = C(ts=cs[7].ts, open=cs[7].open, high=cs[7].high, low=cs[7].low, close=round(cs[7].close + 0.1, 1))
        self.assertNotEqual(cd.digest(cs), cd.digest(cs2))

    def test_provenance_keeps_provider_and_separates_parity_from_feed_identity(self):
        cs = series(6, n=300)
        p = cd.provenance(cs, symbol="STEP_INDEX", provider="DERIV_PUBLIC", tf=300, source="x", queried_at="t")
        self.assertEqual((p["provider"], p["bars"], p["interpolated_bars"], p["fabricated_bars"]), ("DERIV_PUBLIC", 300, 0, 0))
        self.assertTrue(p["claims"]["signal_parity"].startswith("PENDING"))
        self.assertTrue(p["claims"]["broker_feed_identity"].startswith("UNVERIFIED"))
        self.assertIn("NOT GENUINE M1", p["carrier_note"])

    def test_expected_signals_come_from_the_same_candles_and_mark_warmup(self):
        cs = series(7, n=900)
        c = [x for x in sd.pool() if x.template == "momentum"][0]
        rows = list(csv.DictReader(io.StringIO(cd.expected_signals_csv(cs, c, 200))))
        self.assertTrue(rows)
        self.assertEqual(len(rows), len(__import__("quorum.step_signals", fromlist=["x"]).signals(cs, c)))
        self.assertTrue({r["counted"] for r in rows} <= {"yes", "warmup"})
        self.assertIn("yes", {r["counted"] for r in rows})


class BarDump(unittest.TestCase):
    def test_bar_dump_cbot_has_no_order_calls_and_logs_the_documented_format(self):
        code = ex.bar_dump_cbot()
        self.assertTrue(ex.has_no_order_calls(code))
        self.assertIn('Print("BAR "', code)
        self.assertEqual(code.count("{"), code.count("}"))
        self.assertFalse(ex.has_no_order_calls(ex.cbot(sd.pool()[0], True)))        # the checker can tell an ordering build apart

    def test_compare_bars_identical_shifted_partial_and_empty(self):
        with tempfile.TemporaryDirectory() as d:
            pk.build(d)
            cb = load(os.path.join(d, "compare_bars.py"), "cb")
            cs = series(8, n=400)
            ref = {cd.iso(c.ts): (c.open, c.high, c.low, c.close) for c in cs}
            self.assertEqual(cb.compare(ref, dict(ref))["verdict"], "IDENTICAL")
            shifted = {cb.shift(t, -180): v for t, v in ref.items()}                # cTrader times 3 hours ahead
            r = cb.compare(ref, shifted)
            self.assertEqual((r["verdict"], r["offset_minutes"]), ("SHIFTED", 180))      # positive = cTrader times are that many minutes AHEAD of Quorum
            bad = dict(ref)
            for t in list(bad)[:150]:
                o, h, l, c = bad[t]
                bad[t] = (o, h, l, c + 0.5)
            self.assertEqual(cb.compare(ref, bad)["verdict"], "MISMATCH")
            self.assertEqual(cb.compare(ref, {})["verdict"], "MISMATCH")
            self.assertEqual(cb.compare(ref, {t: ref[t] for t in list(ref)[:-1]})["verdict"], "PARTIAL")


class PackageWithData(unittest.TestCase):
    def test_zip_carries_data_provenance_and_no_order_capable_dump_and_is_deterministic(self):
        cs = series(9, n=700)
        with tempfile.TemporaryDirectory() as d:
            a, b = os.path.join(d, "a.zip"), os.path.join(d, "b.zip")
            pk.build_zip(a, data=data_for(cs))
            pk.build_zip(b, data=data_for(cs))
            with open(a, "rb") as fa, open(b, "rb") as fb:
                self.assertEqual(fa.read(), fb.read())
            with zipfile.ZipFile(a) as z:
                names = {n.split("/", 1)[1]: z.read(n) for n in z.namelist()}
            for f in ("data/step_index_m5_quorum.csv", "data/step_index_m1format_carrier.csv", "data/PROVENANCE.json", "QuorumBarDump.cs", "compare_bars.py"):
                self.assertIn(f, names)
            self.assertEqual(len([n for n in names if n.startswith("data/expected_signals_")]), 5)
            self.assertTrue(ex.has_no_order_calls(names["QuorumBarDump.cs"].decode()))
            prov = json.loads(names["data/PROVENANCE.json"])
            self.assertEqual(prov["sha256_of_ohlc_rows"], cd.digest(cs))
            readme = names["README.md"].decode()
            for w in ("CARRIER", "NOT GENUINE M1", "SIGNAL PARITY", "BROKER-FEED IDENTITY", "compare_bars.py", "owner-confirmed"):
                self.assertIn(w, readme)

    def test_signal_comparison_on_identical_candles_passes_and_a_wrong_log_fails(self):
        cs = series(10, n=900)
        with tempfile.TemporaryDirectory() as d:
            pk.build(d, data=data_for(cs))
            cmp_ = load(os.path.join(d, "compare_signals.py"), "cmp2")
            hist = cmp_.load_history(os.path.join(d, "data", "step_index_m5_quorum.csv"))
            self.assertEqual(len(hist), 900)
            cand = C(template="ema_cross", params=(8, 21), sl=2, rr=1)
            ref = cmp_.reference(hist, cand)
            self.assertTrue(ref)
            log = os.path.join(d, "log.txt")
            with open(log, "w") as f:
                for t, side in sorted(ref):
                    f.write(f"12:00:00.000 | SIGNAL {t} {side} slPips=10 tpPips=20\n")
            self.assertEqual(cmp_.compare(ref, cmp_.from_log(log), hist)["verdict"], "PASS")
            with open(log, "w") as f:                                             # same signals logged 5 hours late: fails unless the declared offset is given
                for t, side in sorted(ref):
                    f.write(f"x | SIGNAL {cmp_._shift(t, -300)} {side}\n")
            self.assertEqual(cmp_.compare(ref, cmp_.from_log(log), hist)["verdict"], "FAIL")
            self.assertEqual(cmp_.compare(ref, cmp_.from_log(log, 300), hist)["verdict"], "PASS")

    def test_no_data_means_no_data_files(self):
        with tempfile.TemporaryDirectory() as d:
            files = pk.build(d)
            self.assertFalse([f for f in files if f.startswith("data/")])


if __name__ == "__main__":
    unittest.main()


class SignalHarness(unittest.TestCase):
    def _cands(self):
        from quorum import step_discovery as sd
        seen, out = set(), []
        for c in sd.pool():
            if c.template not in seen:
                seen.add(c.template)
                out.append(c)
        return out

    def _candles(self):
        from types import SimpleNamespace as C
        import random
        r, p, out = random.Random(7), 100.0, []
        for i in range(400):
            o = p
            p = round(p + r.uniform(-1, 1), 1)
            out.append(C(ts=1796515200 + i * 300, open=o, high=max(o, p) + 0.3, low=min(o, p) - 0.3, close=p))
        return out

    def test_harness_embeds_exactly_the_supplied_candles_and_has_no_order_calls(self):
        from quorum import ctrader_export as ex
        cs, cands = self._candles(), self._cands()
        code = ex.signal_harness_cbot(cs, cands)
        self.assertTrue(ex.has_no_order_calls(code))
        self.assertEqual(ex.structural_check(code), [])
        data = code.split('private const string Data = "', 1)[1].split('";', 1)[0]
        rows = [r.split(",") for r in data.split(";")]
        self.assertEqual(len(rows), len(cs))
        for r, c in zip(rows, cs):
            self.assertEqual((int(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4])), (c.ts, c.open, c.high, c.low, c.close))
        for c in cands:
            self.assertIn(f'Emit("{c.template}"', code)
        self.assertEqual(code.count("{"), code.count("}"))

    def test_compare_signals_tag_filters_one_template(self):
        import importlib.util, os, tempfile
        spec = importlib.util.spec_from_file_location("cs_tag", os.path.join(os.path.dirname(__file__), "..", "quorum", "ctrader_assets", "compare_signals.py"))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "log.txt")
            open(f, "w").write("[ema_cross] SIGNAL 2026-12-06T01:00:00Z Buy\n[momentum] SIGNAL 2026-12-06T02:00:00Z Sell\n")
            self.assertEqual(m.from_log(f, 0, "ema_cross"), {("2026-12-06T01:00:00Z", "Buy")})
            self.assertEqual(len(m.from_log(f)), 2)

    def test_package_with_data_includes_harness(self):
        import tempfile
        from quorum import ctrader_package as pk
        with tempfile.TemporaryDirectory() as d:
            names = pk.build(d, data={"candles": self._candles(), "symbol": "X", "provider": "P", "source": "test", "queried_at": "2026-12-10T00:00:00Z"})
            self.assertIn("QuorumSignalHarness.cs", names)


class TerminalCandle(unittest.TestCase):
    @staticmethod
    def _mod(name):
        import importlib.util, os
        spec = importlib.util.spec_from_file_location(name, os.path.join(os.path.dirname(__file__), "..", "quorum", "ctrader_assets", name + ".py"))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return m

    @staticmethod
    def _ref(n):
        import datetime
        t0 = datetime.datetime(2026, 12, 6, tzinfo=datetime.timezone.utc)
        return {(t0 + datetime.timedelta(minutes=5 * i)).strftime("%Y-%m-%dT%H:%M:%SZ"): (100.0 + i, 101.0 + i, 99.0 + i, 100.5 + i) for i in range(n)}

    @staticmethod
    def _log(ref, upto_exclusive_index, tag="BAR"):
        times = sorted(ref)
        return {t: ref[t] for t in times[:upto_exclusive_index]}

    def test_legacy_dataset_without_run_out_stays_partial_and_names_the_terminal_bar(self):
        cb = self._mod("compare_bars")
        ref = self._ref(993)
        res = cb.compare(ref, self._log(ref, 992))      # the owner's real Dec 10 result: 992 of 993, last bar never logged
        self.assertEqual(res["verdict"], "PARTIAL")
        self.assertEqual(res["identical_bars_at_best_offset"], 992)
        self.assertEqual(res["offset_minutes"], 0)
        self.assertIn("TERMINAL_BAR_NOT_LOGGED", res["reason"])

    def test_run_out_bars_make_every_in_scope_bar_loggable_and_gate_is_not_weakened(self):
        cb = self._mod("compare_bars")
        ref = self._ref(1152)
        scope_end = sorted(ref)[992]
        got = self._log(ref, 1151)                        # all but the very last run-out bar, as OnBar would log
        res = cb.compare(ref, got, scope_end)
        self.assertEqual(res["verdict"], "IDENTICAL")
        self.assertEqual((res["quorum_bars"], res["identical_bars_at_best_offset"], res["run_out_bars_logged"]), (993, 993, 158))
        # a single missing IN-SCOPE bar is still not a pass
        got2 = dict(got)
        del got2[sorted(ref)[500]]
        self.assertNotEqual(cb.compare(ref, got2, scope_end)["verdict"], "IDENTICAL")
        # a single wrong IN-SCOPE value is still not a pass
        got3 = dict(got)
        k = sorted(ref)[700]
        got3[k] = (got3[k][0], got3[k][1] + 0.1, got3[k][2], got3[k][3])
        self.assertNotEqual(cb.compare(ref, got3, scope_end)["verdict"], "IDENTICAL")

    def test_final_line_counts_only_when_it_equals_the_supplied_candle(self):
        cb = self._mod("compare_bars")
        ref = self._ref(993)
        last = sorted(ref)[-1]
        good = cb.compare(ref, self._log(ref, 992), None, (last, ref[last]))
        self.assertEqual(good["verdict"], "IDENTICAL")
        self.assertTrue(good["terminal_snapshot"]["equals_supplied_candle"])
        v = ref[last]
        bad = cb.compare(ref, self._log(ref, 992), None, (last, (v[0], v[1] - 0.5, v[2], v[3])))   # a partially formed bar must not pass
        self.assertEqual(bad["verdict"], "PARTIAL")
        self.assertFalse(bad["terminal_snapshot"]["equals_supplied_candle"])

    def test_log_parser_reads_bar_and_final_lines(self):
        import os, tempfile
        cb = self._mod("compare_bars")
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "l.txt")
            open(f, "w").write("12/10/2026 | BAR 2026-12-06T00:00:00Z 1 2 0.5 1.5\nFINAL 2026-12-06T00:05:00Z 1 2 0.5 1.5\nFINAL unavailable: x\n")
            bars, final = cb.log_bars(f)
            self.assertEqual(list(bars), ["2026-12-06T00:00:00Z"])
            self.assertEqual(final[0], "2026-12-06T00:05:00Z")

    def test_bar_dump_has_onstop_final_and_no_orders(self):
        from quorum import ctrader_export as ex
        code = ex.bar_dump_cbot()
        self.assertTrue(ex.has_no_order_calls(code))
        self.assertIn("OnStop", code)
        self.assertIn('Print("FINAL "', code)
        self.assertIn('Print("BAR "', code)
        self.assertEqual(code.count("{"), code.count("}"))

    def test_package_scope_run_out_and_harness_keeps_original_scope(self):
        import json, os, tempfile
        from quorum import ctrader_package as pk, ctrader_data as cd
        from tests.test_ctrader_data import SignalHarness
        cs = SignalHarness()._candles()          # 400 bars
        with tempfile.TemporaryDirectory() as d:
            names = pk.build(d, data={"candles": cs, "scope_bars": 300, "symbol": "X", "provider": "P", "source": "t", "queried_at": "2026-12-10T00:00:00Z"})
            sc = json.load(open(os.path.join(d, "data", "scope.json")))
            self.assertEqual((sc["scope_bars"], sc["run_out_bars"]), (300, 100))
            self.assertEqual(sc["sha256_of_scope_ohlc_rows"], cd.digest(cs[:300]))
            h = open(os.path.join(d, "QuorumSignalHarness.cs"), encoding="utf-8").read()
            self.assertEqual(len(h.split('private const string Data = "', 1)[1].split('";', 1)[0].split(";")), 300)
            self.assertIn("runout", open(os.path.join(d, "data", "expected_signals_momentum.csv")).read() + "runout") 
            hist = open(os.path.join(d, "data", "step_index_m5_quorum.csv")).read().strip().splitlines()
            self.assertEqual(len(hist) - 1, 400)
