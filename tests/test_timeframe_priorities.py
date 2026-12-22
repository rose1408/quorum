import json
import unittest
from quorum.daily_report import gather, render, blockers, research_readiness, PRIORITY, MIN_BARS
from quorum.lab_runner import TARGETS, SLOW_TARGETS
from tests.test_daily_report import db, _utc


def stream(sym, prov, tf, q, bars=None, unresolved=0, collector="ONLINE", last=True, classes=None):
    return {"symbol": sym, "provider": prov, "tf": tf, "last_candle": _utc(2026, 12, 22, 4, 0) if last else None, "qualified": q, "bars": bars if bars is not None else q,
            "verdict": None if q is None else ("QUALIFIED" if q >= MIN_BARS else "NOT_QUALIFIED"), "reason": "x", "gaps": unresolved, "unresolved": unresolved,
            "classes": classes or {}, "kinds": {}, "collector": collector}


B, D = "BIQUOTE_AGGREGATE", "DERIV_PUBLIC"
AS_OF = _utc(2026, 12, 22, 0, 55)


def facts(streams, **kw):
    f = gather(db(), AS_OF)
    f["streams"] = streams
    f["workers"] = [{"id": "lab-runner", "status": "RUNNING", "age": 30}, {"id": "github-news-collector", "status": "ONLINE", "age": 60}]
    f["collection_errors_24h"] = 0
    f["unavailable"] = []
    f.update(kw)
    return f


def by_sym(f):
    return {m["symbol"]: m for m in research_readiness(f)}


class ReadinessSelection(unittest.TestCase):
    def test_priorities_follow_the_owner_order(self):
        self.assertEqual(PRIORITY, {"XAUUSD": (900, 300), "US30": (300, 900), "BTCUSD": (300, 900), "STEP_INDEX": (300, 900)})

    def test_xauusd_prefers_m15_and_keeps_m5_secondary(self):
        f = facts([stream("XAUUSD", B, 300, 737, 4582), stream("XAUUSD", B, 900, 1030, 1633)])
        m = by_sym(f)["XAUUSD"]
        self.assertEqual((m["primary"], m["secondary"], m["primary_ready"]), (900, 300, True))

    def test_xauusd_falls_back_to_a_qualified_m5_when_m15_is_not(self):
        m = by_sym(facts([stream("XAUUSD", B, 300, 1500), stream("XAUUSD", B, 900, 400)]))["XAUUSD"]
        self.assertEqual((m["primary"], m["secondary"], m["primary_ready"]), (300, 900, True))

    def test_us30_uses_a_qualified_m15_only_when_m5_is_not(self):
        f = facts([stream("US30", B, 300, 332), stream("US30", B, 900, 1200, collector="NONE", last=False)])
        self.assertEqual(by_sym(f)["US30"]["primary"], 900)
        f = facts([stream("US30", B, 300, 1100), stream("US30", B, 900, 1200, collector="NONE", last=False)])
        self.assertEqual(by_sym(f)["US30"]["primary"], 300)

    def test_nothing_qualified_keeps_the_preferred_chart_and_says_it_is_still_building(self):
        f = facts([stream("US30", B, 300, 332), stream("US30", B, 900, 110, collector="NONE", last=False)])
        m = by_sym(f)["US30"]
        self.assertEqual((m["primary"], m["secondary"], m["primary_ready"]), (300, 900, False))
        self.assertIn("preferred, still building clean history", render(f))

    def test_btcusd_and_step_index_keep_m5_primary_when_both_qualify(self):
        f = facts([stream("BTCUSD", B, 300, 1350), stream("BTCUSD", B, 900, 1100), stream("STEP_INDEX", D, 300, 7496), stream("STEP_INDEX", D, 900, 2486, collector="NONE", last=False)])
        s = by_sym(f)
        self.assertEqual((s["BTCUSD"]["primary"], s["BTCUSD"]["secondary"]), (300, 900))
        self.assertEqual((s["STEP_INDEX"]["primary"], s["STEP_INDEX"]["secondary"]), (300, 900))

    def test_providers_are_never_mixed(self):
        f = facts([stream("STEP_INDEX", "DERIV_CTRADER_DEMO", 300, 5000), stream("STEP_INDEX", D, 300, 100)])
        m = by_sym(f)["STEP_INDEX"]
        self.assertEqual([r["qualified"] for r in m["rows"]], [100])       # the native cTrader demo stream is separate and does not make DERIV_PUBLIC eligible
        self.assertFalse(m["rows"][0]["data_ready"])

    def test_unknown_status_stays_unknown_and_is_never_eligible(self):
        m = by_sym(facts([stream("XAUUSD", B, 300, None), stream("XAUUSD", B, 900, None)]))["XAUUSD"]
        self.assertFalse(any(r["data_ready"] for r in m["rows"]))
        self.assertFalse(m["primary_ready"])

    def test_exactly_the_minimum_counts_and_one_short_does_not(self):
        m = by_sym(facts([stream("US30", B, 300, MIN_BARS - 1), stream("US30", B, 900, MIN_BARS, collector="NONE", last=False)]))["US30"]
        self.assertEqual([r["data_ready"] for r in m["rows"]], [False, True])


