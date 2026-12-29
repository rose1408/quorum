import json, unittest
from quorum.d1 import SqliteD1
from quorum import lab_outbox
from quorum.lab_runner import Runner, shared_schema
from quorum.daily_report import is_stale, market_note, gather, render, blockers, enqueue_if_due, report_day, KIND, valid_aggregation_evidence
from quorum.notify_email import compose, deliver, config

T = 1_800_000_000 - (1_800_000_000 % 86400) + 3600     # 01:00 UTC = 09:00 PHT
ENV = {"QUORUM_SMTP_HOST": "smtp.example.test", "QUORUM_SMTP_USER": "u@example.test", "QUORUM_SMTP_PASS": "SECRET-PASS", "QUORUM_MAIL_TO": "me@example.test"}


def db():
    d = SqliteD1()
    for s in shared_schema():
        d.query(s)
    return d


def _utc(y, m, d, h, mi=0):
    import datetime
    return int(datetime.datetime(y, m, d, h, mi, tzinfo=datetime.timezone.utc).timestamp())


class WeekendAwareStaleTests(unittest.TestCase):
    GOLD = {"symbol": "XAUUSD", "provider": "BIQUOTE_AGGREGATE", "tf": 300, "last_candle": _utc(2026, 12, 18, 21, 55)}   # last bar before the Friday close

    def test_weekend_closure_is_not_stale_on_a_calendar_feed(self):
        self.assertFalse(is_stale(self.GOLD, _utc(2026, 12, 20, 7, 23)))      # Sunday morning, market closed
        self.assertFalse(is_stale(self.GOLD, _utc(2026, 12, 20, 23, 30)))     # 30 minutes after the Sunday reopen: still within grace

    def test_missing_bars_after_the_reopen_are_stale(self):
        self.assertTrue(is_stale(self.GOLD, _utc(2026, 12, 21, 3, 0)))        # reopened Sunday 23:00 UTC, nothing for 4 hours

    def test_midweek_silence_is_stale(self):
        g = dict(self.GOLD, last_candle=_utc(2026, 12, 16, 10, 0))
        self.assertTrue(is_stale(g, _utc(2026, 12, 16, 15, 0)))

    def test_feeds_without_a_calendar_keep_the_strict_rule(self):
        for sym, prov in (("BTCUSD", "BIQUOTE_AGGREGATE"), ("STEP_INDEX", "DERIV_PUBLIC"), ("XAUUSD", "DERIV_PUBLIC")):
            s = {"symbol": sym, "provider": prov, "tf": 300, "last_candle": _utc(2026, 12, 18, 21, 55)}
            self.assertTrue(is_stale(s, _utc(2026, 12, 20, 7, 23)), sym)

    def test_no_candle_is_not_reported_as_stale(self):
        self.assertFalse(is_stale(dict(self.GOLD, last_candle=None), _utc(2026, 12, 20, 7, 23)))


def _feed(sym, tf, last, prov="BIQUOTE_AGGREGATE"):
    return {"symbol": sym, "provider": prov, "tf": tf, "last_candle": last}


class SessionBoundaryTests(unittest.TestCase):
    """is_stale / market_note around closes, reopenings, grace and DST for the calendar feeds (gold and US30, M5 and M15)."""
    CASES = (("XAUUSD", 300), ("XAUUSD", 900), ("US30", 300))

    def last_bar(self, close_utc, tf):
        return close_utc - tf                      # the last bar that fits before the close

    def test_weekend_closed_then_reopened_then_stalled_winter(self):
        close = _utc(2026, 12, 18, 22, 0)         # Friday 17:00 New York (EST)
        for sym, tf in self.CASES:
            f = lambda t: (market_note(_feed(sym, tf, self.last_bar(close, tf)), t), is_stale(_feed(sym, tf, self.last_bar(close, tf)), t))
            self.assertEqual(f(_utc(2026, 12, 20, 7, 0)), ("closed", False), (sym, tf))
            self.assertEqual(f(_utc(2026, 12, 20, 22, 55)), ("closed", False), (sym, tf))          # five minutes before the reopen: still closed
            self.assertEqual(f(_utc(2026, 12, 20, 23, 10)), ("reopened", False), (sym, tf))        # reopened at 23:00, bar not overdue
            self.assertEqual(f(_utc(2026, 12, 21, 2, 10)), ("stalled", True), (sym, tf))           # more than the 3 h grace after the reopen

    def test_daily_break_is_never_reported_as_a_stall_or_a_closure_after_it_ends(self):
        for sym, tf in self.CASES:
            s = _feed(sym, tf, _utc(2026, 12, 16, 22, 0) - tf)        # Wednesday, last bar before the 17:00-18:00 break
            self.assertFalse(is_stale(s, _utc(2026, 12, 16, 22, 59)))
            self.assertIsNone(market_note(s, _utc(2026, 12, 16, 23, 10)))        # under 3 h of silence: no note at all
            self.assertEqual(market_note(s, _utc(2026, 12, 17, 2, 30)), "stalled")   # reopened 23:00, nothing for 3.5 h

    def test_missing_final_session_candles_are_a_real_stall_not_a_closure(self):
        for sym, tf in self.CASES:
            s = _feed(sym, tf, _utc(2026, 12, 18, 22, 0) - 3 * tf)    # the last two bars before the close never arrived
            self.assertEqual(market_note(s, _utc(2026, 12, 19, 12, 0)), "stalled", (sym, tf))
            self.assertTrue(is_stale(s, _utc(2026, 12, 19, 12, 0)))

    def test_dst_autumn_close_and_reopen_use_the_summer_to_winter_offsets(self):
        close = _utc(2026, 10, 30, 21, 0)          # Friday 17:00 New York is 21:00 UTC while daylight time is still on
        for sym, tf in self.CASES:
            s = _feed(sym, tf, self.last_bar(close, tf))
            self.assertEqual(market_note(s, _utc(2026, 11, 1, 7, 0)), "closed")
            self.assertEqual(market_note(s, _utc(2026, 11, 1, 22, 50)), "closed")            # 18:00 New York is 23:00 UTC after the change
            self.assertEqual(market_note(s, _utc(2026, 11, 1, 23, 10)), "reopened")
            self.assertEqual(market_note(s, _utc(2026, 11, 2, 2, 30)), "stalled")

    def test_dst_spring_close_and_reopen(self):
        close = _utc(2026, 3, 6, 22, 0)            # Friday, still winter time
        for sym, tf in self.CASES:
            s = _feed(sym, tf, self.last_bar(close, tf))
            self.assertEqual(market_note(s, _utc(2026, 3, 8, 21, 55)), "closed")             # reopens 18:00 EDT = 22:00 UTC
            self.assertEqual(market_note(s, _utc(2026, 3, 8, 22, 10)), "reopened")
            self.assertEqual(market_note(s, _utc(2026, 3, 9, 1, 30)), "stalled")

    def test_feeds_without_a_calendar_are_never_called_closed(self):
        for sym, prov in (("BTCUSD", "BIQUOTE_AGGREGATE"), ("STEP_INDEX", "DERIV_PUBLIC")):
            s = _feed(sym, 300, _utc(2026, 12, 18, 21, 55), prov)
            self.assertEqual(market_note(s, _utc(2026, 12, 20, 7, 0)), "stalled")


