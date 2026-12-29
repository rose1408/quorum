import importlib.util, json, os, tempfile, unittest, zipfile
from quorum import ctrader_verify as v, ctrader_verify_package as pkg, step_index_spec as spec
from quorum.d1 import SqliteD1

A = os.path.join(os.path.dirname(pkg.__file__), "ctrader_assets")


def _load(name):
    s = importlib.util.spec_from_file_location(name, os.path.join(A, name + ".py"))
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


cf, ss = _load("compare_feed"), _load("summarise_spread")


from decimal import Decimal as D

META = {"kind": "NATIVE_CTRADER_BARS", "timeframe": "M5", "is_backtesting": "False", "closed_candles_only": "true", "forming_bar_excluded": "true"}


def series(n=150, start=1796515200, bump=None, kind="ctrader", meta=True):
    s = cf._new(kind)
    s["meta"] = dict(META) if kind == "ctrader" else {"symbol": "stpRNG", "granularity": 300, "style": "candles"}
    for i in range(n):
        t = start + 300 * i
        o = D("7300") + D(i) / 10
        s["candles"][t] = (o, o + D("0.5"), o - D("0.4"), o + D("0.1"))
    for t, d in (bump or {}).items():
        s["candles"][t] = tuple(x + D(d) for x in s["candles"][t])
    return s


def cmp_(ct, api, **k):
    return cf.compare(ct, api, api_symbol="stpRNG", **k)


class CBots(unittest.TestCase):
    def test_no_trading_functionality_and_no_file_or_network_access(self):
        for n, t in v.all_cbots().items():
            self.assertTrue(v.has_no_order_calls(t), n)
            for w in ("ExecuteMarketOrder", "PlaceLimitOrder", "PlaceStopOrder", "ModifyPosition", "ClosePosition", "ModifyPendingOrder", "CancelPendingOrder", "FullAccess", "System.IO", "System.Net", "HttpClient", "ExecuteOrders"):
                self.assertNotIn(w, t, f"{n}: {w}")
            self.assertIn("AccessRights = AccessRights.None", t)
            self.assertIn("UNCOMPILED_UNVERIFIED", t)
            self.assertEqual(t.count("{"), t.count("}"), n)

    def test_content_requirements(self):
        c = v.all_cbots()
        for k in ("VolumeInUnitsMin", "VolumeInUnitsStep", "LotSize", "PipSize", "TickSize", "SwapLong", "Leverage", "GetEstimatedMargin"):
            self.assertIn(k, c["QuorumStepIndexSpec.cs"])
        for k in ("min=", "median=", "mean=", "p95=", "p99=", "max=", "duration_seconds", "samples=", "LIVE_OBSERVATION", "IsBacktesting", "SPREADOBS"):
            self.assertIn(k, c["QuorumSpreadMonitor.cs"])
        for k in ("GetBars(TimeFrame.Minute5", "FEEDBAR", "forming_bar_excluded=true", "bar_open_UTC"):
            self.assertIn(k, c["QuorumFeedExport.cs"])
        self.assertNotIn("carrier", c["QuorumFeedExport.cs"].split("source=")[0])


class Package(unittest.TestCase):
    def test_zip_is_deterministic_and_complete(self):
        with tempfile.TemporaryDirectory() as d:
            a, b = os.path.join(d, "a.zip"), os.path.join(d, "b.zip")
            pkg.build_zip(a); pkg.build_zip(b)
            self.assertEqual(open(a, "rb").read(), open(b, "rb").read())
            names = {n.split("/", 1)[1] for n in zipfile.ZipFile(a).namelist()}
            self.assertEqual(names, {"QuorumStepIndexSpec.cs", "QuorumSpreadMonitor.cs", "QuorumFeedExport.cs", "compare_feed.py", "summarise_spread.py", "README.md", "SHA256SUMS.txt"})
        self.assertIn("UNCOMPILED_UNVERIFIED", pkg.README)


