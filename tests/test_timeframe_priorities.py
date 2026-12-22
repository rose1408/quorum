import json
import unittest
from quorum.daily_report import gather, render, blockers, research_readiness, PRIORITY, MIN_BARS
from quorum.lab_runner import TARGETS, SLOW_TARGETS, DERIVED_DEFER, DEFER_MAX_SECONDS, M5_FRESH_SECONDS
from tests.test_daily_report import db, _utc

B, D = "BIQUOTE_AGGREGATE", "DERIV_PUBLIC"
AS_OF = _utc(2026, 12, 22, 0, 55)


def stream(sym, prov, tf, q, bars=None, unresolved=0, collector="ONLINE", last=True, verdict="auto", kinds=None, derived=False):
    if verdict == "auto":
        verdict = None if q is None else ("QUALIFIED" if q >= MIN_BARS and not unresolved else "QUALIFIED_TAIL_ONLY" if q >= MIN_BARS else "NOT_QUALIFIED")
    return {"symbol": sym, "provider": prov, "tf": tf, "last_candle": _utc(2026, 12, 22, 4, 0) if last else None, "qualified": q, "bars": bars if bars is not None else q,
            "verdict": verdict, "reason": "x", "gaps": unresolved, "unresolved": unresolved, "classes": kinds or {}, "kinds": kinds or {}, "collector": collector,
            "derived_from": 300 if derived else None}


def strat(sym, prov, tf, tick=False, qty=False, latest=None):
    return {"artifact_id": f"{sym}{tf}", "symbol": sym, "provider": prov, "tf": tf, "name": "x", "tick_size": tick, "qty_step": qty, "latest": latest}


def facts(streams, strategies=(), errors=None, **kw):
    f = gather(db(), AS_OF)
    f["streams"] = streams
    f["strategy_status"] = list(strategies)
    f["stream_errors"] = errors if errors is not None else {}
    f["workers"] = [{"id": "lab-runner", "status": "RUNNING", "age": 30}, {"id": "github-news-collector", "status": "ONLINE", "age": 60}]
    f["collection_errors_24h"] = 0
    f["unavailable"] = []
    f.update(kw)
    return f


def by_sym(f):
    return {m["symbol"]: m for m in research_readiness(f)}


def row(f, sym, tf):
    return [r for r in by_sym(f)[sym]["rows"] if r["tf"] == tf][0]