class StandbyBoundaryTests(unittest.TestCase):
    def facts(self, workers):
        d = db()
        f = gather(d, T)
        f["workers"] = workers
        return f

    RUN = {"id": "lab-runner", "status": "RUNNING", "age": 30}

    def test_primary_must_be_explicitly_healthy_and_fresh(self):
        fb = {"id": "worker-news-collector", "status": "FAILED_HTTP_429", "age": 3600}
        for status, age, covered in (("ONLINE", 60, True), ("PARTIAL_FEED", 60, True), ("ONLINE", 5000, False), ("UNKNOWN", 60, False),
                                     ("RUNNING", 60, False), ("DEGRADED", 60, False), ("", 60, False), ("FAILED_HTTP_500", 60, False), ("STOPPED", 60, False)):
            text = render(self.facts([self.RUN, {"id": "github-news-collector", "status": status, "age": age}, fb]))
            self.assertEqual("worker news collector is not reporting normally" not in text, covered, (status, age))

    def test_missing_primary_does_not_cover_the_fallback(self):
        text = render(self.facts([self.RUN, {"id": "worker-news-collector", "status": "FAILED_HTTP_429", "age": 3600}]))
        self.assertIn("worker news collector is not reporting normally", text)

    def test_unhealthy_primary_and_a_fallback_failure_older_than_the_old_record_limit(self):
        from quorum.daily_report import OLD_RECORD_SECONDS
        text = render(self.facts([self.RUN, {"id": "github-news-collector", "status": "FAILED_HTTP_500", "age": 60},
                                  {"id": "worker-news-collector", "status": "FAILED_HTTP_429", "age": OLD_RECORD_SECONDS + 10}]))
        self.assertIn("github news collector is not reporting normally", text)       # the primary problem is reported
        self.assertIn("worker news collector has not reported for more than 2 days", text)    # the old fallback is history only
        self.assertNotIn("worker news collector is not reporting normally", text)