class ReadinessReport(unittest.TestCase):
    def test_section_lists_stored_clean_gaps_conflicts_and_eligibility(self):
        f = facts([stream("XAUUSD", B, 300, 737, 4582, unresolved=4), stream("XAUUSD", B, 900, 1030, 1633, unresolved=3, collector="DATA_REVISION_CONFLICT")])
        text = render(f)
        sec = text.split("RESEARCH PRIORITIES")[1].split("WHAT THE RESEARCH DID")[0]
        self.assertIn("main chart 15-minute; secondary 5-minute", sec)
        self.assertIn("1,633 stored, 1,030 clean, 3 unresolved gaps; the collector reports a revision conflict; data eligible", sec)
        self.assertIn("4,582 stored, 737 clean, 4 unresolved gaps; not eligible yet (263 clean bars short)", sec)

    def test_missing_account_details_are_reported_from_the_round_result_only(self):
        s = [stream("XAUUSD", B, 300, 737), stream("XAUUSD", B, 900, 1030)]
        self.assertNotIn("waiting for account details", render(facts(s)))
        text = render(facts(s, metadata_wait=[("XAUUSD", 900)]))
        self.assertIn("data eligible; waiting for account details (tick size) before the uploaded strategy can run", text)
        m5 = [l for l in text.splitlines() if l.strip().startswith("5-minute") and "737" in l][0]
        self.assertNotIn("account details", m5)

    def test_derived_m15_is_described_honestly(self):
        text = render(facts([stream("US30", B, 300, 332, 4581), stream("US30", B, 900, 110, 1527, collector="NONE", last=False)]))
        sec = text.split("RESEARCH PRIORITIES")[1].split("WHAT THE RESEARCH DID")[0]
        self.assertIn("cannot be clean before the 5-minute chart is", sec)
        self.assertIn("three times as much clean time", sec)

    def test_a_newly_added_chart_with_no_assessment_is_not_an_outage(self):
        s = [stream("US30", B, 300, 332), stream("US30", B, 900, None, bars=None, collector="NONE", last=False)]
        f = facts(s)
        self.assertEqual([b for b in blockers(f) if "unavailable" in b], [])
        text = render(f)
        self.assertIn("not assessed yet", text)
        self.assertNotIn("qualification status unavailable", text)

    def test_a_real_outage_is_still_reported(self):
        s = [stream("US30", B, 300, None, bars=None), stream("US30", B, 900, 110, collector="NONE", last=False)]
        f = facts(s, unavailable=["quality:US30"])
        self.assertTrue(any("unavailable" in b for b in blockers(f)))
        self.assertIn("status unavailable right now", render(f))

    def test_gather_reads_the_metadata_wait_from_a_stored_round(self):
        d = db()
        d.query("CREATE TABLE IF NOT EXISTS lab_jobs(job_id TEXT PRIMARY KEY, kind TEXT NOT NULL, idem_key TEXT NOT NULL, params_json TEXT NOT NULL, status TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, fence INTEGER NOT NULL DEFAULT 0, lease_owner TEXT, lease_until INTEGER, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL, result_json TEXT, error TEXT)")
        res = {"status": "INSTRUMENT_METADATA_REQUIRED", "instrument": "XAUUSD", "timeframe_seconds": 900}
        d.query("INSERT INTO lab_jobs(job_id,kind,idem_key,params_json,status,created_at,updated_at,result_json) VALUES ('a','RESEARCH_ROUND','k','{}','DONE',1,?,?)", [AS_OF - 100, json.dumps(res)])
        self.assertEqual(gather(d, AS_OF)["metadata_wait"], [("XAUUSD", 900)])
        d.query("UPDATE lab_jobs SET result_json=?", [json.dumps({"status": "DATA_NOT_QUALIFIED", "instrument": "XAUUSD", "timeframe_seconds": 900})])
        self.assertEqual(gather(d, AS_OF)["metadata_wait"], [])