class Selection(unittest.TestCase):
    def test_owner_order(self):
        self.assertEqual(PRIORITY, {"XAUUSD": (900, 300), "US30": (300, 900), "BTCUSD": (300, 900), "STEP_INDEX": (300, 900)})

    def test_gold_m15_data_ready_but_account_details_missing_is_not_fully_eligible(self):
        f = facts([stream("XAUUSD", B, 300, 737, 4582, 4), stream("XAUUSD", B, 900, 1030, 1633, 3)], [strat("XAUUSD", B, 300), strat("XAUUSD", B, 900)])
        r = row(f, "XAUUSD", 900)
        self.assertTrue(r["enough"] and r["data_ok"])          # data fine
        self.assertFalse(r["full"])                            # execution details missing
        m = by_sym(f)["XAUUSD"]
        self.assertEqual((m["primary"], m["secondary"], m["primary_ready"]), (900, 300, False))
        text = render(f)
        self.assertIn("15-minute chart preferred, but not ready for research yet", text)
        self.assertIn("uploaded strategy: account tick size not recorded", text)

    def test_gold_m15_becomes_primary_when_tick_size_and_quantity_step_are_recorded(self):
        f = facts([stream("XAUUSD", B, 300, 737, 4582, 4), stream("XAUUSD", B, 900, 1030, 1633, 3)], [strat("XAUUSD", B, 900, True, True)])
        m = by_sym(f)["XAUUSD"]
        self.assertEqual((m["primary"], m["primary_ready"]), (900, True))
        self.assertIn("recommended main chart 15-minute", render(f))

    def test_tick_size_without_quantity_step_is_not_ready(self):
        f = facts([stream("XAUUSD", B, 900, 1030, 1633, 3)], [strat("XAUUSD", B, 900, True, False)])
        self.assertFalse(row(f, "XAUUSD", 900)["full"])
        self.assertIn("tick size recorded; order-quantity step not recorded", render(f))

    def test_a_strategy_on_another_chart_or_feed_gives_no_credit(self):
        f = facts([stream("XAUUSD", B, 900, 1030, 1633, 3)], [strat("XAUUSD", B, 300, True, True), strat("XAUUSD", "DERIV_PUBLIC", 900, True, True)])
        self.assertEqual(row(f, "XAUUSD", 900)["paths"], [])
        self.assertFalse(row(f, "XAUUSD", 900)["full"])
        self.assertIn("no strategy or idea search runs on this chart", render(f))

    def test_us30_prefers_m5_and_m15_has_no_research_path(self):
        f = facts([stream("US30", B, 300, 332, 4581, 7), stream("US30", B, 900, 1200, 1500, collector="NONE", last=False, derived=True)])
        r15 = row(f, "US30", 900)
        self.assertTrue(r15["data_ok"])
        self.assertFalse(r15["full"])                          # nothing runs on a 15-minute US30 chart, so the report must not call it eligible
        self.assertEqual(by_sym(f)["US30"]["primary"], 300)

    def test_us30_m5_idea_searches_are_eligible_when_the_data_passes(self):
        f = facts([stream("US30", B, 300, 1100, 4581, 3), stream("US30", B, 900, 100, 1500, collector="NONE", last=False, derived=True)])
        self.assertTrue(row(f, "US30", 300)["full"])
        self.assertEqual(by_sym(f)["US30"]["primary"], 300)

    def test_step_index_needs_a_verified_cost(self):
        s = stream("STEP_INDEX", D, 300, 7496, 7496, verdict="QUALIFIED")
        s["cost_verified"] = False
        self.assertFalse(row(facts([s]), "STEP_INDEX", 300)["full"])
        s["cost_verified"] = True
        self.assertTrue(row(facts([s]), "STEP_INDEX", 300)["full"])

    def test_providers_are_never_mixed(self):
        f = facts([stream("STEP_INDEX", "DERIV_CTRADER_DEMO", 300, 5000), stream("STEP_INDEX", D, 300, 100)])
        self.assertEqual([r["qualified"] for r in by_sym(f)["STEP_INDEX"]["rows"]], [100])


class DataGate(unittest.TestCase):
    def test_a_count_of_1000_is_not_enough_without_the_verdict(self):
        f = facts([stream("US30", B, 300, 5000, 6000, 2, verdict="NOT_QUALIFIED")])
        r = row(f, "US30", 300)
        self.assertTrue(r["enough"])
        self.assertFalse(r["data_ok"])
        self.assertFalse(r["full"])
        self.assertIn("data check not passed", render(f))

    def test_exactly_the_minimum_counts_and_one_short_does_not(self):
        self.assertTrue(row(facts([stream("US30", B, 300, MIN_BARS)]), "US30", 300)["data_ok"])
        self.assertFalse(row(facts([stream("US30", B, 300, MIN_BARS - 1)]), "US30", 300)["enough"])

    def test_tail_only_verdict_is_allowed_and_described_as_the_clean_stretch(self):
        f = facts([stream("BTCUSD", B, 300, 1350, 5680, 4, verdict="QUALIFIED_TAIL_ONLY")])
        r = row(f, "BTCUSD", 300)
        self.assertTrue(r["data_ok"] and r["tail_only"])
        self.assertIn("data check passed on the clean stretch since the last unresolved gap", render(f))

    def test_a_live_revision_conflict_holds_the_data_back_even_with_a_good_verdict(self):
        for verdict in ("QUALIFIED", "QUALIFIED_TAIL_ONLY"):
            f = facts([stream("BTCUSD", B, 300, 1350, 5680, 4, verdict=verdict, collector="DATA_REVISION_CONFLICT")])
            r = row(f, "BTCUSD", 300)
            self.assertTrue(r["held"] and not r["data_ok"] and not r["full"], verdict)
            self.assertIn("revision conflict is unresolved (data held back)", render(f))

    def test_a_conflict_in_the_report_permits_only_the_independently_qualified_tail(self):
        tail = facts([stream("BTCUSD", B, 300, 1350, 5680, 4, verdict="QUALIFIED_TAIL_ONLY", kinds={"DATA_REVISION_CONFLICT": 1})])
        self.assertTrue(row(tail, "BTCUSD", 300)["data_ok"])
        self.assertIn("only the clean stretch after it is used", render(tail))
        whole = facts([stream("BTCUSD", B, 300, 1350, 5680, 4, verdict="QUALIFIED", kinds={"DATA_REVISION_CONFLICT": 1})])
        self.assertFalse(row(whole, "BTCUSD", 300)["data_ok"])

    def test_unknown_status_is_never_eligible(self):
        f = facts([stream("XAUUSD", B, 900, None, bars=None)], [strat("XAUUSD", B, 900, True, True)], errors={"XAUUSD:BIQUOTE_AGGREGATE:900": True})
        r = row(f, "XAUUSD", 900)
        self.assertTrue(r["unknown"] and not r["full"] and not r["not_assessed"])
        self.assertIn("status unavailable right now", render(f))