class EmailRedesignTests(unittest.TestCase):
    SUN = _utc(2026, 12, 20, 0, 38)

    def facts(self, streams, **kw):
        d = db()
        f = gather(d, self.SUN)
        f["streams"] = streams
        f["workers"] = [{"id": "lab-runner", "status": "RUNNING", "age": 30}, {"id": "github-news-collector", "status": "ONLINE", "age": 60}]
        f["collection_errors_24h"] = 0
        f["unavailable"] = []
        f.update(kw)
        return f

    def gold(self, tf, q, classes):
        return {"symbol": "XAUUSD", "provider": "BIQUOTE_AGGREGATE", "tf": tf, "last_candle": _utc(2026, 12, 18, 21, 55), "qualified": q, "bars": q,
                "verdict": "NOT_QUALIFIED", "reason": "x", "gaps": 3, "unresolved": sum(classes.values()), "classes": classes}

    EVID = {"method": "M5_TO_M15_ALL_CONSTITUENTS_REQUIRED", "source_bars": 9000, "incomplete_buckets": 0, "digest": "d", "interpolated": 0}

    def step(self, tf, collector, last=True, q=2500, evidence=None, qualified_ok=True):
        return {"symbol": "STEP_INDEX", "provider": "DERIV_PUBLIC", "tf": tf, "last_candle": _utc(2026, 12, 20, 8, 0) if last else None, "qualified": q, "bars": q,
                "verdict": "QUALIFIED" if qualified_ok else "NOT_QUALIFIED", "reason": "x", "gaps": 0, "unresolved": 0, "classes": {}, "kinds": {}, "collector": collector,
                "agg_evidence": evidence}

    def _flag(self, streams):
        """The same rule as gather(): derived only from verified aggregation evidence recorded in the chart's own quality report."""
        by = {(s["symbol"], s["provider"], s["tf"]): s for s in streams}
        for x in streams:
            ev = x.get("agg_evidence") if isinstance(x.get("agg_evidence"), dict) else None
            ok = bool(valid_aggregation_evidence(ev, 300, x["tf"]) and x["collector"] == "NONE" and x["last_candle"] is None and x["tf"] > 300)
            base = by.get((x["symbol"], x["provider"], 300))
            x["derived_from"] = 300 if ok else None
            x["stale_ref"] = base["last_candle"] if ok and base is not None else None
        return streams

    def test_verified_aggregation_evidence_allows_the_derived_wording_and_no_invented_latest_price(self):
        text = render(self.facts(self._flag([self.step(300, "ONLINE"), self.step(900, "NONE", last=False, evidence=self.EVID)])))
        line = [l for l in text.splitlines() if l.startswith("- Step Index - 15-minute")][0]
        self.assertIn("built it from the 5-minute chart", line)
        self.assertIn("verified, nothing interpolated", line)
        self.assertNotIn("Latest price", line)
        self.assertNotIn("No collector status is recorded", text)
        att = text.split("WHAT NEEDS ATTENTION")[1].split("WHAT YOU NEED TO DO")[0]
        self.assertNotIn("15-minute chart", att)

    def test_an_m5_collector_alone_is_not_evidence_that_m15_exists(self):
        text = render(self.facts(self._flag([self.step(300, "ONLINE"), self.step(900, "NONE", last=False, evidence=None)])))
        line = [l for l in text.splitlines() if l.startswith("- Step Index - 15-minute")][0]
        self.assertNotIn("built it from", line)
        self.assertIn("No independent collector and no stored candles exist for this chart", line)
        self.assertIn("no verified aggregation from another chart is on record", line)
        att = text.split("WHAT NEEDS ATTENTION")[1].split("WHAT YOU NEED TO DO")[0]
        self.assertIn("no independent collector, no stored candles and no verified aggregation", att)

    def test_interpolated_or_methodless_evidence_is_rejected(self):
        for ev in (dict(self.EVID, interpolated=True), dict(self.EVID, method=""), {}, "garbage"):
            streams = self._flag([self.step(300, "ONLINE"), self.step(900, "NONE", last=False, evidence=ev)])
            self.assertIsNone(streams[1]["derived_from"], ev)

    def test_evidence_must_be_exact_explicit_and_for_this_source_and_target(self):
        good = dict(self.EVID)
        self.assertTrue(valid_aggregation_evidence(good, 300, 900))
        bad = [dict(good, method="M5_TO_M30_ALL_CONSTITUENTS_REQUIRED"), dict(good, method="M1_TO_M15_ALL_CONSTITUENTS_REQUIRED"), dict(good, method="m5-aggregate"),
               dict(good, method="M5_TO_M15_ALL_CONSTITUENTS_REQUIRED "), dict(good, method=None), {k: v for k, v in good.items() if k != "method"},
               {k: v for k, v in good.items() if k != "interpolated"}, dict(good, interpolated=None), dict(good, interpolated=False), dict(good, interpolated=True),
               dict(good, interpolated=0.0), dict(good, interpolated="0"), dict(good, interpolated=3), dict(good, interpolated=-1), [], "x", None, 0]
        for ev in bad:
            self.assertFalse(valid_aggregation_evidence(ev, 300, 900), ev)
        self.assertFalse(valid_aggregation_evidence(good, 300, 300))        # not a longer chart
        self.assertFalse(valid_aggregation_evidence(good, 300, 600))        # evidence is for M15, not M10
        self.assertFalse(valid_aggregation_evidence(good, 900, 300))
        self.assertFalse(valid_aggregation_evidence(good, 300, 1000))       # not a whole multiple
        self.assertFalse(valid_aggregation_evidence(good, 300, True))
        self.assertTrue(valid_aggregation_evidence({"method": "M5_TO_M60_ALL_CONSTITUENTS_REQUIRED", "interpolated": 0}, 300, 3600))

    def test_malformed_evidence_never_produces_the_derived_wording(self):
        for ev in (dict(self.EVID, interpolated=False), dict(self.EVID, interpolated=None), dict(self.EVID, method="M5_TO_M30_ALL_CONSTITUENTS_REQUIRED"), "x"):
            text = render(self.facts(self._flag([self.step(300, "ONLINE"), self.step(900, "NONE", last=False, evidence=ev)])))
            line = [l for l in text.splitlines() if l.startswith("- Step Index - 15-minute")][0]
            self.assertNotIn("built it from", line)
            self.assertIn("no verified aggregation from another chart is on record", line)

    def test_derived_chart_does_not_hide_a_stalled_base_or_a_failed_qualification(self):
        base = self.step(300, "ONLINE")
        base["last_candle"] = _utc(2026, 12, 16, 10, 0)                                    # 4 days old on Sunday 20 Dec: a weekday outage
        drv = self.step(900, "NONE", last=False, q=400, evidence=self.EVID, qualified_ok=False)
        text = render(self.facts(self._flag([base, drv])))
        line = [l for l in text.splitlines() if l.startswith("- Step Index - 15-minute")][0]
        self.assertIn("Still building clean history: 400 of 1,000", line)                  # a genuine qualification shortfall is still shown
        self.assertIn("source chart looks stalled", line)
        self.assertIn("price updates look stalled", text.split("WHAT NEEDS ATTENTION")[1])

    def test_gather_reads_aggregation_evidence_from_the_stored_quality_report(self):
        d = db()
        from quorum.lab_runner import STRATEGY_SCHEMA
        for ddl in STRATEGY_SCHEMA:
            d.query(ddl)
        rep = {"bars": 2486, "qualified_bars": 2486, "verdict": "QUALIFIED", "reason": "ALL_GAPS_EXPLAINED", "gap_total": 0, "unresolved_total": 0, "classes": {},
               "derived_from": dict(self.EVID)}
        d.query("INSERT INTO lab_quality_reports(dataset_key,bucket,report_json,created_at) VALUES (?,?,?,?)", ["STEP_INDEX:DERIV_PUBLIC:900", 1, json.dumps(rep), 1])
        d.query("CREATE TABLE IF NOT EXISTS quorum_collectors(symbol TEXT,provider TEXT,timeframe_seconds INTEGER,last_candle_epoch INTEGER,last_success_at INTEGER,"
                "last_attempt_at INTEGER,status TEXT,failure_count INTEGER)")
        d.query("INSERT INTO quorum_collectors(symbol,provider,timeframe_seconds,last_candle_epoch,last_success_at,last_attempt_at,status,failure_count) "
                "VALUES ('STEP_INDEX','DERIV_PUBLIC',300,1,1,1,'ONLINE',0)")
        f = gather(d, self.SUN)
        m15 = [s for s in f["streams"] if (s["symbol"], s["provider"], s["tf"]) == ("STEP_INDEX", "DERIV_PUBLIC", 900)][0]
        self.assertEqual(m15["agg_evidence"]["method"], "M5_TO_M15_ALL_CONSTITUENTS_REQUIRED")
        self.assertEqual((m15["collector"], m15["last_candle"], m15["derived_from"]), ("NONE", None, 300))
        m5 = [s for s in f["streams"] if (s["symbol"], s["provider"], s["tf"]) == ("STEP_INDEX", "DERIV_PUBLIC", 300)][0]
        self.assertIsNone(m5["derived_from"])

    def test_unconfigured_collector_with_no_derivable_base_needs_a_look(self):
        text = render(self.facts(self._flag([self.step(900, "NONE", last=False)])))
        self.assertIn("No independent collector and no stored candles exist for this chart", text)
        self.assertIn("no independent collector, no stored candles and no verified aggregation", text)
        self.assertIn("Needs a look", text)

    def test_unreadable_base_status_never_makes_a_derived_claim(self):
        text = render(self.facts(self._flag([self.step(300, "UNAVAILABLE"), self.step(900, "NONE", last=False)])))
        self.assertNotIn("built it from", text)
        self.assertIn("could not be read", text)
        self.assertIn("Needs a look", text)

    def test_genuine_collector_failure_is_reported_as_a_failure_not_as_missing(self):
        for status in ("DERIV_UPGRADE_HTTP_429", "FAILED_HTTP_500", "COLLECTOR_ERROR"):
            text = render(self.facts(self._flag([self.step(300, status)])))
            self.assertIn("The collector is failing", text, status)
            self.assertIn("the collector is failing", text, status)
            self.assertNotIn("No independent collector", text, status)
        stale = render(self.facts(self._flag([self.step(300, "STALE_OR_MARKET_CLOSED_UNVERIFIED")])))
        self.assertNotIn("The collector is failing", stale)                                   # stale/unverified is a report, judged by the staleness rules

    def test_healthy_collector_adds_no_collector_remark(self):
        text = render(self.facts(self._flag([self.step(300, "ONLINE")])))
        for w in ("collector is failing", "No collector is configured", "could not be read", "built it from"):
            self.assertNotIn(w, text)

    def test_gather_marks_derived_from_production_shaped_rows(self):
        d = db()
        f = gather(d, self.SUN)
        for s in f["streams"]:
            self.assertIn("derived_from", s)

    def test_each_group_lists_a_market_once_and_weekend_is_not_called_stalled(self):
        text = render(self.facts([self.gold(300, 404, {"PROVIDER_HAS_NO_DATA": 3, "UNEXPLAINED_MISSING": 1}), self.gold(900, 919, {"UNEXPLAINED_MISSING": 2})]))
        att = text.split("WHAT NEEDS ATTENTION")[1].split("WHAT YOU NEED TO DO")[0]
        grow = att.split("Building up on its own")[1].split("Blocked by")[0]
        self.assertEqual(grow.count("Gold (XAUUSD)"), 1)
        self.assertNotIn("stalled", text)
        self.assertIn("market is closed", text)
        self.assertIn("3 gaps where the feed itself had no prices", text)
        self.assertIn("1 gap we cannot explain", text)
        self.assertNotIn("4 unexplained gaps", text)

    def test_stalled_midweek_is_still_reported(self):
        g = self.gold(300, 404, {})
        g["last_candle"] = _utc(2026, 12, 16, 10, 0)
        text = render(self.facts([g]))
        self.assertIn("price updates look stalled", text)

    def test_step_regime_line_states(self):
        base = [self.gold(300, 1200, {})]
        self.assertIn("has not run yet", render(self.facts(base, step_regime=None)))
        t = render(self.facts(base, step_regime={"status": "AWAITING_FRESH_HOLDOUT", "tested": 0, "fresh": 80, "reason": None}))
        self.assertIn("0 of 30 candidate ideas tested", t)
        self.assertIn("80 of 200 new bars", t)
        self.assertIn("20 of 30", render(self.facts(base, step_regime={"status": "REJECTED", "tested": 20, "fresh": None, "reason": "NEIGHBOUR_FRAGILE"})))
        self.assertIn("progress unavailable", render(self.facts(base, step_regime={"status": "REJECTED", "tested": None, "fresh": None, "reason": None})))

    def test_you_need_to_do_line(self):
        ok = render(self.facts([self.gold(300, 1200, {})]))
        self.assertIn("WHAT YOU NEED TO DO\n- Nothing today", ok)
        bad = self.facts([self.gold(300, 1200, {})])
        bad["workers"] = []
        self.assertIn("look at the items", render(bad))

    def test_step_regime_status_comes_from_the_newest_job_and_progress_from_the_ledger(self):
        from quorum.daily_report import _step_regime
        rows = [{"result_json": json.dumps({"status": "FAMILY_EXHAUSTED"})}, {"result_json": json.dumps({"status": "REJECTED", "candidates_tested": 20})},
                {"result_json": json.dumps({"status": "REJECTED", "candidates_tested": 20})}]
        r = _step_regime(rows, 30)
        self.assertEqual((r["status"], r["tested"]), ("FAMILY_EXHAUSTED", 30))
        self.assertIsNone(_step_regime([], 5))
        self.assertIsNone(_step_regime(rows, None)["tested"])               # ledger unavailable: progress is not guessed from job counts

    def test_progress_counts_unique_ledger_candidates_not_repeated_records(self):
        d = db()
        d.query("CREATE TABLE rl_experiments(seq INTEGER PRIMARY KEY AUTOINCREMENT, artifact_id TEXT NOT NULL, kind TEXT NOT NULL, outcome TEXT NOT NULL, dataset_id TEXT, at INTEGER NOT NULL, detail TEXT NOT NULL)")
        from quorum.lab_jobs import SCHEMA as _JOBS
        for ddl in _JOBS:
            d.query(ddl)
        rows = [("a0", "discovery_train", "range_fade[20, 0.3, 2.0] stop=2.0ATR rr=1.0"), ("a0", "discovery_train", "range_fade[20, 0.3, 2.0] stop=2.0ATR rr=1.0"),
                ("a0", "discovery_train", "range_fade[20, 0.3, 2.0] stop=2.0ATR rr=1.0"), ("a1", "discovery_train", "exhaustion[6, 2.5, 75] stop=2.0ATR rr=1.0"),
                ("old", "discovery_train", "ema_cross[9, 21] stop=2ATR rr=1"), ("a2", "neighbour", "regime_switch[20, 0.35] stop=2.0ATR rr=1.0")]
        for art, kind, label in rows:
            d.query("INSERT INTO rl_experiments(artifact_id,kind,outcome,at,detail) VALUES(?,?,?,?,?)", (art, kind, "RECORDED", 1, json.dumps({"label": label})))
        d.query("INSERT INTO lab_jobs(job_id,kind,idem_key,params_json,status,attempts,fence,created_at,updated_at,result_json) VALUES('j','DISCOVERY_ROUND','sr:x','{}','DONE',1,1,1,1,?)",
                (json.dumps({"status": "REJECTED", "candidates_tested": 20}),))
        f = gather(d, self.SUN)
        self.assertEqual(f["step_regime"]["tested"], 2)                    # a0 once, a1 once; the other family and non-training records never count

    def test_ledger_unavailable_means_progress_unavailable_not_zero(self):
        d = db()
        from quorum.lab_jobs import SCHEMA as _JOBS
        for ddl in _JOBS:
            d.query(ddl)
        d.query("INSERT INTO lab_jobs(job_id,kind,idem_key,params_json,status,attempts,fence,created_at,updated_at,result_json) VALUES('j','DISCOVERY_ROUND','sr:x','{}','DONE',1,1,1,1,?)",
                (json.dumps({"status": "REJECTED"}),))
        f = gather(d, self.SUN)                                              # no rl_experiments table at all
        self.assertIsNone(f["step_regime"]["tested"])

    def test_family_templates_are_disjoint_from_the_original_family(self):
        from quorum.step_regime_discovery import PARAMS as new
        from quorum.step_discovery import PARAMS as old
        self.assertFalse(set(new) & set(old))

    def test_every_unresolved_class_and_revision_conflicts_stay_visible(self):
        g = self.gold(300, 404, {"PROVIDER_HAS_NO_DATA": 1, "UNEXPLAINED_MISSING": 1, "REVISION_MISMATCH": 2, "DAILY_BREAK": 12})
        g["kinds"] = {"PROVIDER_HAS_NO_DATA": 1, "UNEXPLAINED_MISSING": 1, "REVISION_MISMATCH": 2}
        g["collector"] = "DATA_REVISION_CONFLICT"
        text = render(self.facts([g]))
        self.assertIn("2 gaps classified revision mismatch", text)
        self.assertIn("revision conflict", text.lower())
        self.assertNotIn("daily break", text.lower())                          # explained classes are not defects
        att = text.split("WHAT NEEDS ATTENTION")[1]
        self.assertIn("revision conflict (two versions of the same bars are kept)", att.split("Blocked by the data source")[1].split("Needs a look")[0])

    def test_owner_section_separates_growth_external_blockers_and_failures(self):
        grow = self.gold(300, 404, {})
        t = render(self.facts([grow]))
        self.assertIn("Building up on its own", t)
        self.assertNotIn("Blocked by the data source", t)
        self.assertIn("Nothing today", t)
        g = self.gold(300, 404, {"PROVIDER_HAS_NO_DATA": 2})
        g["kinds"] = {"PROVIDER_HAS_NO_DATA": 2}
        tb = render(self.facts([g]))
        self.assertIn("Blocked by the data source", tb)
        self.assertNotIn("Building up on its own", tb)                       # a data-source-blocked feed is never listed as recovering by itself
        self.assertNotIn("Still building clean history", tb)
        self.assertIn("Held back by the data source", tb)
        self.assertIn("Nothing urgent. Some history cannot grow", tb)
        broken = self.facts([g])
        broken["workers"] = []
        tf = render(broken)
        self.assertIn("Needs a look (something is not working", tf)
        self.assertIn('Please look at the items under "Needs a look"', tf)

    def test_existing_blocker_messages_are_preserved_including_qualification_unavailable(self):
        g = self.gold(300, None, {})
        g["qualified"] = None
        text = render(self.facts([g]))
        self.assertIn("qualification status unavailable", text)
        self.assertIn("Needs a look", text)
        self.assertIn('Please look at the items under "Needs a look"', text)
        f = self.facts([g], unavailable=["quality:XAUUSD"])
        self.assertIn("report figures could not be read", render(f))
        self.assertTrue(any("qualification status unavailable" in x for x in blockers(f)))

    def test_collector_status_unavailable_is_not_shown_as_healthy(self):
        for status, expect in (("UNAVAILABLE", "could not be read"), ("NONE", "No collector status is recorded"),
                               ("STALE_OR_MARKET_CLOSED_UNVERIFIED", "stale or market closed unverified")):
            g = self.gold(300, 1200, {})
            g["collector"] = status
            self.assertIn(expect, render(self.facts([g])), status)
        ok = self.gold(300, 1200, {})
        ok["collector"] = "ONLINE"
        t = render(self.facts([ok]))
        self.assertNotIn("collector reports", t)
        self.assertNotIn("could not be read", t)
        bad = self.gold(300, 1200, {})
        bad["collector"] = "UNAVAILABLE"
        self.assertIn("Needs a look", render(self.facts([bad])))             # unknown health is something to look at, not a pass