class FeedCompare(unittest.TestCase):
    def test_identical(self):
        r = cmp_(series(), series(kind="api"))
        self.assertEqual((r["verdict"], r["exact_ohlc_matches"], r["missing_native_candles"], r["missing_public_candles"], r["shared_gaps"]), ("IDENTICAL", 150, 0, 0, 0))

    def test_missing_each_side_and_shared_gap_are_reported_not_filled(self):
        ct, api = series(), series(kind="api")
        t0 = 1796515200
        del ct["candles"][t0 + 300 * 20]
        del api["candles"][t0 + 300 * 30]
        del ct["candles"][t0 + 300 * 40]
        del api["candles"][t0 + 300 * 40]
        r = cmp_(ct, api)
        self.assertEqual((r["missing_native_candles"], r["missing_public_candles"], r["shared_gaps"], r["ohlc_mismatches"]), (1, 1, 1, 0))
        self.assertEqual(r["verdict"], "MATCH_WITH_GAPS")          # never IDENTICAL while any slot is missing
        self.assertEqual(r["expected_timestamps_in_overlap_window"], 150)

    def test_price_differences_in_ticks_per_component(self):
        t0 = 1796515200
        r = cmp_(series(), series(kind="api", bump={t0 + 3000: "0.1", t0 + 6000: "-0.3"}))
        self.assertEqual(r["ohlc_mismatches"], 2)
        self.assertEqual(r["per_component_difference_ticks"]["open"]["max_abs_diff_ticks"], 3)
        self.assertEqual(r["mismatch_evidence"][0]["diff_ticks"]["close"], -1)
        self.assertNotIn(r["verdict"], ("IDENTICAL", "MATCH_WITH_GAPS"))

    def test_offset_detected(self):
        api = series(kind="api")
        ct = series()
        ct["candles"] = {t + 3600: v_ for t, v_ in api["candles"].items()}
        r = cmp_(ct, api)
        self.assertEqual((r["best_offset_minutes"], r["exact_matches_at_best_offset"]), (60, 150))

    def test_small_and_no_overlap(self):
        self.assertEqual(cmp_(series(20), series(20, kind="api"))["verdict"], "INSUFFICIENT_OVERLAP")
        self.assertEqual(cmp_(series(150), series(150, start=1700000000, kind="api"))["verdict"], "NO_OVERLAP")
        self.assertIn("verify feed identity in general", cmp_(series(), series(kind="api"))["gate_note"])

    def test_input_quality_defects_invalidate_the_verdict(self):
        t0 = 1796515200
        for defect in ("invalid", "offgrid", "misaligned", "meta"):
            ct, api = series(), series(kind="api")
            if defect == "invalid":
                o, h, l, c = ct["candles"][t0 + 300]
                ct["candles"][t0 + 300] = (o, h - D("5"), l, c)
            elif defect == "offgrid":
                o, h, l, c = ct["candles"][t0 + 300]
                ct["candles"][t0 + 300] = (o + D("0.05"), h + D("0.05"), l, c)
            elif defect == "misaligned":
                ct["candles"][t0 + 301] = ct["candles"][t0 + 300]
            else:
                ct["meta"]["timeframe"] = "M15"
            self.assertEqual(cmp_(ct, api)["verdict"], "INVALID_INPUT", defect)

    def test_duplicates_malformed_and_wrong_public_metadata(self):
        with tempfile.TemporaryDirectory() as d:
            log = os.path.join(d, "l.txt")
            open(log, "w").write("FEEDINFO kind=NATIVE_CTRADER_BARS timeframe=M5 is_backtesting=False closed_candles_only=true forming_bar_excluded=true\n"
                                 "FEEDBAR 2026-12-06T00:00:00Z 1 2 0.5 1.5\nFEEDBAR 2026-12-06T00:00:00Z 1 2 0.5 1.5\nFEEDBAR 2026-12-06T00:00:00Z 1 2 0.6 1.5\nFEEDBAR garbage\n")
            s = cf.load_ctrader(log)
        self.assertEqual((len(s["candles"]), len(s["duplicates_identical"]), len(s["duplicates_conflicting"]), len(s["malformed"])), (1, 1, 1, 1))
        self.assertEqual(s["candles"][1796515200], (D("1"), D("2"), D("0.5"), D("1.5")))      # first record kept, conflict reported
        api = series(kind="api")
        api["meta"] = {"symbol": "stpRNG2", "granularity": 900, "style": "candles"}
        r = cmp_(series(), api)
        self.assertEqual(r["verdict"], "INVALID_INPUT")
        self.assertEqual(len(r["metadata_findings"]), 2)

    def test_loaders(self):
        with tempfile.TemporaryDirectory() as d:
            log, js, cs = (os.path.join(d, x) for x in ("l.txt", "a.json", "a.csv"))
            open(log, "w").write("FEEDINFO x\nFEEDBAR 2026-12-06T00:00:00Z 1 2 0.5 1.5\nnoise\n")
            self.assertEqual(cf.load_ctrader(log)["candles"], {1796515200: (D("1"), D("2"), D("0.5"), D("1.5"))})
            json.dump({"echo_req": {"ticks_history": "stpRNG", "granularity": 300, "style": "candles"}, "candles": [{"epoch": 1796515200, "open": 1, "high": 2, "low": 0.5, "close": 1.5}]}, open(js, "w"))
            open(cs, "w").write("time,open,high,low,close\n2026-12-06T00:00:00Z,1,2,0.5,1.5\n")
            self.assertEqual(cf.load_api(js)["candles"], cf.load_api(cs)["candles"])
            self.assertEqual(cf.load_api(js)["meta"]["symbol"], "stpRNG")