class QueryFailures(unittest.TestCase):
    @staticmethod
    def NEW():
        return stream("US30", B, 900, None, bars=None, collector="NONE", last=False)

    def test_a_chart_whose_queries_worked_and_found_nothing_is_not_assessed_yet_not_an_outage(self):
        f = facts([stream("US30", B, 300, 332, 4581, 7), self.NEW()], errors={"US30:BIQUOTE_AGGREGATE:300": False, "US30:BIQUOTE_AGGREGATE:900": False})
        self.assertEqual([b for b in blockers(f) if "unavailable" in b], [])
        text = render(f)
        self.assertIn("not assessed yet", text)
        self.assertNotIn("qualification status unavailable", text)

    def test_a_failed_query_for_that_chart_is_an_outage_even_if_the_symbol_has_other_good_queries(self):
        f = facts([stream("US30", B, 300, 332, 4581, 7), self.NEW()], errors={"US30:BIQUOTE_AGGREGATE:300": False, "US30:BIQUOTE_AGGREGATE:900": True})
        self.assertTrue(any("US30: qualification status unavailable" in b for b in blockers(f)))
        self.assertIn("status unavailable right now", render(f))
        self.assertTrue(row(f, "US30", 900)["unknown"])
        self.assertFalse(row(f, "US30", 900)["not_assessed"])

    def test_a_failed_candle_query_is_an_outage_without_a_per_chart_record(self):
        f = facts([self.NEW()], errors=None)
        del f["stream_errors"]
        f["unavailable"] = ["candles:US30"]
        self.assertTrue(row(f, "US30", 900)["unknown"])
        self.assertTrue(any("qualification status unavailable" in b for b in blockers(f)))

    def test_gather_flags_a_failing_query_per_chart(self):
        g = gather(db(), AS_OF)          # the test database has no quality table: every chart's quality query fails
        self.assertTrue(all(g["stream_errors"].values()))
        self.assertTrue(any(b.endswith("qualification status unavailable") for b in blockers(g)))


class FailedInputsNeverMakeAChartFullyEligible(unittest.TestCase):
    def good(self, **kw):
        return facts([stream("XAUUSD", B, 900, 1030, 1633, 0)], [strat("XAUUSD", B, 900, True, True)], **kw)

    def test_baseline_is_fully_eligible(self):
        self.assertTrue(row(self.good(), "XAUUSD", 900)["full"])

    def test_unreadable_collector_status_blocks_it(self):
        f = self.good()
        f["streams"][0]["collector"] = "UNAVAILABLE"          # a revision conflict could be hiding behind the failed read
        r = row(f, "XAUUSD", 900)
        self.assertTrue(r["data_ok"] and not r["full"] and r["inputs_unavailable"])
        self.assertIn("some inputs could not be read right now", render(f))
        self.assertNotIn("recommended main chart 15-minute", render(f))

    def test_failed_chart_query_blocks_it_even_with_a_stored_quality_report(self):
        f = self.good(errors={"XAUUSD:BIQUOTE_AGGREGATE:900": True})
        self.assertFalse(row(f, "XAUUSD", 900)["full"])

    def test_unreadable_strategy_list_blocks_it(self):
        f = self.good()
        f["unavailable"] = ["strategy_list"]
        self.assertFalse(row(f, "XAUUSD", 900)["full"])
        self.assertFalse(by_sym(f)["XAUUSD"]["primary_ready"])

    def test_gather_with_failing_queries_never_reports_a_full_chart(self):
        g = gather(db(), AS_OF)
        self.assertFalse(any(r["full"] for m in research_readiness(g) for r in m["rows"]))