class DailyReportTests(unittest.TestCase):
    def test_empty_store_report_is_honest_not_healthy_looking(self):
        d = db()
        f = gather(d, T)
        text = render(f)
        self.assertIn("unavailable", text)
        self.assertIn("WHAT NEEDS ATTENTION", text)
        self.assertIn("No full research run completed", text)
        self.assertTrue(any("qualification status unavailable" in b for b in blockers(f)))
        self.assertIn("Orders are disabled", text)

    def test_queued_once_per_date_and_next_day_gets_new_one(self):
        d = db()
        self.assertEqual(enqueue_if_due(d, T), "QUEUED")
        self.assertEqual(enqueue_if_due(d, T + 7200), "DUPLICATE")
        self.assertEqual(enqueue_if_due(d, T + 86400), "QUEUED")
        self.assertEqual(d.query("SELECT COUNT(*) AS n FROM lab_outbox WHERE kind=?", [KIND])[0]["n"], 2)

    def test_report_day_is_pht_date_of_0800(self):
        self.assertEqual(report_day(T), report_day(T - 3599))   # 00:00-23:59 UTC maps to the report for that date

    def test_email_subject_and_body_no_secrets_and_delivered_once(self):
        d = db()
        enqueue_if_due(d, T)
        seen = []
        out = deliver(d, T, ENV, send=lambda cfg, msg: seen.append(msg))
        self.assertEqual(out["sent"], 1)
        m = seen[0]
        self.assertIn("daily research report " + report_day(T), m["Subject"])
        body = m.get_content()
        self.assertIn("Orders: DISABLED", body)
        for secret in ("SECRET-PASS", "me@example.test", "smtp.example.test"):
            self.assertNotIn(secret, body)
        self.assertEqual(deliver(d, T + 60, ENV, send=lambda *a: seen.append(1))["sent"], 0)

    def test_qualified_bars_below_minimum_listed_as_blocker_and_stale_candle(self):
        d = db()
        Runner(d, "t", clock=lambda: T)          # creates lab_quality_reports
        d.query("INSERT INTO lab_quality_reports VALUES (?,?,?,?)", ["XAUUSD:BIQUOTE_AGGREGATE:300", 1, json.dumps({"bars": 900, "qualified_bars": 612, "verdict": "QUALIFIED_TAIL_ONLY", "gap_total": 3, "unresolved_total": 0}), T])
        bl = blockers(gather(d, T))
        self.assertTrue(any("XAUUSD: 612 qualified bars" in b and "1000" in b for b in bl))

    def test_runner_alert_job_queues_report_and_failure_does_not_block(self):
        d = db()
        r = Runner(d, "t", clock=lambda: T)
        res = r.h_alerts({}, None)
        self.assertEqual(res["daily_report"], "QUEUED")
        self.assertIn("email", res)