class Scheduling(unittest.TestCase):
    def test_new_derived_m15_targets_exist_on_the_slow_cadence_only(self):
        for t in (("US30", B, 900), ("BTCUSD", B, 900)):
            self.assertIn(t, TARGETS)
            self.assertIn(t, SLOW_TARGETS)
        self.assertNotIn(("XAUUSD", B, 900), SLOW_TARGETS)             # the provider-native stream keeps its hourly cadence
        self.assertEqual(len(TARGETS), len(set(TARGETS)))

    def test_no_new_strategy_family_or_discovery_market_timeframe(self):
        from quorum.lab_runner import DISCOVERY_MARKETS
        self.assertEqual(len(DISCOVERY_MARKETS), 4)


class DerivedM15Assessment(unittest.TestCase):
    def test_us30_m15_is_built_from_complete_m5_bars_only_and_stored_with_its_own_key(self):
        from tests.test_lab_runner import make, walk, put_candles
        d1, clk, r = make()
        cs = walk(3, 600)
        put_candles(d1, "US30", cs[:300] + cs[303:])           # one missing 5-minute bar: its 15-minute bucket must be dropped, never filled
        r.queue.enqueue("DATA_QUALITY", "US30:BIQUOTE_AGGREGATE:900:t", {"symbol": "US30", "provider": "BIQUOTE_AGGREGATE", "tf": 900, "bucket": 1}, clk.t)
        while r.run_one():
            pass
        row = d1.query("SELECT report_json FROM lab_quality_reports WHERE dataset_key='US30:BIQUOTE_AGGREGATE:900'")
        self.assertTrue(row, "the 15-minute chart is assessed under its own dataset key")
        rep = json.loads(row[0]["report_json"])
        self.assertEqual(rep["derived_from"]["method"], "M5_TO_M15_ALL_CONSTITUENTS_REQUIRED")
        self.assertEqual(rep["derived_from"]["interpolated"], 0)
        self.assertGreaterEqual(rep["derived_from"]["incomplete_buckets"], 1)
        self.assertFalse(d1.query("SELECT 1 FROM lab_quality_reports WHERE dataset_key='US30:BIQUOTE_AGGREGATE:300'"))   # the M5 history is untouched
        self.assertFalse(d1.query("SELECT 1 FROM quorum_candles WHERE symbol='US30' AND timeframe_seconds=900"))        # nothing stored as a 15-minute candle


class Cadence(unittest.TestCase):
    def test_derived_m15_streams_are_scheduled_on_their_own_slow_boundaries(self):
        from tests.test_lab_runner import make
        d1, clk, r = make()
        def keys(hour):
            clk.t = hour * 3600
            r.tick()
            return {x["idem_key"] for x in d1.query("SELECT idem_key FROM lab_jobs WHERE kind='DATA_QUALITY'")}
        base = 1_800_000_000 // 3600
        h12 = base - base % 12 + 12          # a 12-hour boundary (also a 6-hour boundary)
        h6 = h12 + 6                         # a 6-hour boundary only
        k = keys(h12 + 1)                    # neither
        self.assertFalse([x for x in k if x.startswith(("US30:BIQUOTE_AGGREGATE:900", "BTCUSD:BIQUOTE_AGGREGATE:900", "STEP_INDEX:DERIV_PUBLIC:900"))])
        k = keys(h6)
        self.assertTrue([x for x in k if x.startswith("STEP_INDEX:DERIV_PUBLIC:900")])
        self.assertFalse([x for x in k if x.startswith(("US30:BIQUOTE_AGGREGATE:900", "BTCUSD:BIQUOTE_AGGREGATE:900"))])
        k = keys(h12)
        self.assertTrue([x for x in k if x.startswith("US30:BIQUOTE_AGGREGATE:900")] and [x for x in k if x.startswith("BTCUSD:BIQUOTE_AGGREGATE:900")])