class Derived(unittest.TestCase):
    def test_a_derived_claim_needs_the_verified_evidence_from_96(self):
        ok = facts([stream("US30", B, 300, 332, 4581, 7), stream("US30", B, 900, 110, 1500, collector="NONE", last=False, derived=True)])
        self.assertIn("Built from complete 5-minute bars (verified, nothing interpolated)", render(ok))
        bad = facts([stream("US30", B, 300, 332, 4581, 7), stream("US30", B, 900, 110, 1500, collector="NONE", last=False, derived=False)])
        t = render(bad)
        sec = t.split("RESEARCH PRIORITIES")[1].split("WHAT THE RESEARCH DID")[0]
        self.assertNotIn("Built from complete 5-minute bars", sec)
        self.assertIn("no verified aggregation from another chart is on record", sec)

    def test_the_gather_path_uses_the_strict_evidence_rule(self):
        d = db()
        from quorum.lab_runner import STRATEGY_SCHEMA
        for ddl in STRATEGY_SCHEMA:
            d.query(ddl)
        good = {"bars": 110, "qualified_bars": 110, "verdict": "NOT_QUALIFIED", "reason": "x", "gap_total": 0, "unresolved_total": 0, "classes": {},
                "derived_from": {"method": "M5_TO_M15_ALL_CONSTITUENTS_REQUIRED", "interpolated": 0}}
        d.query("CREATE TABLE IF NOT EXISTS quorum_collectors(symbol TEXT,provider TEXT,timeframe_seconds INTEGER,last_candle_epoch INTEGER,last_success_at INTEGER,"
                "last_attempt_at INTEGER,status TEXT,failure_count INTEGER)")
        d.query("INSERT INTO lab_quality_reports(dataset_key,bucket,report_json,created_at) VALUES ('US30:BIQUOTE_AGGREGATE:900',1,?,1)", [json.dumps(good)])
        self.assertEqual(row(gather(d, AS_OF), "US30", 900)["derived_verified"], True)
        d.query("UPDATE lab_quality_reports SET report_json=?", [json.dumps(dict(good, derived_from={"method": "M5_TO_M30_ALL_CONSTITUENTS_REQUIRED", "interpolated": 0}))])
        self.assertEqual(row(gather(d, AS_OF), "US30", 900)["derived_verified"], False)