if __name__ == "__main__":
    unittest.main()


class RecurringDelivery(unittest.TestCase):
    def test_one_report_per_day_across_a_week_and_never_before_the_day_begins(self):
        d = db()
        day0 = T - T % 86400
        got = []
        for k in range(7):
            for hour in (0, 1, 5, 13):                     # hourly alert checks all day
                got.append(enqueue_if_due(d, day0 + k * 86400 + hour * 3600 + 60))
        self.assertEqual(got.count("QUEUED"), 7)
        self.assertEqual(d.query("SELECT COUNT(*) n FROM lab_outbox WHERE kind=?", [KIND])[0]["n"], 7)
        # the first cycle after 00:00 UTC (08:00 PHT) queues it; 23:59 UTC the day before belongs to the previous report
        self.assertNotEqual(report_day(day0 + 86400 - 1), report_day(day0 + 86400))

    def test_restart_with_new_runner_instances_does_not_duplicate(self):
        d = db()
        Runner(d, "a", clock=lambda: T).h_alerts({}, None)
        for name in ("b", "c", "d"):
            res = Runner(d, name, clock=lambda: T + 600).h_alerts({}, None)
            self.assertEqual(res["daily_report"], "DUPLICATE")
        self.assertEqual(d.query("SELECT COUNT(*) n FROM lab_outbox WHERE kind=?", [KIND])[0]["n"], 1)

    def test_failed_delivery_backs_off_then_delivers_once_and_a_dead_row_is_not_requeued(self):
        d = db()
        enqueue_if_due(d, T)
        oid = d.query("SELECT outbox_id FROM lab_outbox WHERE kind=?", [KIND])[0]["outbox_id"]
        self.assertEqual(lab_outbox.acknowledge(d, oid, "FAILED", T, "smtp down"), "RETRY")
        self.assertEqual(lab_outbox.due(d, T + 60), [])                      # backing off
        self.assertEqual(len(lab_outbox.due(d, T + 301)), 1)
        self.assertEqual(lab_outbox.acknowledge(d, oid, "DELIVERED", T + 301), "DELIVERED")
        self.assertEqual(lab_outbox.acknowledge(d, oid, "DELIVERED", T + 400), "DELIVERED")   # idempotent
        self.assertEqual(enqueue_if_due(d, T + 4000), "DUPLICATE")
        self.assertEqual(lab_outbox.due(d, T + 10 ** 6), [])
        d2 = db()
        enqueue_if_due(d2, T)
        o2 = d2.query("SELECT outbox_id FROM lab_outbox")[0]["outbox_id"]
        res = [lab_outbox.acknowledge(d2, o2, "FAILED", T + i, "x") for i in range(lab_outbox.MAX_ATTEMPTS)]
        self.assertEqual(res[-1], "DEAD")
        self.assertEqual(enqueue_if_due(d2, T + 99), "DUPLICATE")             # a dead report is surfaced, not silently re-sent