class SpreadSummary(unittest.TestCase):
    def test_statistics_match_definitions(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.txt")
            vals = [1.0] * 90 + [2.0] * 8 + [5.0, 9.0]
            with open(p, "w") as f:
                for i, x in enumerate(vals):
                    f.write(f"SPREADOBS 2026-12-10T08:{i // 60:02d}:{i % 60:02d}.000Z 7310 {7310 + x / 10} {x / 10} {x}\n")
            r = ss.summarise(ss.parse(p))
        self.assertEqual((r["samples"], r["min"], r["median"], r["p95"], r["p99"], r["max"]), (100, 1.0, 1.0, 2.0, 5.0, 9.0))
        self.assertAlmostEqual(r["mean"], 1.2, places=6)
        self.assertEqual(r["evidence_type"], "LIVE_OBSERVATION")
        self.assertTrue(r["limitations"])

    def test_no_samples(self):
        self.assertEqual(ss.summarise([])["verdict"], "NO_SAMPLES")


class DerivSupportEvidence(unittest.TestCase):
    def _db(self):
        d = SqliteD1()
        d.query("CREATE TABLE lab_control(k TEXT PRIMARY KEY, v TEXT, updated_at INTEGER, updated_by TEXT)")
        return d

    def test_append_only_idempotent_and_no_gate_opens(self):
        d = self._db()
        spec.seed(d, 100)
        self.assertEqual(spec.seed(d, 200), 0)
        rows = {r["field"]: r["status"] for r in d.query("SELECT field,status FROM lab_instrument_evidence WHERE source=?", [spec.SUPPORT_SOURCE])}
        self.assertEqual(rows["volume_increment_0_01_lots"], "SUPPORT_NOT_CONFIRMED")
        self.assertEqual(rows["account_leverage"], "TERMINAL_OBSERVED_NOT_CONFIRMED")
        self.assertEqual(rows["public_api_ctrader_feed_equivalence"], "UNVERIFIED")
        self.assertEqual(rows["historical_spread_distribution"], "SUPPORT_UNAVAILABLE")
        self.assertNotIn("VERIFIED", set(rows.values()))   # support statements never verify anything
        st = spec.execution_status(d, spec.SYMBOL, "DERIV_PUBLIC")
        self.assertFalse(st["verified"])
        self.assertEqual(set(st["missing"]), set(spec.REQUIRED_VERIFICATIONS))  # owner terminal evidence predates provider scoping: its VERIFIED rows carry no provider/account scope, so none applies (fail closed) until re-recorded with a scope
        with self.assertRaises(Exception):
            d.query("DELETE FROM lab_instrument_evidence WHERE source=?", [spec.SUPPORT_SOURCE])

    def test_derived_values(self):
        r = {x[0]: x[1] for x in spec.support_records()}
        self.assertAlmostEqual(r["margin_formula_check_usd_0_1_lot"], 0.73101, places=5)
        self.assertAlmostEqual(r["swap_per_day_usd_0_1_lot_at_ticket_ask"], -0.20306, places=5)


class TerminalEvidence(unittest.TestCase):
    def _db(self):
        d = SqliteD1()
        d.query("CREATE TABLE lab_control(k TEXT PRIMARY KEY, v TEXT, updated_at INTEGER, updated_by TEXT)")
        spec.seed(d, 100)
        return d

    def test_recorded_append_only_idempotent_and_scoped(self):
        from quorum import step_index_terminal as tm
        d = self._db()
        self.assertEqual(tm.seed(d, 200), 0)
        rows = {r["field"]: r for r in d.query("SELECT field,status,note,recorded_by FROM lab_instrument_evidence WHERE source=?", [tm.SOURCE])}
        self.assertEqual(rows["volume_in_units_step"]["status"], "TERMINAL_OBSERVED_LIVE")
        self.assertEqual(rows["spread_live_smoke_test"]["status"], "LIVE_SMOKE_TEST")
        self.assertIn("ACCOUNT figure", rows["leverage_scope"]["note"])
        self.assertIn("DEMO", rows["account_specifications"]["note"])
        verified = {f for f, r in rows.items() if r["status"] == "VERIFIED"}
        self.assertEqual(verified, {"volume_step", "account_specifications"})
        for f in ("spread_distribution_status", "swap_convention_and_timezone_status", "feed_identity_status"):
            self.assertEqual(rows[f]["status"], "UNVERIFIED")
        with self.assertRaises(Exception):
            d.query("UPDATE lab_instrument_evidence SET status='VERIFIED' WHERE field='feed_identity_status'")

    def test_gate_stays_closed_with_three_items_pending(self):
        st = spec.execution_status(self._db(), spec.SYMBOL, "DERIV_PUBLIC")
        self.assertEqual((st["verified"], st["provisional"]), (False, True))
        self.assertEqual(set(st["missing"]), set(spec.REQUIRED_VERIFICATIONS))  # owner terminal evidence predates provider scoping: its VERIFIED rows carry no provider/account scope, so none applies (fail closed) until re-recorded with a scope

    def test_reconciles_with_the_execution_model(self):
        from quorum import step_index_terminal as tm
        for f, v, s, n in tm.reconcile():
            self.assertNotEqual(s, "CONSISTENCY_FLAG", f)
        self.assertEqual(tm.TERMINAL["pip_size"], spec.PIP)
        self.assertEqual(tm.TERMINAL["derived_volume_step_lots"], tm.TERMINAL["volume_in_units_step"] / tm.TERMINAL["lot_size_units"])


class PublicDocsEvidence(unittest.TestCase):
    def test_swap_public_docs_recorded_but_nothing_verified(self):
        from quorum import step_index_terminal as tm
        d = SqliteD1()
        d.query("CREATE TABLE lab_control(k TEXT PRIMARY KEY, v TEXT, updated_at INTEGER, updated_by TEXT)")
        spec.seed(d, 100)
        self.assertEqual(tm.seed(d, 200), 0)
        rows = {r["field"]: r["status"] for r in d.query("SELECT field,status FROM lab_instrument_evidence WHERE source=?", [tm.PUBLIC_DOCS_SOURCE])}
        self.assertEqual(rows["public_swap_formula"], "PUBLIC_DOCS_CONSISTENT")
        self.assertEqual(rows["public_page_conflict"], "CONFLICTING_GENERIC_PAGE")
        self.assertEqual(rows["terminal_swap_time_display_zone"], "UNVERIFIED")
        self.assertNotIn("VERIFIED", set(rows.values()))
        self.assertIn("swap_convention_and_timezone", spec.execution_status(d, spec.SYMBOL, "DERIV_PUBLIC")["missing"])


class FeedEvidence(unittest.TestCase):
    def test_recorded_unreviewed_and_never_verified(self):
        from quorum import step_index_terminal as tm
        d = SqliteD1()
        d.query("CREATE TABLE lab_control(k TEXT PRIMARY KEY, v TEXT, updated_at INTEGER, updated_by TEXT)")
        spec.seed(d, 100)
        self.assertEqual(tm.seed(d, 200), 0)
        rows = {r["field"] + "|" + r["status"]: r for r in d.query("SELECT field,status,value FROM lab_instrument_evidence")}
        self.assertIn("native_export_file|OWNER_REPORTED_UNREVIEWED", rows)
        self.assertIn("7530423f", rows["native_export_file|OWNER_REPORTED_UNREVIEWED"]["value"])
        self.assertIn("public_candles_present_in_native_window|QUORUM_D1_OBSERVED", rows)
        self.assertIn("public_api_underlying_symbol|PUBLIC_API_OBSERVED", rows)
        self.assertIn("correction_implied_ask|CORRECTION", rows)
        self.assertIn("ask_at_spec_read|TERMINAL_OBSERVED_LIVE", rows)
        import json as _j
        cmp_ = _j.loads(rows["native_vs_public_ohlc_comparison|QUORUM_D1_OBSERVED"]["value"])
        self.assertEqual((cmp_["common_timestamps"], cmp_["exact_ohlc_matches"], cmp_["ohlc_mismatches"], cmp_["missing_native"], cmp_["missing_public"]), (2000, 1966, 34, 3, 0))
        self.assertTrue(cmp_["verdict"].startswith("DIFFERENT"))
        self.assertIn("native_export_file_reviewed|QUORUM_REPRODUCED", rows)
        self.assertIn("native_missing_slots_confirmed|QUORUM_REPRODUCED", rows)
        ana = _j.loads(rows["native_public_difference_analysis|QUORUM_D1_OBSERVED"]["value"])
        self.assertEqual((ana["one_tick_boundary_effects"]["candles"] + ana["large_differences_ge_3_ticks"]["candles"]), 34)
        self.assertEqual(ana["separately_qualified_native_dataset"]["verdict"], "QUALIFIED_TAIL_ONLY")
        imp = _j.loads(rows["native_dataset_import|QUORUM_D1_OBSERVED"]["value"])
        self.assertEqual((imp["provider"], imp["bars"], imp["assessment_at_import"]["qualified_bars"], len(imp["missing_slots_preserved"])), ("CTRADER_DERIV_DEMO_NATIVE", 2000, 1418, 3))
        self.assertNotIn("feed_identity|VERIFIED", rows)
        self.assertIn("feed_identity", spec.execution_status(d, spec.SYMBOL, "DERIV_PUBLIC")["missing"])


class SpreadEvidence(unittest.TestCase):
    def test_spread_distribution_verified_as_scoped_observation_and_other_gates_stay_closed(self):
        import json as _j
        d = SqliteD1()
        d.query("CREATE TABLE lab_control(k TEXT PRIMARY KEY, v TEXT, updated_at INTEGER, updated_by TEXT)")
        spec.seed(d, 100)
        rows = d.query("SELECT field,status,value,note,source FROM lab_instrument_evidence WHERE field IN ('spread_distribution','spread_24h_distribution','spread_log_anomalies','spread_log_file')")
        by = {(r["field"], r["status"]): r for r in rows}
        v = by[("spread_distribution", "VERIFIED")]
        self.assertIn("NOT a broker-guaranteed", _j.loads(v["value"])["scope"])
        self.assertIn("Not a fixed-spread guarantee", v["note"])
        self.assertEqual(_j.loads(v["value"])["samples"], 88211)
        dist = _j.loads(by[("spread_24h_distribution", "OBSERVED_24H")]["value"])
        self.assertEqual((dist["distribution_pips"], dist["zero_or_negative"], dist["weekend_covered"]), ({"1": 88211}, 0, False))
        an = _j.loads(by[("spread_log_anomalies", "QUORUM_REPRODUCED")]["value"])
        self.assertEqual((an["missing_initial_observations"], an["out_of_order_timestamps"]), (7, 5))
        st = spec.execution_status(d, spec.SYMBOL, "DERIV_PUBLIC")
        self.assertEqual(set(st["missing"]), set(spec.REQUIRED_VERIFICATIONS))  # owner terminal evidence predates provider scoping: its VERIFIED rows carry no provider/account scope, so none applies (fail closed) until re-recorded with a scope
        self.assertFalse(st["verified"])
        self.assertEqual(spec.STRESS_SPREAD_PIPS, (2, 3, 5))       # conservative stress scenarios retained
        self.assertTrue(any(r["field"] == "native_vs_public_ohlc_comparison" for r in d.query("SELECT field FROM lab_instrument_evidence")))


class TimezoneEvidence(unittest.TestCase):
    def test_timezone_reconciles_but_swap_stays_pending(self):
        import json as _j
        d = SqliteD1()
        d.query("CREATE TABLE lab_control(k TEXT PRIMARY KEY, v TEXT, updated_at INTEGER, updated_by TEXT)")
        spec.seed(d, 100)
        by = {(r["field"], r["status"]): r for r in d.query("SELECT field,status,value FROM lab_instrument_evidence")}
        rec = _j.loads(by[("rollover_display_reconciliation", "DERIVED_CONSISTENT")]["value"])
        self.assertEqual((rec["winter_rollover_in_utc_plus_8"], rec["observed_equals_derived"], rec["summer_rollover_in_utc_plus_8"].split()[0]), ("05:59", True, "04:59"))
        self.assertIn(("terminal_display_time_zone", "OWNER_REPORTED_UNREVIEWED"), by)
        a = _j.loads(by[("swap_convention_and_timezone_assessment", "UNVERIFIED")]["value"])
        self.assertTrue(any("no swap charge" in x for x in a["remaining"]))
        self.assertNotIn(("swap_convention_and_timezone", "VERIFIED"), by)
        self.assertIn("swap_convention_and_timezone", spec.execution_status(d, spec.SYMBOL, "DERIV_PUBLIC")["missing"])


class SpreadMonitor24h(unittest.TestCase):
    def test_histogram_summary_is_exact_and_memory_is_bounded(self):
        import random
        random.seed(1)
        vals = [random.choice([1.0] * 95 + [2.0] * 4 + [7.5]) for _ in range(86400)]
        h = {}
        for x in vals:
            h[x] = h.get(x, 0) + 1
        self.assertLessEqual(len(h), 3)
        r = ss.stats_from_hist(h)
        s = sorted(vals)
        import math
        self.assertEqual(r["samples"], 86400)
        for q, k in ((95, "p95"), (99, "p99")):
            self.assertEqual(r[k], s[math.ceil(q / 100 * 86400) - 1])
        self.assertEqual((r["min"], r["max"], r["median"]), (s[0], s[-1], s[43199] if False else (s[43199] + s[43200]) / 2))
        self.assertAlmostEqual(r["mean"], sum(vals) / len(vals), places=5)

    def test_latest_histogram_block_is_used_and_log_volume_is_small(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.txt")
            with open(p, "w") as f:
                f.write("SPREADHIST kind=INTERIM seq=1 pips=1 count=10\nSPREADHIST kind=INTERIM seq=2 pips=1 count=15\nSPREADHIST kind=INTERIM seq=2 pips=2 count=5\n")
            h, b = ss.parse_hist(p)
        self.assertEqual((b, h), ((2, "INTERIM"), {1.0: 15, 2.0: 5}))

    def test_cbot_has_no_truncation_path(self):
        t = v.spread_cbot()
        self.assertNotIn("MaxSamples", t)
        self.assertNotIn("List<double>", t)
        self.assertIn("SortedDictionary<long, long>", t)
        self.assertIn("max_gap_seconds", t)
        self.assertIn("kind=\" + kind + \" seq=", t)


if __name__ == "__main__":
    unittest.main()