class RecommendationVersusScheduling(unittest.TestCase):
    def test_the_report_says_it_does_not_schedule_anything_and_scheduling_is_unchanged(self):
        text = render(facts([stream("XAUUSD", B, 900, 1030, 1633, 3)], [strat("XAUUSD", B, 900, True, True)]))
        self.assertIn("This is a recommendation only; it does not start, stop or reorder any research.", text)
        from quorum.lab_runner import DISCOVERY_MARKETS
        self.assertEqual(len(DISCOVERY_MARKETS), 4)             # the idea searches still run on the same four markets, on 5-minute charts only

    def test_gather_reads_execution_details_and_the_latest_result_per_strategy(self):
        from quorum.lab_runner import STRATEGY_SCHEMA
        from quorum.lab_jobs import SCHEMA as JOB_SCHEMA
        d = db()
        for ddl in STRATEGY_SCHEMA + JOB_SCHEMA:
            d.query(ddl)
        d.query("CREATE TABLE IF NOT EXISTS lab_control(k TEXT PRIMARY KEY, v TEXT)")
        d.query("INSERT INTO lab_strategies VALUES ('a1','a1','','n.pine','pine','h','src','XAUUSD','BIQUOTE_AGGREGATE',900,1,'t')")
        d.query("INSERT INTO lab_strategies VALUES ('a2','a2','','m.pine','pine','h2','src2','XAUUSD','BIQUOTE_AGGREGATE',300,1,'t')")
        cols = [c["name"] for c in d.query("PRAGMA table_info(lab_control)")]
        mk = lambda k, v: d.query(f"INSERT INTO lab_control({cols[0]},{cols[1]}" + "".join("," + c for c in cols[2:]) + ") VALUES (?,?" + ",0" * (len(cols) - 2) + ")", [k, v])
        mk("strategy_profile:a1", "P1")
        mk("instrument:XAUUSD:BIQUOTE_AGGREGATE:P1", json.dumps({"mintick": 0.01, "qty_step": 0.01, "provenance": "owner", "verification_status": "OWNER_REPORTED"}))
        for i, (aid, st, t) in enumerate((("a1", "INSTRUMENT_METADATA_REQUIRED", 10), ("a1", "DATA_NOT_QUALIFIED", 20), ("a2", "INSTRUMENT_METADATA_REQUIRED", 15))):
            d.query("INSERT INTO lab_jobs(job_id,kind,idem_key,params_json,status,created_at,updated_at,result_json) VALUES (?,?,?,?,?,?,?,?)",
                    [f"j{i}", "RESEARCH_ROUND", f"k{i}", json.dumps({"artifact_id": aid}), "DONE", 1, t, json.dumps({"status": st})])
        got = {x["artifact_id"]: x for x in gather(d, AS_OF)["strategy_status"]}
        self.assertEqual((got["a1"]["tick_size"], got["a1"]["qty_step"], got["a1"]["latest"]), (True, True, "DATA_NOT_QUALIFIED"))     # newest result wins, metadata read from the records
        self.assertEqual((got["a2"]["tick_size"], got["a2"]["latest"]), (False, "INSTRUMENT_METADATA_REQUIRED"))

    def test_an_older_metadata_blocker_is_not_reported_after_the_details_were_recorded(self):
        f = facts([stream("XAUUSD", B, 900, 1030, 1633, 3)], [strat("XAUUSD", B, 900, True, True, latest="INSTRUMENT_METADATA_REQUIRED")])
        self.assertTrue(row(f, "XAUUSD", 900)["full"])           # the records are authoritative; the latest result is shown as context only


class Scheduling(unittest.TestCase):
    def test_new_derived_m15_targets_run_on_slow_cadences_only(self):
        for t in (("US30", B, 900), ("BTCUSD", B, 900)):
            self.assertIn(t, TARGETS)
            self.assertEqual(SLOW_TARGETS[t], 12)
        self.assertNotIn(("XAUUSD", B, 900), SLOW_TARGETS)
        self.assertEqual(DERIVED_DEFER, {("US30", B, 900), ("BTCUSD", B, 900)})

    def test_slow_boundaries(self):
        from tests.test_lab_runner import make
        d1, clk, r = make()

        def keys(hour):
            clk.t = hour * 3600
            r.tick()
            return {x["idem_key"] for x in d1.query("SELECT idem_key FROM lab_jobs WHERE kind='DATA_QUALITY'")}
        h12 = 1_800_000_000 // 3600
        h12 = h12 - h12 % 12 + 12
        k = keys(h12 + 1)
        self.assertFalse([x for x in k if x.startswith(("US30:BIQUOTE_AGGREGATE:900", "BTCUSD:BIQUOTE_AGGREGATE:900", "STEP_INDEX:DERIV_PUBLIC:900"))])
        k = keys(h12 + 6)
        self.assertTrue([x for x in k if x.startswith("STEP_INDEX:DERIV_PUBLIC:900")])
        self.assertFalse([x for x in k if x.startswith(("US30:BIQUOTE_AGGREGATE:900", "BTCUSD:BIQUOTE_AGGREGATE:900"))])
        k = keys(h12)
        self.assertTrue([x for x in k if x.startswith("US30:BIQUOTE_AGGREGATE:900")] and [x for x in k if x.startswith("BTCUSD:BIQUOTE_AGGREGATE:900")])