class StaleCollectorPresentationTests(unittest.TestCase):
    def _facts(self, workers):
        d = db()
        f = gather(d, T)
        f["workers"] = workers
        return f

    def test_old_failed_collector_is_history_not_an_outage(self):
        text = render(self._facts([{"id": "lab-runner", "status": "RUNNING", "age": 30}, {"id": "github-news-collector", "status": "ONLINE", "age": 60},
                                   {"id": "worker-news-collector", "status": "FAILED_HTTP_429", "age": 7 * 86400}]))
        self.assertIn("old record", text)
        self.assertIn("not a current outage", text)
        self.assertNotIn("is not reporting normally", text)

    def test_standby_news_fallback_429_is_not_an_outage_while_the_primary_is_healthy(self):
        ok = [{"id": "lab-runner", "status": "RUNNING", "age": 30}, {"id": "github-news-collector", "status": "ONLINE", "age": 60}]
        text = render(self._facts(ok + [{"id": "worker-news-collector", "status": "FAILED_HTTP_429", "age": 3600}]))
        self.assertNotIn("worker news collector is not reporting normally", text)

    def test_the_alert_stays_when_the_primary_is_also_down(self):
        down = [{"id": "lab-runner", "status": "RUNNING", "age": 30}, {"id": "github-news-collector", "status": "FAILED_HTTP_500", "age": 60}]
        text = render(self._facts(down + [{"id": "worker-news-collector", "status": "FAILED_HTTP_429", "age": 3600}]))
        self.assertIn("worker news collector is not reporting normally", text)
        silent = [{"id": "lab-runner", "status": "RUNNING", "age": 30}, {"id": "github-news-collector", "status": "ONLINE", "age": 5000},
                  {"id": "worker-news-collector", "status": "FAILED_HTTP_429", "age": 3600}]
        self.assertIn("worker news collector is not reporting normally", render(self._facts(silent)))

    def test_recent_failure_is_still_flagged_and_varying_working_status_is_not(self):
        text = render(self._facts([{"id": "lab-runner", "status": "RUNNING", "age": 30}, {"id": "cloud-market-collector", "status": "V12_VARIANT_2_OF_7_PHASE_1", "age": 20},
                                   {"id": "worker-news-collector", "status": "FAILED_HTTP_429", "age": 3600}]))
        self.assertIn("worker news collector is not reporting normally", text)
        self.assertNotIn("cloud market collector is not reporting", text)


