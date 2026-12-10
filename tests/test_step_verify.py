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


def series(n=150, start=1796515200, bump=None):
    out = {}
    for i in range(n):
        t = start + 300 * i
        o = 7300 + i * 0.1
        out[t] = (o, o + 0.5, o - 0.4, o + 0.1)
    if bump:
        for t, d in bump.items():
            out[t] = tuple(x + d for x in out[t])
    return out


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
        r = cf.compare(series(), series())
        self.assertEqual((r["verdict"], r["exact_ohlc_matches"], r["missing_from_ctrader"], r["missing_from_api"]), ("IDENTICAL", 150, 0, 0))

    def test_missing_and_differences_are_reported_not_filled(self):
        ct, api = series(), series(bump={1796515200 + 300 * 10: 0.1})
        del ct[1796515200 + 300 * 20]
        del api[1796515200 + 300 * 30]
        r = cf.compare(ct, api)
        self.assertEqual((r["missing_from_ctrader"], r["missing_from_api"], r["candles_with_price_differences"]), (1, 1, 1))
        self.assertNotEqual(r["verdict"], "IDENTICAL")
        self.assertAlmostEqual(r["price_difference_stats"]["open"]["max_abs_diff"], 0.1)

    def test_offset_detected(self):
        api = series()
        ct = {t + 3600: v_ for t, v_ in api.items()}
        r = cf.compare(ct, api)
        self.assertEqual(r["best_offset_minutes"], 60)
        self.assertEqual(r["exact_matches_at_best_offset"], 150)

    def test_small_overlap_is_insufficient_and_no_overlap_reported(self):
        self.assertEqual(cf.compare(series(20), series(20))["verdict"], "INSUFFICIENT_OVERLAP")
        self.assertEqual(cf.compare(series(150), series(150, start=1700000000))["verdict"], "NO_OVERLAP")
        self.assertIn("feed identity", cf.compare(series(), series())["gate_note"])

    def test_loaders(self):
        with tempfile.TemporaryDirectory() as d:
            log, js, cs = (os.path.join(d, x) for x in ("l.txt", "a.json", "a.csv"))
            open(log, "w").write("FEEDINFO x\nFEEDBAR 2026-12-06T00:00:00Z 1 2 0.5 1.5\nnoise\n")
            self.assertEqual(cf.load_ctrader(log), {1796515200: (1.0, 2.0, 0.5, 1.5)})
            json.dump({"candles": [{"epoch": 1796515200, "open": 1, "high": 2, "low": 0.5, "close": 1.5}]}, open(js, "w"))
            open(cs, "w").write("time,open,high,low,close\n2026-12-06T00:00:00Z,1,2,0.5,1.5\n")
            self.assertEqual(cf.load_api(js), cf.load_api(cs))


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
        st = spec.execution_status(d)
        self.assertFalse(st["verified"])
        self.assertEqual(set(st["missing"]), {"spread_distribution", "swap_convention_and_timezone", "feed_identity"})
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
        st = spec.execution_status(self._db())
        self.assertEqual((st["verified"], st["provisional"]), (False, True))
        self.assertEqual(set(st["missing"]), {"spread_distribution", "swap_convention_and_timezone", "feed_identity"})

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
        self.assertIn("swap_convention_and_timezone", spec.execution_status(d)["missing"])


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