class Deferral(unittest.TestCase):
    """The derived 15-minute assessment is skipped only when the 5-minute evidence proves it cannot qualify, and always re-run weekly."""
    KEY5, KEY15 = "US30:BIQUOTE_AGGREGATE:300", "US30:BIQUOTE_AGGREGATE:900"

    def setup(self, q5=332, classes=None, own_age=3600, with_own=True, m5_age=100, tables=True):
        from tests.test_lab_runner import make, walk, put_candles
        d1, clk, r = make()
        put_candles(d1, "US30", walk(3, 900))
        if tables:
            d1.query("CREATE TABLE quorum_markets(symbol TEXT,provider TEXT,provider_symbol TEXT,asset_class TEXT,timeframe_seconds INTEGER,enabled INTEGER)")
            d1.query("CREATE TABLE quorum_collectors(symbol TEXT,provider TEXT,timeframe_seconds INTEGER,status TEXT)")
            d1.query("INSERT INTO quorum_markets VALUES ('US30',?,'US30','index',300,1)", [B])      # the existing 5-minute market is not a 15-minute collector
        rep5 = {"qualified_bars": q5, "classes": classes if classes is not None else {"DAILY_BREAK": 13, "PROVIDER_HAS_NO_DATA": 6, "UNEXPLAINED_MISSING": 1}, "verdict": "NOT_QUALIFIED"}
        d1.query("INSERT INTO lab_quality_reports VALUES (?,?,?,?)", [self.KEY5, 1, json.dumps(rep5), clk.t - m5_age])
        if with_own:
            d1.query("INSERT INTO lab_quality_reports VALUES (?,?,?,?)", [self.KEY15, 1, json.dumps({"qualified_bars": 110, "verdict": "NOT_QUALIFIED"}), clk.t - own_age])
        return d1, clk, r

    def run15(self, d1, clk, r):
        r.queue.enqueue("DATA_QUALITY", "US30:BIQUOTE_AGGREGATE:900:x%d" % clk.t, {"symbol": "US30", "provider": B, "tf": 900, "bucket": clk.t // 3600}, clk.t)
        before = (d1.reads, d1.writes)
        r.run_one()
        res = json.loads(d1.query("SELECT result_json FROM lab_jobs WHERE kind='DATA_QUALITY' ORDER BY updated_at DESC LIMIT 1")[0]["result_json"])
        return res, d1.reads - before[0], d1.writes - before[1]

    def test_short_clean_tail_defers_cheaply_and_writes_no_report(self):
        d1, clk, r = self.setup()
        n = d1.query("SELECT COUNT(*) n FROM lab_quality_reports")[0]["n"]
        res, reads, writes = self.run15(d1, clk, r)
        self.assertEqual(res["status"], "DEFERRED_M5_CLEAN_TAIL_TOO_SHORT")
        self.assertEqual((res["m5_clean_bars"], res["m5_clean_bars_needed"]), (332, 3000))
        self.assertLessEqual(reads, 12, f"a deferred assessment reads a handful of rows, not the M5 history ({reads})")
        self.assertEqual(d1.query("SELECT COUNT(*) n FROM lab_quality_reports")[0]["n"], n)      # the existing report is untouched
        self.assertIn("cost_diag", res)

    def test_full_assessment_costs_far_more_than_a_deferral(self):
        d1, clk, r = self.setup()
        _, deferred, _ = self.run15(d1, clk, r)
        d2, clk2, r2 = self.setup(own_age=DEFER_MAX_SECONDS + 5)
        res, full, _ = self.run15(d2, clk2, r2)
        self.assertIn("verdict", res)
        self.assertGreater(full, deferred * 20, (full, deferred))

    DEFERRED = "DEFERRED_M5_CLEAN_TAIL_TOO_SHORT"

    def test_native_fifteen_minute_candles_or_an_enabled_collector_prevent_deferral(self):
        d1, clk, r = self.setup()
        self.assertEqual(self.run15(d1, clk, r)[0]["status"], self.DEFERRED)                      # purely derived: deferral applies
        d1, clk, r = self.setup()
        d1.query("INSERT INTO quorum_candles(symbol,provider,timeframe_seconds,epoch,open,high,low,close,volume) VALUES ('US30',?,900,?,1,2,0.5,1.5,0)", [B, clk.t - 900])
        self.assertIn("verdict", self.run15(d1, clk, r)[0])                                      # a stored native bar: assess it
        d1, clk, r = self.setup()
        d1.query("INSERT INTO quorum_markets VALUES ('US30',?,'US30','index',900,1)", [B])
        self.assertIn("verdict", self.run15(d1, clk, r)[0])                                      # an enabled native market row
        d1, clk, r = self.setup()
        d1.query("INSERT INTO quorum_markets VALUES ('US30',?,'US30','index',900,0)", [B])
        self.assertEqual(self.run15(d1, clk, r)[0]["status"], self.DEFERRED)                      # prepared but disabled: nothing collects
        d1, clk, r = self.setup()
        d1.query("INSERT INTO quorum_collectors VALUES ('US30',?,900,'ONLINE')", [B])
        self.assertIn("verdict", self.run15(d1, clk, r)[0])                                      # a collector row

    def test_unreadable_collector_tables_never_defer(self):
        d1, clk, r = self.setup(tables=False)
        self.assertIn("verdict", self.run15(d1, clk, r)[0])

    def test_a_stale_or_future_dated_five_minute_report_never_defers(self):
        for age in (M5_FRESH_SECONDS + 1, 7 * 86400, -60):
            d1, clk, r = self.setup(m5_age=age)
            self.assertIn("verdict", self.run15(d1, clk, r)[0], age)
        d1, clk, r = self.setup(m5_age=M5_FRESH_SECONDS)
        self.assertEqual(self.run15(d1, clk, r)[0]["status"], self.DEFERRED)

    def test_enough_m5_clean_bars_runs_the_full_assessment(self):
        d1, clk, r = self.setup(q5=3000)
        self.assertIn("verdict", self.run15(d1, clk, r)[0])
        d1, clk, r = self.setup(q5=2999)
        self.assertEqual(self.run15(d1, clk, r)[0]["status"], "DEFERRED_M5_CLEAN_TAIL_TOO_SHORT")

    def test_the_weekly_safeguard_and_a_missing_report_force_a_full_assessment(self):
        d1, clk, r = self.setup(own_age=DEFER_MAX_SECONDS - 60)
        self.assertEqual(self.run15(d1, clk, r)[0]["status"], "DEFERRED_M5_CLEAN_TAIL_TOO_SHORT")
        d1, clk, r = self.setup(own_age=DEFER_MAX_SECONDS)
        self.assertIn("verdict", self.run15(d1, clk, r)[0])
        d1, clk, r = self.setup(with_own=False)
        self.assertIn("verdict", self.run15(d1, clk, r)[0])

    def test_other_defect_kinds_or_missing_evidence_never_defer(self):
        for classes in ({"BAR_INSIDE_CLOSED_TIME": 1}, {"NON_MONOTONIC": 1}, {"TIMESTAMP_OR_CALENDAR_MISMATCH": 1}, {"DATA_REVISION_CONFLICT": 1}):
            d1, clk, r = self.setup(classes=classes)
            self.assertIn("verdict", self.run15(d1, clk, r)[0], classes)
        d1, clk, r = self.setup()
        d1.query("DELETE FROM lab_quality_reports WHERE dataset_key=?", [self.KEY5])
        self.assertIn("verdict", self.run15(d1, clk, r)[0])                                      # no M5 evidence: assess
        d1.query("INSERT INTO lab_quality_reports VALUES (?,?,?,?)", [self.KEY5, 2, "not json", clk.t])
        self.assertIn("verdict", self.run15(d1, clk, r)[0])                                      # unreadable evidence: assess

    def test_never_applies_to_other_charts(self):
        from tests.test_lab_runner import make, walk, put_candles
        d1, clk, r = make()
        put_candles(d1, "BTCUSD", walk(3, 900))
        r.queue.enqueue("DATA_QUALITY", "x", {"symbol": "XAUUSD", "provider": B, "tf": 900, "bucket": 1}, clk.t)
        d1.query("INSERT INTO lab_quality_reports VALUES ('XAUUSD:BIQUOTE_AGGREGATE:300',1,?,?)", [json.dumps({"qualified_bars": 5, "classes": {}}), clk.t])
        r.run_one()
        self.assertIn("verdict", json.loads(d1.query("SELECT result_json FROM lab_jobs")[0]["result_json"]))

    def test_the_premise_holds_on_random_gap_patterns(self):
        """The premise behind the deferral, checked with the real qualification code: derived 15-minute clean bars never exceed 5-minute clean bars / 3,
        for gaps of every size and alignment (including a gap that ends exactly on a bucket boundary and gaps inside one bucket)."""
        import random
        from quorum.lab_runner import qualify
        from tests.test_lab_runner import make
        checked = short = 0
        for seed in range(120):
            rnd = random.Random(seed)
            d1, clk, r = make()
            t = 1_700_000_000 - (1_700_000_000 % 900)
            price = 100.0
            rows = []
            for i in range(1500):
                if rnd.random() < 0.03:
                    t += 300 * rnd.choice((1, 2, 3, 4, 5, 6, 7, 9, 12, 30))        # a gap of any size and alignment
                price += rnd.uniform(-1, 1)
                rows.append(("BTCUSD", B, 300, t, price, price + 0.5, price - 0.5, price))
                t += 300
            for x in rows:
                d1.query("INSERT INTO quorum_candles VALUES (?,?,?,?,?,?,?,?,NULL,0)", list(x))
            now = t + 600
            _c5, r5 = qualify(d1, "BTCUSD", B, 300, now)
            _c15, r15 = qualify(d1, "BTCUSD", B, 900, now)
            self.assertIn("derived_from", r15)
            if r5["qualified_bars"] >= 5:                       # the deferral's own precondition (a complete bucket exists after the last defect)
                self.assertLessEqual(r15["qualified_bars"], r5["qualified_bars"] // 3, (seed, r5["qualified_bars"], r15["qualified_bars"]))
                checked += 1
            else:
                short += 1
        self.assertGreater(checked, 80)
        self.assertTrue(short >= 0)

    def test_a_defect_in_the_newest_incomplete_bucket_is_why_a_tiny_m5_tail_never_defers(self):
        d1, clk, r = Deferral.setup(self, q5=4)
        res, _r, _w = Deferral.run15(self, d1, clk, r)
        self.assertIn("verdict", res)                       # fewer than 5 clean 5-minute bars: the derived series can briefly look cleaner, so assess in full


class SessionCalendarCompatibility(unittest.TestCase):
    """Evidence for the native-15-minute feasibility assessment: US30 and BTCUSD sessions classify identically at 15 minutes, using the real calendar."""

    def _stream(self, symbol, hours):
        from quorum import market_calendar
        from quorum.lab_runner import qualify
        from tests.test_lab_runner import make
        d1, clk, r = make()
        t0 = _utc(2026, 11, 2, 0)                      # a Monday
        n = 0
        for i in range(hours * 12):
            t = t0 + i * 300
            if market_calendar.assignment_for(symbol, B) is not None and not market_calendar.is_open(t):
                continue
            d1.query("INSERT INTO quorum_candles VALUES (?,?,?,?,?,?,?,?,NULL,0)", [symbol, B, 300, t, 100 + i * 0.01, 100.5 + i * 0.01, 99.5 + i * 0.01, 100 + i * 0.01])
            n += 1
        now = t0 + hours * 3600 + 3600
        return n, qualify(d1, symbol, B, 300, now)[1], qualify(d1, symbol, B, 900, now)[1]

    def test_us30_session_gaps_are_closures_at_both_timeframes(self):
        from quorum import market_calendar
        self.assertIsNotNone(market_calendar.assignment_for("US30", B))
        n, r5, r15 = self._stream("US30", 24 * 21)
        self.assertGreater(n, 3000)
        self.assertEqual((r5["unresolved_total"], r5["verdict"]), (0, "QUALIFIED"))
        self.assertEqual(r15["unresolved_total"], 0, r15["classes"])         # daily breaks and weekends are closures at 15 minutes too
        self.assertIn("derived_from", r15)
        self.assertEqual(r15["derived_from"]["interpolated"], 0)
        self.assertLessEqual(r15["bars"], n // 3)

    def test_btcusd_is_continuous_at_both_timeframes(self):
        n, r5, r15 = self._stream("BTCUSD", 24 * 14)
        self.assertEqual((r5["unresolved_total"], r15["unresolved_total"]), (0, 0))