class MtfPaperSection(unittest.TestCase):
    def test_all_six_paper_tests_are_listed_without_implying_eligibility(self):
        d = db()
        d.query("CREATE TABLE quorum_vta_state(key TEXT PRIMARY KEY,json TEXT,updated_at INTEGER)")
        d.query("CREATE TABLE quorum_vta_trades(rule TEXT,entry_epoch INTEGER,status TEXT)")
        d.query("INSERT INTO quorum_vta_state VALUES ('status:vta_fvg_choch','{\"status\":\"WARMING_UP\"}',1)")
        d.query("INSERT INTO quorum_vta_state VALUES ('error:m5','{}',1)")
        d.query("INSERT INTO quorum_vta_state VALUES ('integrity:vta_hypershot','{\"kind\":\"REPLAY_TRUNCATED\"}',1)")
        d.query("INSERT INTO quorum_vta_trades VALUES ('vta_hypershot',1,'OPEN')")
        d.query("INSERT INTO quorum_vta_trades VALUES ('vta_hypershot',2,'EXIT_TARGET')")
        f = gather(d, T)
        f["workers"] = [{"id": "lab-runner", "status": "RUNNING", "age": 30}]
        self.assertEqual(f["mtf_paper"]["trades"]["vta_hypershot"], {"open": 1, "closed": 1})
        text = render(f)
        for label in ("Gold Asia breakout", "Gold momentum stall", "Gold HYP3RSHOT", "Gold H1 FVG + M5 CHoCH", "US30 overnight hold", "US30 stretch fade"):
            self.assertIn(label, text)
        self.assertIn("never mean demo eligibility", text)
        self.assertIn("REPLAY_TRUNCATED", text)
        self.assertIn("1 closed paper trade(s), 1 open", text)

    def test_missing_mtf_tables_leave_the_section_out_instead_of_reporting_zero(self):
        f = gather(db(), T)
        self.assertNotIn("mtf_paper", f)
        self.assertIn("mtf_paper_state", f["unavailable"])


class OverallHealth(unittest.TestCase):
    def test_five_states_worst_first(self):
        from quorum.daily_report import health_class
        k = dict(needs_you=False, blocked=False, waiting=False, degraded=False)
        self.assertEqual(health_class(**k), "HEALTHY")
        self.assertEqual(health_class(**{**k, "waiting": True}), "WAITING_FOR_DATA")
        self.assertEqual(health_class(**{**k, "waiting": True, "degraded": True}), "TEMPORARILY_DEGRADED")
        self.assertEqual(health_class(**{**k, "degraded": True, "blocked": True}), "EXTERNALLY_BLOCKED")
        self.assertEqual(health_class(**{**k, "blocked": True, "needs_you": True}), "OWNER_ATTENTION")

    def test_report_states_it_and_a_provider_cooldown_is_not_an_owner_problem(self):
        d = db()
        f = gather(d, T)
        f["workers"] = [{"id": "lab-runner", "status": "RUNNING", "age": 30}, {"id": "cloud-market-collector", "status": "PROVIDER_COOLDOWN", "age": 60}]
        f["streams"] = []
        f["unavailable"] = []
        f["collection_errors_24h"] = 0
        text = render(f)
        self.assertIn("- Overall:", text)
        self.assertIn("temporarily degraded", text)
        self.assertNotIn("needs your attention", text.split("Overall:")[1].splitlines()[0])

    def _overall(self, workers, **extra):
        d = db()
        f = gather(d, T)
        f["workers"] = workers
        f["streams"] = []
        f["unavailable"] = []
        f["collection_errors_24h"] = 0
        f.update(extra)
        return render(f).split("Overall:")[1].splitlines()[0]

    def test_a_stale_or_stopped_system_is_never_reported_healthy(self):
        from quorum.daily_report import STALE_HEARTBEAT
        fresh = {"id": "cloud-market-collector", "status": "ONLINE", "age": 30}
        ok = {"id": "lab-runner", "status": "RUNNING", "age": 30}
        self.assertIn("healthy", self._overall([ok, fresh]).lower())
        for workers in ([{**ok, "age": STALE_HEARTBEAT + 60}, fresh],           # runner heartbeat stale
                        [{**ok, "status": "STOPPED"}, fresh],                   # runner stopped
                        [ok, {**fresh, "age": STALE_HEARTBEAT + 60}],           # collector stale
                        [ok, {**fresh, "status": "FAILED_HTTP_500"}],           # collector failed
                        [fresh]):                                               # no runner record at all
            line = self._overall(workers)
            self.assertNotIn("healthy", line.lower().replace("not healthy", ""), line)
            self.assertIn("attention", line.lower())

