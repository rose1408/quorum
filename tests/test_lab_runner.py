import json
import unittest

from quorum.d1 import SqliteD1, D1QuotaError
from quorum.lab_jobs import LEASE_SECONDS, MAX_ATTEMPTS, JobQueue
from types import SimpleNamespace
from quorum.data_qualification import qualified_candles
from quorum.lab_runner import Runner, load_candles, qualify, STRATEGY_SCHEMA
from tests.test_pine_lab import walk, SRC  # synthetic random-walk candles: TEST DATA ONLY, never production evidence

T0 = 1_700_000_000


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


def make(clock=None, **kw):
    d1 = SqliteD1()
    d1.query("CREATE TABLE quorum_workers(worker_id TEXT PRIMARY KEY, worker_type TEXT, status TEXT, heartbeat_at INTEGER, next_run_at INTEGER, checkpoint_json TEXT)")
    d1.query("CREATE TABLE quorum_candles(symbol TEXT,provider TEXT,timeframe_seconds INTEGER,epoch INTEGER,open REAL,high REAL,low REAL,close REAL,volume REAL,collected_at INTEGER,PRIMARY KEY(symbol,provider,timeframe_seconds,epoch))")
    clock = clock or Clock(T0 + 10_000_000)
    return d1, clock, Runner(d1, "runner-A", clock=clock, sleep=lambda s: None, **kw)


def put_candles(d1, sym, cs):
    # Synthetic TEST data is moved onto the 5-minute grid; a 24/7 market (BTCUSD) is used where the data must qualify,
    # because random bars are not shaped like gold's trading week.
    for c in cs:
        d1.query("INSERT INTO quorum_candles VALUES (?,?,?,?,?,?,?,?,NULL,0)", [sym, "BIQUOTE_AGGREGATE", 300, c.ts - c.ts % 300, c.open, c.high, c.low, c.close])


class RunnerTests(unittest.TestCase):
    def test_tick_is_idempotent_within_a_bucket(self):
        d1, clk, r = make()
        from quorum.lab_runner import TARGETS, SLOW_TARGETS, BASE_TF
        hourly = len([t for t in TARGETS if t not in SLOW_TARGETS])      # the clock is not on a 6-hour boundary, so slow targets are absent
        daily_checks = len([t for t in TARGETS if t[2] > BASE_TF])        # one cross-check per stream per UTC day
        first = hourly + daily_checks + 1 + 4 + 3 + 1                             # + the hourly ALERT_CHECK + one daily DISCOVERY_ROUND per active market
        self.assertEqual(clk.t // 86400, (clk.t + 3600) // 86400)
        a = r.tick()
        r.tick()
        self.assertEqual(a, first)
        self.assertEqual(r.queue.summary(), {"PENDING": first})
        clk.t += 3600
        r.tick()
        self.assertEqual(r.queue.summary(), {"PENDING": first + hourly + 1})   # new hour: quality + alert again; daily checks and the daily discovery are idempotent

    def test_quality_report_flags_gaps_and_is_stored(self):
        d1, clk, r = make()
        cs = walk(1, 100)
        put_candles(d1, "BTCUSD", cs[:50] + cs[60:])
        r.tick()
        while r.run_one():
            pass
        rep = d1.query("SELECT report_json FROM lab_quality_reports WHERE dataset_key='BTCUSD:BIQUOTE_AGGREGATE:300'")
        q = json.loads(rep[0]["report_json"])
        self.assertEqual((q["gap_total"], q["classes"], q["verdict"]), (1, {"UNEXPLAINED_MISSING": 1}, "NOT_QUALIFIED"))
        self.assertEqual(q["gaps"][0]["bars"], 10)
        from quorum.lab_runner import TARGETS, SLOW_TARGETS, BASE_TF
        self.assertEqual(r.queue.summary().get("DONE"), len([t for t in TARGETS if t not in SLOW_TARGETS]) + len([t for t in TARGETS if t[2] > BASE_TF]) + 1 + 4 + 3 + 1)   # + ALERT_CHECK + one daily DISCOVERY_ROUND per active market + 3 SMC-family rounds + 1 Step Index regime-family round

    def test_crashed_runner_job_is_recovered_by_another_runner(self):
        d1, clk, a = make()
        a.queue.enqueue("DATA_QUALITY", "k", {"symbol": "XAUUSD", "provider": "BIQUOTE_AGGREGATE", "tf": 300, "bucket": 1}, clk.t)
        put_candles(d1, "XAUUSD", walk(2, 50))
        self.assertIsNotNone(a.queue.claim("runner-A", clk.t))  # runner A is lost here
        b = Runner(d1, "runner-B", clock=clk, sleep=lambda s: None)
        self.assertIsNone(b.run_one())  # still leased
        clk.t += LEASE_SECONDS + 1
        self.assertEqual(b.run_one(), "DONE")

    def test_superseded_worker_writes_nothing(self):
        d1, clk, a = make()
        put_candles(d1, "XAUUSD", walk(3, 50))
        d1.query("SELECT 1")
        b = Runner(d1, "runner-B", clock=clk, sleep=lambda s: None)
        a.queue.enqueue("DATA_QUALITY", "k", {"symbol": "XAUUSD", "provider": "BIQUOTE_AGGREGATE", "tf": 300, "bucket": 1}, clk.t)
        orig = a.handlers["DATA_QUALITY"]

        def slow(job, conn):
            clk.t += LEASE_SECONDS + 1          # A stalls past its lease...
            self.assertEqual(b.run_one(), "DONE")  # ...B takes over and finishes
            return orig(job, conn)               # A wakes up and tries to write
        a.handlers["DATA_QUALITY"] = slow
        self.assertEqual(a.run_one(), "STALE")
        rows = d1.query("SELECT COUNT(*) n FROM lab_quality_reports")[0]["n"]
        self.assertEqual(rows, 1)  # only B's report exists

    def test_failing_job_retries_then_dead_letters(self):
        d1, clk, r = make(handlers={"DATA_QUALITY": lambda j, c: 1 / 0})
        r.queue.enqueue("DATA_QUALITY", "k", {}, clk.t)
        outs = []
        for _ in range(MAX_ATTEMPTS + 1):
            outs.append(r.run_one())
            clk.t += 1
        self.assertEqual(outs[:MAX_ATTEMPTS], ["FAILED"] * MAX_ATTEMPTS)
        self.assertEqual(r.queue.summary(), {"DEAD": 1})

    def test_budget_exhaustion_pauses_without_exit_restart_churn(self):
        d1, clk, r = make()
        d1.query("CREATE TABLE quorum_read_budget(day TEXT, source TEXT, rows_read INTEGER, rows_written INTEGER, updated_at INTEGER, PRIMARY KEY(day,source))")
        r.queue.daily_budget = 1
        sleeps = []
        r.sleep = lambda s: (sleeps.append(s), setattr(clk, "t", clk.t + s))
        out = r.loop(3600)
        self.assertEqual(out["paused"], "RUNNER_DAILY_BUDGET_REACHED")
        self.assertGreaterEqual(sum(sleeps), 3000)  # it waited out the hour instead of returning immediately
        self.assertLessEqual(len(sleeps), 8)

    def test_budget_is_per_day_across_processes(self):
        d1, clk, r = make()
        d1.query("CREATE TABLE quorum_read_budget(day TEXT, source TEXT, rows_read INTEGER, rows_written INTEGER, updated_at INTEGER, PRIMARY KEY(day,source))")
        d1.query("INSERT INTO quorum_read_budget VALUES (?,?,?,?,?)", [r._day(clk.t), "github-lab-runner", 999_999, 0, 1])
        r.load_baseline(clk.t)
        self.assertEqual(r.queue.baseline, 999_999)
        r.queue.daily_budget = 999_999
        self.assertFalse(r.queue.budget_ok())

    def test_idle_loop_sleeps_instead_of_polling(self):
        d1, clk, r = make()
        sleeps = []

        def sleep(s):
            sleeps.append(s)
            clk.t += s
        r.sleep = sleep
        r.loop(600)
        self.assertLessEqual(len(sleeps), 6)  # a handful of idle sleeps, not a tight loop

    def test_research_round_on_uploaded_strategy_persists_evidence(self):
        d1, clk, r = make()
        cs = walk(4, 3000)
        put_candles(d1, "BTCUSD", cs)
        d1.query("INSERT INTO lab_strategies VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                 ["art1", "art1", None, "t.pine", "pine", "h", SRC, "BTCUSD", "BIQUOTE_AGGREGATE", 300, 1, "owner"])
        r.tick()
        while r.run_one():
            pass
        job = d1.query("SELECT status,result_json FROM lab_jobs WHERE kind='RESEARCH_ROUND'")[0]
        self.assertEqual(job["status"], "DONE")
        self.assertIsNotNone(json.loads(job["result_json"])["status"])  # whatever the gates decided is recorded; no outcome is forced
        self.assertGreater(d1.query("SELECT COUNT(*) n FROM evolution_artifacts")[0]["n"], 0)

    def test_strategy_needing_mintick_is_blocked_not_dead_and_runs_once_supplied(self):
        src = SRC.replace('strategy("t", ', 'strategy("t", slippage=10, ', 1)
        d1, clk, r = make()
        self.addCleanup(d1.close)
        put_candles(d1, "BTCUSD", walk(4, 3000))
        d1.query("CREATE TABLE IF NOT EXISTS lab_control(k TEXT PRIMARY KEY, v TEXT, updated_at INTEGER, updated_by TEXT)")
        d1.query("INSERT INTO lab_strategies VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", ["artm", "artm", None, "t.pine", "pine", "h", src, "BTCUSD", "BIQUOTE_AGGREGATE", 300, 1, "owner"])
        r.tick()
        while r.run_one():
            pass
        job = d1.query("SELECT status,attempts,result_json FROM lab_jobs WHERE kind='RESEARCH_ROUND'")[0]
        res = json.loads(job["result_json"])
        self.assertEqual((job["status"], job["attempts"], res["status"]), ("DONE", 1, "INSTRUMENT_METADATA_REQUIRED"))
        self.assertEqual((res["provider"], res["timeframe"], res["artifact_id"], res["symbol"]), ("BIQUOTE_AGGREGATE", 300, "artm", "BTCUSD"))
        self.assertEqual(res["sensitivity"], [])                 # no scenarios are defined for BTCUSD
        from quorum.lab_runner import instrument_for
        K = "instrument:BTCUSD:BIQUOTE_AGGREGATE:acctA"
        self.assertIsNone(instrument_for(d1, "BTCUSD", "BIQUOTE_AGGREGATE", "artm"))
        d1.query("INSERT INTO lab_control VALUES ('instrument:BTCUSD','{\"mintick\": 0.01}',1,'owner')")        # legacy global key is ignored
        d1.query("INSERT INTO lab_control VALUES (?,?,1,'owner')", [K, '{"mintick": 0.01}'])
        self.assertIsNone(instrument_for(d1, "BTCUSD", "BIQUOTE_AGGREGATE", "artm"))                       # no profile binding yet
        d1.query("INSERT INTO lab_control VALUES ('strategy_profile:artm','acctA',1,'owner')")
        got = instrument_for(d1, "BTCUSD", "BIQUOTE_AGGREGATE", "artm")
        self.assertEqual((got["mintick"], got["account_profile"], got["provider"], got["verification_status"]), (0.01, "acctA", "BIQUOTE_AGGREGATE", "UNVERIFIED"))
        self.assertIsNone(got["qty_step"])
        self.assertIsNone(instrument_for(d1, "BTCUSD", "DERIV_PUBLIC", "artm"))                            # another provider never inherits it
        d1.query("UPDATE lab_control SET v='acctB' WHERE k='strategy_profile:artm'")
        self.assertIsNone(instrument_for(d1, "BTCUSD", "BIQUOTE_AGGREGATE", "artm"))                       # nor another account profile
        d1.query("UPDATE lab_control SET v='acctA' WHERE k='strategy_profile:artm'")
        for bad in ("0", "-1", '"x"', "[1]", "{}", '{"mintick": 0}', '{"mintick": true}', "not json"):
            d1.query("UPDATE lab_control SET v=? WHERE k=?", [bad, K])
            self.assertIsNone(instrument_for(d1, "BTCUSD", "BIQUOTE_AGGREGATE", "artm"), bad)

    def test_sensitivity_scenarios_are_train_only_labelled_and_never_eligible(self):
        from quorum import lab_runner
        src = SRC.replace('strategy("t", ', 'strategy("t", slippage=10, ', 1)
        lab_runner.SENSITIVITY["BTCUSD"] = ({"label": "SCENARIO_A", "mintick": 0.001, "matches_verified_profile": "x (NOT assigned)"}, {"label": "SCENARIO_B", "mintick": 0.01})
        self.addCleanup(lab_runner.SENSITIVITY.pop, "BTCUSD", None)
        d1, clk, r = make()
        self.addCleanup(d1.close)
        put_candles(d1, "BTCUSD", walk(4, 3000))
        d1.query("INSERT INTO lab_strategies VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", ["arts", "arts", None, "t.pine", "pine", "h", src, "BTCUSD", "BIQUOTE_AGGREGATE", 300, 1, "owner"])
        r.tick()
        while r.run_one():
            pass
        res = json.loads(d1.query("SELECT result_json FROM lab_jobs WHERE kind='RESEARCH_ROUND'")[0]["result_json"])
        self.assertEqual(res["status"], "INSTRUMENT_METADATA_REQUIRED")
        a, b = res["sensitivity"]
        self.assertEqual((a["scenario"], a["mintick"], b["scenario"], b["mintick"]), ("SCENARIO_A", 0.001, "SCENARIO_B", 0.01))
        for x in (a, b):
            self.assertEqual((x["verification_status"], x["execution_eligible"], x["window"]), ("UNVERIFIED_ASSUMPTION", False, "TRAIN_ONLY"))
            self.assertIn("metrics", x)
            d = x["interpreter_diagnostics"]
            self.assertEqual(set(d), {"entry_calls", "entry_fills", "exit_calls", "close_calls", "bars", "zero_qty_exit_bars", "zero_qty_entries"})
            self.assertGreaterEqual(d["entry_calls"], d["entry_fills"])
        self.assertEqual((a["qty_step_assumption"], b["qty_step_assumption"]), (0.01, 0.01))
        self.assertIn("NOT assigned", a["matches_verified_profile"])
        self.assertIsNone(b["matches_verified_profile"])
        self.assertAlmostEqual(a["slippage_price_units"], 0.01, places=9)
        self.assertAlmostEqual(b["slippage_price_units"], 0.10, places=9)
        self.assertLess(a["train_bars"], 3000)                    # the holdout part of the data was never evaluated

    def test_every_discovery_and_round_result_is_attributed_to_its_market(self):
        d1, clk, r = make()
        self.addCleanup(d1.close)
        r.tick()
        while r.run_one():
            pass
        rows = d1.query("SELECT kind, params_json, result_json FROM lab_jobs WHERE kind IN ('DISCOVERY_ROUND','RESEARCH_ROUND') AND status='DONE'")
        seen = set()
        for x in rows:
            res, prm = json.loads(x["result_json"]), json.loads(x["params_json"])
            self.assertEqual((res["instrument"], res["provider"], res["timeframe_seconds"], res["job_kind"]), (prm["symbol"], prm["provider"], prm["tf"], x["kind"]))
            self.assertEqual(res["dataset"], f"{prm['symbol']}:{prm['provider']}:{prm['tf']}")
            if x["kind"] == "DISCOVERY_ROUND":
                seen.add(res["instrument"])
        self.assertEqual(seen, {"XAUUSD", "US30", "BTCUSD", "STEP_INDEX"})

    def test_static_native_snapshot_is_evaluated_once_under_its_own_provider(self):
        from quorum.data_import import DatasetStore
        from quorum.lab_runner import NATIVE_PROVIDER
        d1, clk, r = make()
        self.addCleanup(d1.close)
        cs = [c for i, c in enumerate(walk(7, 1700)) if i != 40]                      # one missing slot is kept as a gap, never filled
        cs = [type(c)(ts=T0 + i * 300 + (300 if i > 40 else 0), open=c.open, high=c.high, low=c.low, close=c.close) for i, c in enumerate(cs)]
        DatasetStore(d1).put(symbol="STEP_INDEX", provider=NATIVE_PROVIDER, tf=300, candles=cs, report={"raw_sha256": "x"}, source="test", now=1, by="owner")
        for day in (0, 1, 2):
            clk.t = T0 + 10_000_000 + day * 86400
            r.tick()
            while r.run_one():
                pass
        rows = d1.query("SELECT params_json, result_json FROM lab_jobs WHERE kind='DISCOVERY_ROUND' AND idem_key LIKE 'native:%'")
        self.assertEqual(len(rows), 1)                                              # evaluated once across three days
        prm, res = json.loads(rows[0]["params_json"]), json.loads(rows[0]["result_json"])
        self.assertEqual((prm["provider"], res["provider"], res["instrument"], res["dataset"]), (NATIVE_PROVIDER, NATIVE_PROVIDER, "STEP_INDEX", f"STEP_INDEX:{NATIVE_PROVIDER}:300"))
        self.assertTrue(prm["static_snapshot"])
        self.assertNotEqual(res.get("reason"), "NO_DATA")                          # the imported snapshot really loaded and was assessed

    def test_failed_dataset_load_is_reported_not_silent(self):
        from quorum.data_import import DatasetStore
        from quorum.lab_runner import NATIVE_PROVIDER, qualify
        d1, clk, r = make()
        self.addCleanup(d1.close)
        cs = walk(8, 50)
        DatasetStore(d1).put(symbol="STEP_INDEX", provider=NATIVE_PROVIDER, tf=300, candles=cs, report={"raw_sha256": "x"}, source="test", now=1, by="owner")
        d1.query("DROP TRIGGER lab_chunks_no_update")
        d1.query("UPDATE lab_dataset_chunks SET payload='AAAA'")
        _, rep = qualify(d1, "STEP_INDEX", NATIVE_PROVIDER, 300, T0)
        self.assertTrue(rep["dataset_load_error"])
        self.assertEqual(rep["qualified_bars"], 0)

    def test_minimum_bar_gate_is_exactly_1000_and_is_not_lowered(self):
        for n, expect_round in ((999, False), (1000, True)):
            d1, clk, r = make()
            self.addCleanup(d1.close)
            put_candles(d1, "BTCUSD", walk(4, n))
            d1.query("INSERT INTO lab_strategies VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                     ["art" + str(n), "art" + str(n), None, "t.pine", "pine", "h", SRC, "BTCUSD", "BIQUOTE_AGGREGATE", 300, 1, "owner"])
            r.tick()
            while r.run_one():
                pass
            res = json.loads(d1.query("SELECT result_json FROM lab_jobs WHERE kind='RESEARCH_ROUND'")[0]["result_json"])
            if expect_round:
                self.assertNotIn(res["status"], ("INSUFFICIENT_DATA", "DATA_NOT_QUALIFIED"), res)
            else:
                self.assertIn(res["status"], ("INSUFFICIENT_DATA", "DATA_NOT_QUALIFIED"))     # qualification itself already enforces the 1,000-bar minimum
                self.assertEqual(d1.query("SELECT COUNT(*) n FROM rl_states")[0]["n"], 0)

    def test_unqualified_data_never_reaches_strategy_research(self):
        d1, clk, r = make()
        self.addCleanup(d1.close)
        put_candles(d1, "XAUUSD", walk(4, 3000))     # random bars sit inside gold's closed hours: the calendar rejects them
        d1.query("INSERT INTO lab_strategies VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                 ["art2", "art2", None, "t.pine", "pine", "h", SRC, "XAUUSD", "BIQUOTE_AGGREGATE", 300, 1, "owner"])
        r.tick()
        while r.run_one():
            pass
        res = json.loads(d1.query("SELECT result_json FROM lab_jobs WHERE kind='RESEARCH_ROUND'")[0]["result_json"])
        self.assertEqual(res["status"], "DATA_NOT_QUALIFIED")
        self.assertEqual(d1.query("SELECT COUNT(*) n FROM rl_states")[0]["n"], 0, "no experiment, holdout or state was created")

    def test_uploaded_strategies_are_immutable(self):
        d1, clk, r = make()
        d1.query("INSERT INTO lab_strategies VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", ["a", "a", None, "f", "pine", "h", "x", "US30", "P", 300, 1, "o"])
        with self.assertRaises(Exception):
            d1.query("UPDATE lab_strategies SET source_text='y'")


PINE_OK = SRC


class BackoffAndDatasets(unittest.TestCase):
    def test_quota_backoff_is_bounded_exponential_and_stops_probing(self):
        d1, clk, r = make()
        calls = []

        class Quota(Exception):
            pass
        from quorum.d1 import D1QuotaError
        def boom(*a, **k):
            calls.append(clk.t)
            raise D1QuotaError("D1_QUOTA_EXCEEDED")
        r.run_one = boom
        r.tick = lambda: 0
        sleeps = []
        r.sleep = lambda s: (sleeps.append(s), setattr(clk, "t", clk.t + s))
        clk.t = (clk.t // 86400) * 86400 + 3600       # 01:00 UTC; midnight is far away
        r.loop(4 * 3600)
        self.assertEqual(sleeps[:3], [600, 1200, 2400])
        self.assertLessEqual(len(calls), 6)             # a few probes in four hours, not a retry storm

    def test_quota_backoff_lands_just_after_utc_midnight(self):
        d1, clk, r = make()
        from quorum.d1 import D1QuotaError
        r.tick = lambda: 0
        def boom(*a, **k): raise D1QuotaError("D1_QUOTA_EXCEEDED")
        r.run_one = boom
        sleeps = []
        r.sleep = lambda s: (sleeps.append(s), setattr(clk, "t", clk.t + s))
        clk.t = (clk.t // 86400) * 86400 + 86400 - 300  # five minutes before the reset
        r.loop(1800)
        self.assertEqual(sleeps[0], 330)

    def test_transient_d1_error_backs_off_instead_of_spinning(self):
        d1, clk, r = make()
        from quorum.d1 import D1Error
        r.tick = lambda: 0
        n = []
        def boom(*a, **k):
            n.append(1)
            raise D1Error("D1_HTTP_503")
        r.run_one = boom
        sleeps = []
        r.sleep = lambda s: (sleeps.append(s), setattr(clk, "t", clk.t + s))
        out = r.loop(1800)
        self.assertEqual(sleeps[:4], [30, 60, 120, 300])
        self.assertGreaterEqual(out["d1_errors"], 4)
        self.assertLessEqual(len(n), 8)

    def test_drain_mode_exits_when_idle_or_when_d1_refuses(self):
        d1, clk, r = make()
        sleeps = []
        r.sleep = lambda s: (sleeps.append(s), setattr(clk, "t", clk.t + s))
        stats = r.loop(3600, drain=True)
        self.assertEqual(sleeps, [])                       # no idle waiting at all
        self.assertGreaterEqual(stats["DONE"], 1)          # the due work (scheduling tick jobs) was done first
        d2, clk2, r2 = make()
        from quorum.d1 import D1QuotaError
        def boom(*a, **k): raise D1QuotaError("D1_QUOTA_EXCEEDED")
        r2.run_one = boom
        r2.tick = lambda: 0
        sl2 = []
        r2.sleep = lambda s: sl2.append(s)
        self.assertEqual(r2.loop(3600, drain=True)["paused"], "D1_QUOTA_EXCEEDED")
        self.assertEqual(sl2, [])                          # exits; the next scheduled run probes again

    def test_idle_interval_is_configurable_and_clamped(self):
        for want, given in ((600, 99999), (30, 1), (240, 240)):
            d1, clk, r = make()
            r.tick = lambda: 0
            sleeps = []
            r.sleep = lambda s: (sleeps.append(s), setattr(clk, "t", clk.t + s))
            r.loop(3000, idle=given)
            self.assertEqual(sleeps[-2], want)

    def test_heartbeat_writes_are_throttled(self):
        d1, clk, r = make()
        r._beat("RUNNING", clk.t)
        w = d1.writes
        r._beat("RUNNING", clk.t + 120)
        self.assertEqual(d1.writes, w)
        r._beat("PAUSED_BUDGET", clk.t + 121)
        self.assertGreater(d1.writes, w)

    def _dataset(self, d1, symbol, provider, n=1500):
        from quorum.data_import import DatasetStore
        cs = [SimpleNamespace(ts=T0 + i * 300, open=1.0, high=1.1, low=0.9, close=1.0) for i in range(n)]
        DatasetStore(d1).put(symbol=symbol, provider=provider, tf=300, candles=cs, report={"raw_sha256": "x"}, source="test", now=T0, by="test")
        return cs

    def test_genuine_dataset_is_loaded_when_no_collector_candles_exist(self):
        d1, clk, r = make()
        cs = self._dataset(d1, "BTCUSD", "OWNER_TEST_FEED")
        got, report = qualify(d1, "BTCUSD", "OWNER_TEST_FEED", 300, clk.t)
        self.assertEqual(len(got), len(cs))
        self.assertTrue(report.get("dataset_id"))

    def test_dataset_fallback_does_not_bypass_qualification(self):
        d1, clk, r = make()
        # a dataset with a gap from a provider that has no registered calendar and no evidence must not qualify
        from quorum.data_import import DatasetStore
        cs = [SimpleNamespace(ts=T0 + i * 300, open=1.0, high=1.1, low=0.9, close=1.0) for i in range(1500)]
        cs = cs[:700] + cs[900:]
        DatasetStore(d1).put(symbol="XAUUSD", provider="OWNER_TEST_FEED", tf=300, candles=cs, report={"raw_sha256": "y"}, source="test", now=T0, by="test")
        got, report = qualify(d1, "XAUUSD", "OWNER_TEST_FEED", 300, clk.t)
        self.assertEqual(len(qualified_candles(got, report)) < len(got), True)

    def test_collector_candles_take_precedence_over_datasets(self):
        d1, clk, r = make()
        self._dataset(d1, "BTCUSD", "BIQUOTE_AGGREGATE")
        put_candles(d1, "BTCUSD", [SimpleNamespace(ts=T0 + i * 300, open=2.0, high=2.1, low=1.9, close=2.0) for i in range(50)])
        got, report = qualify(d1, "BTCUSD", "BIQUOTE_AGGREGATE", 300, clk.t)
        self.assertEqual(len(got), 50)
        self.assertNotIn("dataset_id", report)

    def test_fixture_and_missing_table_fail_closed(self):
        d1, clk, r = make()
        got, report = qualify(d1, "BTCUSD", "NO_SUCH", 300, clk.t)
        self.assertEqual(got, [])


class UploadAndOutbox(unittest.TestCase):
    def setUp(self):
        self.d1, self.clk, self.r = make()
        self.addCleanup(self.d1.close)

    def upload(self, uid, text, lang="pine", fn="s.pine"):
        self.d1.query("INSERT INTO lab_uploads(upload_id,filename,language,source_text,symbol,provider,timeframe_seconds,uploaded_at,uploaded_by) VALUES (?,?,?,?,?,?,?,?,?)",
                      [uid, fn, lang, text, "XAUUSD", "BIQUOTE_AGGREGATE", 300, 1, "owner"])

    def drain(self):
        self.r.tick()
        while self.r.run_one():
            pass

    def test_valid_pine_is_accepted_into_immutable_versions(self):
        self.upload("u1", PINE_OK)
        self.drain()
        up = self.d1.query("SELECT status,artifact_id FROM lab_uploads")[0]
        self.assertEqual(up["status"], "ACCEPTED")
        self.assertEqual(self.d1.query("SELECT COUNT(*) n FROM lab_strategies WHERE artifact_id=?", [up["artifact_id"]])[0]["n"], 1)
        with self.assertRaises(Exception):
            self.d1.query("UPDATE lab_uploads SET source_text='tampered'")
        with self.assertRaises(Exception):
            self.d1.query("DELETE FROM lab_uploads")

    def test_unsupported_unsafe_and_non_pine_uploads_are_not_researched(self):
        self.upload("u2", '//@version=5\nstrategy("x")\nm = matrix.new<float>(2,2)\n')
        self.upload("u3", "int OnInit(){ system(\"rm -rf /\"); return 0; }", lang="mq5", fn="e.mq5")
        self.drain()
        st = {r["upload_id"]: r["status"] for r in self.d1.query("SELECT upload_id,status FROM lab_uploads")}
        self.assertEqual(st, {"u2": "REJECTED", "u3": "STORED_NOT_INTERPRETED"})
        self.assertEqual(self.d1.query("SELECT COUNT(*) n FROM lab_strategies")[0]["n"], 0)

    def test_pause_stops_new_research_but_not_monitoring(self):
        self.d1.query("INSERT INTO lab_strategies VALUES ('a','a',NULL,'f','pine','h','x','XAUUSD','BIQUOTE_AGGREGATE',300,1,'o')")
        self.d1.query("INSERT INTO lab_control VALUES ('research_paused','1',1,'owner')")
        self.r.tick()
        kinds = {r["kind"] for r in self.d1.query("SELECT kind FROM lab_jobs")}
        self.assertEqual(kinds, {"DATA_QUALITY", "AGGREGATION_CHECK", "ALERT_CHECK"})      # monitoring continues; no RESEARCH_ROUND or PAPER_STEP

    def test_outbox_dedupe_cooldown_retry_dead_letter(self):
        from quorum import lab_outbox as ob
        k = "CRITICAL_RESEARCH_BLOCKER"      # not execution-gated; the dedupe, cooldown, retry and dead-letter mechanics are identical for every kind
        self.assertEqual(ob.enqueue(self.d1, k, artifact_id="a", key="1", message="m", evidence_ref="e", now=100), "QUEUED")
        self.assertEqual(ob.enqueue(self.d1, k, artifact_id="a", key="1", message="m", evidence_ref="e", now=101), "DUPLICATE")
        self.assertEqual(ob.enqueue(self.d1, k, artifact_id="a", key="2", message="m", evidence_ref="e", now=102), "COOLDOWN")
        self.assertEqual(ob.enqueue(self.d1, k, artifact_id="b", key="1", message="m", evidence_ref="e", now=103), "QUEUED")
        with self.assertRaises(ValueError):
            ob.enqueue(self.d1, k, artifact_id="c", message="m", evidence_ref="", now=1)  # no evidence, no notification
        with self.assertRaises(ValueError):
            ob.enqueue(self.d1, "NEWS_FLASH", artifact_id="c", message="m", evidence_ref="e", now=1)
        first = ob.due(self.d1, 110)[0]["outbox_id"]
        self.assertEqual(ob.acknowledge(self.d1, first, "FAILED", 111, "smtp down"), "RETRY")
        self.assertNotIn(first, [d["outbox_id"] for d in ob.due(self.d1, 112)])      # backing off
        self.assertIn(first, [d["outbox_id"] for d in ob.due(self.d1, 111 + 301)])
        t = 500
        for _ in range(ob.MAX_ATTEMPTS):
            res = ob.acknowledge(self.d1, first, "FAILED", t, "down")
            t += 100000
        self.assertEqual(res, "DEAD")
        self.assertEqual(ob.acknowledge(self.d1, first, "DELIVERED", t), "DEAD")
        other = [d for d in ob.due(self.d1, t)][0]["outbox_id"]
        self.assertEqual(ob.acknowledge(self.d1, other, "DELIVERED", t), "DELIVERED")
        self.assertEqual(ob.acknowledge(self.d1, other, "DELIVERED", t + 1), "DELIVERED")  # idempotent
        self.assertEqual(self.d1.query("SELECT COUNT(*) n FROM lab_outbox_attempts WHERE outbox_id=?", [other])[0]["n"], 1)
        self.assertEqual(ob.acknowledge(self.d1, "nope", "DELIVERED", t), "UNKNOWN")

    def test_alert_check_moves_research_alerts_into_the_outbox_once(self):
        from quorum.research_alerts import emit
        from quorum.d1 import D1Connection
        c = D1Connection(self.d1)
        emit(c, "CRITICAL_RESEARCH_BLOCKER", "art", "halted", now=self.clk.t - 10, key="r")
        self.drain()
        self.drain()
        # one research alert; the separate once-per-day DAILY_RESEARCH_REPORT row is not an alert and is counted on its own
        self.assertEqual(self.d1.query("SELECT COUNT(*) n FROM lab_outbox WHERE kind<>'DAILY_RESEARCH_REPORT'")[0]["n"], 1)
        self.assertEqual(self.d1.query("SELECT COUNT(*) n FROM lab_outbox WHERE kind='DAILY_RESEARCH_REPORT'")[0]["n"], 1)


class EndToEnd(unittest.TestCase):
    """Upload -> validate -> research -> alert -> automatic prospective paper testing, all inside the D1-backed runner.
    Candles are synthetic TEST data; the holdout margin is relaxed for this fixture only (as in test_pine_paper)."""

    def test_full_cycle_without_a_manual_step(self):
        from unittest import mock
        from quorum import pine_lab
        from tests.test_pine_lab import planted
        data = planted(3, 16000, drift=0.0002)     # long series with a real edge: the qp-3 gate needs enough holdout trades
        cut = 11000
        d1, clk, r = make(Clock(data[cut].ts + 300))
        self.addCleanup(d1.close)
        put_candles(d1, "BTCUSD", data[:cut + 1])
        d1.query("INSERT INTO lab_uploads(upload_id,filename,language,source_text,symbol,provider,timeframe_seconds,uploaded_at,uploaded_by) VALUES (?,?,?,?,?,?,?,?,?)",
                 ["u", "s.pine", "pine", SRC, "BTCUSD", "BIQUOTE_AGGREGATE", 300, 1, "owner"])

        def drain():
            r.tick()
            while r.run_one():
                pass
        import quorum.lab_runner as lr
        with mock.patch.object(pine_lab, "HOLDOUT_REL_MARGIN", 0.0), mock.patch.dict(lr.SPREAD, {"BTCUSD": 0.5}):
            drain()                     # validates the upload
            drain()                     # research round on the accepted strategy
            drain()                     # candidate passed -> prospective watch starts, frozen at "now" (data is current)
        states = {x["state"] for x in d1.query("SELECT state FROM rl_states")}
        self.assertIn("PROSPECTIVE_TESTING", states)
        self.assertEqual(d1.query("SELECT state FROM pp_watch")[0]["state"], "ACTIVE")
        # new bars arrive; the runner steps the watch on its own and records only post-freeze trades
        put_candles(d1, "BTCUSD", data[cut + 1:])
        clk.t = data[-1].ts + 300
        drain()
        self.assertGreater(d1.query("SELECT COUNT(*) n FROM pp_trades")[0]["n"], 0)
        frozen = d1.query("SELECT frozen_at FROM pp_watch")[0]["frozen_at"]
        self.assertEqual(d1.query("SELECT COUNT(*) n FROM pp_trades WHERE entry_ts<=?", [frozen])[0]["n"], 0)
        self.assertEqual(d1.query("SELECT COUNT(*) n FROM lab_jobs WHERE status IN ('FAILED','DEAD')")[0]["n"], 0)
        # Owner policy 2026-12-23: a research-gate pass without prospective evidence is recorded (rl_alerts, daily report) but never queued to the owner.
        self.assertGreaterEqual(d1.query("SELECT COUNT(*) n FROM rl_alerts WHERE kind='VERIFIED_RESEARCH_DISCOVERY'")[0]["n"], 1)
        self.assertEqual(d1.query("SELECT COUNT(*) n FROM lab_outbox WHERE kind='VERIFIED_RESEARCH_DISCOVERY'")[0]["n"], 0)


from quorum.lab_runner import PAPER_STEP_SECONDS as PAPER_BUCKET  # noqa: E402

if __name__ == "__main__":
    unittest.main()


class DerivedAndStepIndex(unittest.TestCase):
    """M15 derived from M5 (all constituents required), the AGGREGATION_CHECK evidence job, and the Step Index cost gate."""

    def setUp(self):
        from quorum.d1 import SqliteD1
        self.d1 = SqliteD1()
        self.t0 = 1_796_000_100 - 1_796_000_100 % 900 - 900 * 2000
        self.now = self.t0 + 900 * 2010
        self.r = Runner(self.d1, "w", clock=lambda: self.now)

    def _m5(self, sym, prov, skip=()):
        rows = []
        for i in range(2000 * 3):
            if i in skip:
                continue
            p = 100 + (i % 7)
            rows.append((sym, prov, 300, self.t0 + i * 300, p, p + 1, p - 1, p + 0.5, 0))
        self.d1.query("CREATE TABLE IF NOT EXISTS quorum_candles(symbol TEXT,provider TEXT,timeframe_seconds INTEGER,epoch INTEGER,open REAL,high REAL,low REAL,close REAL,volume REAL,PRIMARY KEY(symbol,provider,timeframe_seconds,epoch))")
        for r in rows:
            self.d1.query("INSERT INTO quorum_candles VALUES (?,?,?,?,?,?,?,?,?)", list(r))

    def test_derived_m15_when_no_native_and_incomplete_bucket_is_a_gap_not_filled(self):
        from quorum.lab_runner import qualify
        self._m5("STEP_INDEX", "DERIV_PUBLIC", skip=(300,))            # one missing M5 bar -> one missing M15 bar
        candles, rep = qualify(self.d1, "STEP_INDEX", "DERIV_PUBLIC", 900, self.now)
        self.assertEqual(len(candles), 2000 - 1)
        self.assertEqual(rep["derived_from"]["interpolated"], 0)
        self.assertEqual(rep["derived_from"]["incomplete_buckets"], 1)
        self.assertEqual(rep["gap_total"], 1)
        self.assertNotEqual(rep["verdict"], "QUALIFIED")                # an unexplained gap is never waved through

    def test_native_bars_take_precedence_over_derivation(self):
        from quorum.lab_runner import qualify
        self._m5("XAUUSD", "BIQUOTE_AGGREGATE")
        self.d1.query("INSERT INTO quorum_candles VALUES ('XAUUSD','BIQUOTE_AGGREGATE',900,?,1,2,0.5,1.5,0)", [self.t0])
        candles, rep = qualify(self.d1, "XAUUSD", "BIQUOTE_AGGREGATE", 900, self.now)
        self.assertEqual(len(candles), 1)
        self.assertNotIn("derived_from", rep)

    def test_aggregation_check_job_matches_and_stores_evidence(self):
        self._m5("XAUUSD", "BIQUOTE_AGGREGATE")
        for i in range(2000):
            p = 100 + ((i * 3) % 7)
            vals = [100 + ((i * 3 + k) % 7) for k in range(3)]
            self.d1.query("INSERT INTO quorum_candles VALUES ('XAUUSD','BIQUOTE_AGGREGATE',900,?,?,?,?,?,0)",
                          [self.t0 + i * 900, vals[0], max(v + 1 for v in vals), min(v - 1 for v in vals), vals[2] + 0.5])
        from quorum.d1 import D1Connection
        out = self.r.h_aggcheck({"params": {"symbol": "XAUUSD", "provider": "BIQUOTE_AGGREGATE", "tf": 900, "day": 1}}, D1Connection(self.d1))
        self.assertEqual(out["status"], "MATCH")
        self.assertEqual(out["mismatched"], 0)
        row = self.d1.query("SELECT report_json FROM lab_quality_reports WHERE dataset_key LIKE '%M5_AGG_CHECK'")
        self.assertEqual(len(row), 1)

    def test_step_index_research_waits_for_verified_cost_and_never_guesses(self):
        from quorum.lab_runner import spread_for
        self.assertEqual(spread_for(self.d1, "XAUUSD"), (0.40, True))
        self.assertEqual(spread_for(self.d1, "STEP_INDEX"), (None, False))
        self.d1.query("INSERT INTO lab_control(k,v,updated_at,updated_by) VALUES ('cost:STEP_INDEX','0.8',1,'owner')")
        self.assertEqual(spread_for(self.d1, "STEP_INDEX"), (0.8, True))
        self.d1.query("UPDATE lab_control SET v='-1' WHERE k='cost:STEP_INDEX'")
        self.assertEqual(spread_for(self.d1, "STEP_INDEX"), (None, False))

    def test_tick_enqueues_step_index_quality_and_slow_target_every_six_hours_only(self):
        from quorum.lab_runner import TARGETS
        self.assertIn(("STEP_INDEX", "DERIV_PUBLIC", 300), TARGETS)
        self.now = (self.now // 21600) * 21600 + 3600          # an hour that is not a multiple of 6
        self.r.tick()
        keys = [j["idem_key"] for j in self.d1.query("SELECT idem_key FROM lab_jobs WHERE kind='DATA_QUALITY'")]
        self.assertTrue(any(k.startswith("STEP_INDEX:DERIV_PUBLIC:300:") for k in keys))
        self.assertFalse(any(k.startswith("STEP_INDEX:DERIV_PUBLIC:900:") for k in keys))
        self.assertTrue(self.d1.query("SELECT 1 FROM lab_jobs WHERE kind='AGGREGATION_CHECK' LIMIT 1"))


class StepIndexDiscoveryRunner(unittest.TestCase):
    def test_seed_runs_on_tick_and_cost_becomes_provisional_not_verified(self):
        from quorum import step_index_spec as spec
        from quorum.lab_runner import spread_for, alerts_allowed
        d1, clk, r = make()
        r.tick()
        self.assertEqual(spread_for(d1, "STEP_INDEX"), (0.1, True))
        self.assertFalse(alerts_allowed(d1, "STEP_INDEX"))
        self.assertTrue(spec.execution_status(d1)["provisional"])
        n = d1.query("SELECT COUNT(*) n FROM lab_instrument_evidence")[0]["n"]
        r.tick()
        self.assertEqual(d1.query("SELECT COUNT(*) n FROM lab_instrument_evidence")[0]["n"], n)

    def test_discovery_job_is_blocked_without_qualified_bars_and_never_alerts(self):
        d1, clk, r = make()
        r.tick()
        while r.run_one():
            pass
        rows = d1.query("SELECT status FROM lab_jobs WHERE kind='DISCOVERY_ROUND'")
        self.assertEqual(len(rows), 4 + 3 + 1)
        self.assertEqual({r["status"] for r in rows}, {"DONE"})
        self.assertEqual(d1.query("SELECT COUNT(*) n FROM lab_outbox WHERE kind!='DAILY_RESEARCH_REPORT'")[0]["n"], 0)


class ExecutionGateCannotBeBypassed(unittest.TestCase):
    def _strategy(self, d1, aid="a1"):
        d1.query("INSERT INTO lab_strategies VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", [aid, aid, None, "s.pine", "pine", "h", "src", "STEP_INDEX", "DERIV_PUBLIC", 300, 1, "owner"])

    def test_step_index_discovery_and_demo_notices_are_blocked_until_every_item_is_verified(self):
        from quorum import lab_outbox, step_index_spec as spec
        d1, clk, r = make()
        r.tick()
        self._strategy(d1)
        for kind in lab_outbox.GATED_KINDS:
            self.assertEqual(lab_outbox.enqueue(d1, kind, artifact_id="a1", key="k", message="m", evidence_ref="e", now=clk.t), "BLOCKED_EXECUTION_UNVERIFIED")
        self.assertEqual(d1.query("SELECT COUNT(*) n FROM lab_outbox WHERE kind IN ('VERIFIED_RESEARCH_DISCOVERY','DEMO_REVIEW_ELIGIBLE')")[0]["n"], 0)
        d1.query("INSERT INTO lab_control(k,v,updated_at,updated_by) VALUES ('strategy_profile:a1','acct-1',1,'owner')")
        for f in spec.REQUIRED_VERIFICATIONS[:-1]:
            spec.record_verification(d1, f, "ok", "unit-test source", clk.t, recorded_by="test", provider="DERIV_PUBLIC", profile="acct-1")
        self.assertEqual(lab_outbox.enqueue(d1, "DEMO_REVIEW_ELIGIBLE", artifact_id="a1", key="k", message="m", evidence_ref="e", now=clk.t), "BLOCKED_EXECUTION_UNVERIFIED")
        spec.record_verification(d1, spec.REQUIRED_VERIFICATIONS[-1], "ok", "unit-test source", clk.t, recorded_by="test", provider="DERIV_PUBLIC", profile="acct-1")
        # execution is verified now, but a demo-eligibility notice also needs a complete manual demo package (research and prospective evidence)
        self.assertEqual(lab_outbox.enqueue(d1, "DEMO_REVIEW_ELIGIBLE", artifact_id="a1", key="k", message="m", evidence_ref="e", now=clk.t), "BLOCKED_PACKAGE_INCOMPLETE")

    def _verify_all(self, d1, clk, provider, profile):
        from quorum import step_index_spec as spec
        for f in spec.REQUIRED_VERIFICATIONS:
            spec.record_verification(d1, f, "ok", "unit-test source", clk.t, recorded_by="test", provider=provider, profile=profile)

    def test_evidence_of_one_provider_never_authorises_a_candidate_on_another(self):
        from quorum import lab_outbox, demo_package, step_index_spec as spec
        d1, clk, r = make()
        r.tick()
        self._strategy(d1)                                                                  # a1: STEP_INDEX on DERIV_PUBLIC
        d1.query("INSERT INTO lab_strategies VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", ["a2", "a2", None, "s.pine", "pine", "h2", "src", "STEP_INDEX", "CTRADER_DERIV_DEMO_NATIVE", 300, 1, "owner"])
        for aid in ("a1", "a2"):
            d1.query("INSERT INTO lab_control(k,v,updated_at,updated_by) VALUES (?,?,1,'owner')", ["strategy_profile:" + aid, "acct-1"])
        self._verify_all(d1, clk, "DERIV_PUBLIC", "acct-1")                                 # complete verified evidence, but for the OTHER provider
        self.assertTrue(spec.execution_status_for(d1, "a1")["verified"])
        self.assertFalse(spec.execution_status_for(d1, "a2")["verified"])
        self.assertEqual(lab_outbox.enqueue(d1, "DEMO_REVIEW_ELIGIBLE", artifact_id="a2", key="k", message="m", evidence_ref="e", now=clk.t), "BLOCKED_EXECUTION_UNVERIFIED")
        pkg, missing = demo_package.build_package(d1, "a2")
        self.assertIn("execution_assumptions", missing)
        self.assertIsNone(pkg["execution_assumptions"])

    def test_evidence_of_another_account_profile_does_not_apply(self):
        from quorum import step_index_spec as spec
        d1, clk, r = make()
        r.tick()
        self._strategy(d1)
        d1.query("INSERT INTO lab_control(k,v,updated_at,updated_by) VALUES ('strategy_profile:a1','acct-2',1,'owner')")
        self._verify_all(d1, clk, "DERIV_PUBLIC", "acct-1")
        self.assertFalse(spec.execution_status_for(d1, "a1")["verified"])

    def test_identity_that_cannot_be_established_fails_closed(self):
        from quorum import lab_outbox, step_index_spec as spec
        d1, clk, r = make()
        r.tick()
        self._strategy(d1)                                                                  # no account profile bound to a1
        self._verify_all(d1, clk, "DERIV_PUBLIC", "acct-1")
        self.assertFalse(spec.execution_status_for(d1, "a1")["verified"])
        self.assertFalse(spec.execution_status_for(d1, "nope")["verified"])
        self.assertEqual(lab_outbox.enqueue(d1, "VERIFIED_RESEARCH_DISCOVERY", artifact_id="a1", key="k", message="m", evidence_ref="e", now=clk.t), "BLOCKED_EXECUTION_UNVERIFIED")

    def test_legacy_unscoped_verified_rows_never_apply(self):
        from quorum import step_index_spec as spec
        d1, clk, r = make()
        r.tick()
        self._strategy(d1)
        d1.query("INSERT INTO lab_control(k,v,updated_at,updated_by) VALUES ('strategy_profile:a1','acct-1',1,'owner')")
        for i, f in enumerate(spec.REQUIRED_VERIFICATIONS):
            d1.query("INSERT INTO lab_instrument_evidence VALUES (?,?,?,?,?,?,?,?,?,?)", [f"old{i}", "STEP_INDEX", f, '"ok"', "VERIFIED", "legacy", None, "owner/operator supplied verification", 1, "t"])
        st = spec.execution_status_for(d1, "a1")
        self.assertFalse(st["verified"])
        self.assertGreaterEqual(st["unscoped_verified_rows_ignored"], len(spec.REQUIRED_VERIFICATIONS))

    def test_other_markets_are_blocked_until_their_own_execution_evidence_is_verified(self):
        """Owner policy 2026-12-23: unverified execution assumptions never produce a discovery or demo notice, for any instrument."""
        from quorum import lab_outbox
        d1, clk, r = make()
        d1.query("INSERT INTO lab_strategies VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", ["x", "x", None, "s.pine", "pine", "h", "src", "BTCUSD", "BIQUOTE_AGGREGATE", 300, 1, "owner"])
        self.assertEqual(lab_outbox.enqueue(d1, "DEMO_REVIEW_ELIGIBLE", artifact_id="x", key="k", message="m", evidence_ref="e", now=clk.t), "BLOCKED_EXECUTION_UNVERIFIED")
        self.assertEqual(lab_outbox.enqueue(d1, "DEMO_REVIEW_ELIGIBLE", artifact_id="missing", key="k", message="m", evidence_ref="e", now=clk.t), "BLOCKED_EXECUTION_UNVERIFIED")   # unresolved artifact fails closed


class DiscoveryCrashRecovery(unittest.TestCase):
    """Controlled, isolated: in-memory database, fake clock, patched qualification. Nothing here touches production."""

    def _env(self):
        from unittest import mock
        from tests.test_step_discovery import series
        d1, clk, r = make()
        r.queue.enqueue("DISCOVERY_ROUND", "BTCUSD:BIQUOTE_AGGREGATE:300:T", {"symbol": "BTCUSD", "provider": "BIQUOTE_AGGREGATE", "tf": 300}, clk.t)
        cs = series(61, n=3800)
        patches = [mock.patch("quorum.lab_runner.qualify", lambda *a, **k: (cs, {"reason": "TEST", "qualified_bars": len(cs)})),
                   mock.patch("quorum.lab_runner.qualified_candles", lambda c, q: c)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        return d1, clk, r

    def _states(self, d1):
        return d1.query("SELECT COUNT(DISTINCT artifact_id) n FROM rl_states")[0]["n"]

    def test_crash_mid_round_rolls_back_then_a_retry_completes_exactly_once(self):
        from unittest import mock
        import quorum.step_discovery as sd
        d1, clk, r = self._env()
        real = sd.discovery_round

        def crash(ledger, store, **kw):
            real(ledger, store, **kw)                 # partial work is written through the fenced connection...
            raise RuntimeError("simulated crash before commit")      # ...and the process dies
        with mock.patch.object(sd, "discovery_round", crash):
            self.assertEqual(r.run_one(), "FAILED")
        # Reads flush pending writes by design, so partial registrations from the crashed attempt may persist. They must not be orphaned.
        partial = self._states(d1)
        self.assertIn(partial, (0, 20))
        clk.t += 3600
        self.assertEqual(r.run_one(), "DONE")
        self.assertEqual(self._states(d1), 20)         # the retry resumed the same 20 candidates; it did not register another 20
        from quorum.research_ledger import ResearchLedger
        led = ResearchLedger(d1 if False else __import__("quorum.d1", fromlist=["D1Connection"]).D1Connection(d1))
        ids = [x["artifact_id"] for x in d1.query("SELECT DISTINCT artifact_id FROM rl_states")]
        self.assertTrue(ids)
        self.assertFalse([i for i in ids if led.state(i) == "DRAFT"])      # no candidate left unevaluated
        self.assertIsNone(r.run_one())                 # the job is not run twice
        self.assertEqual(d1.query("SELECT COUNT(*) n FROM lab_jobs WHERE kind='DISCOVERY_ROUND' AND status='DONE'")[0]["n"], 1)

    def test_superseded_worker_cannot_double_register_candidates_or_open_a_holdout(self):
        d1, clk, a = self._env()
        b = Runner(d1, "runner-B", clock=clk, sleep=lambda s: None)
        orig = a.handlers["DISCOVERY_ROUND"]

        def stalled(job, conn):
            clk.t += LEASE_SECONDS + 1                 # A stalls past its lease
            self.assertEqual(b.run_one(), "DONE")      # B takes over and finishes
            return orig(job, conn)                     # A wakes up and tries to write
        a.handlers["DISCOVERY_ROUND"] = stalled
        self.assertEqual(a.run_one(), "STALE")
        self.assertEqual(self._states(d1), 20)         # B's single round only
        self.assertEqual(d1.query("SELECT COUNT(*) n FROM rl_holdouts")[0]["n"], 0)


class NativeQualityTargetTests(unittest.TestCase):
    NATIVE = "DERIV_CTRADER_DEMO"

    def _put(self, d1, provider, epochs, base=100.0):
        for i, e in enumerate(epochs):
            d1.query("INSERT INTO quorum_candles VALUES (?,?,?,?,?,?,?,?,NULL,0)", ["STEP_INDEX", provider, 300, e, base + i * 0.1, base + i * 0.1 + 0.2, base + i * 0.1 - 0.2, base + i * 0.1 + 0.05])

    def test_native_stream_is_a_separate_hourly_target(self):
        from quorum.lab_runner import TARGETS, SLOW_TARGETS
        self.assertIn(("STEP_INDEX", self.NATIVE, 300), TARGETS)
        self.assertNotIn(("STEP_INDEX", self.NATIVE, 300), SLOW_TARGETS)
        self.assertIn(("STEP_INDEX", "DERIV_PUBLIC", 300), TARGETS)       # the public feed is still its own target

    def test_native_report_is_keyed_separately_and_never_qualified_while_gaps_are_unexplained(self):
        d1, clk, r = make()
        start = (clk.t // 300) * 300 - 300 * 400
        epochs = [start + 300 * i for i in range(150)] + [start + 300 * i for i in range(200, 400)]     # a 50-slot hole, nothing invented
        self._put(d1, self.NATIVE, epochs)
        r.queue.enqueue("DATA_QUALITY", "native-test", {"symbol": "STEP_INDEX", "provider": self.NATIVE, "tf": 300, "bucket": clk.t // 3600}, clk.t)
        self.assertEqual(r.run_one(), "DONE")
        rows = d1.query("SELECT dataset_key, report_json FROM lab_quality_reports")
        self.assertEqual([x["dataset_key"] for x in rows], ["STEP_INDEX:" + self.NATIVE + ":300"])
        q = json.loads(rows[0]["report_json"])
        self.assertEqual(q["bars"], 350)                                   # stored count equals what exists; no candle fabricated
        self.assertNotEqual(q["verdict"], "QUALIFIED")
        self.assertLess(q["qualified_bars"], 1000)
        self.assertEqual(q["gap_total"], 1)
        self.assertEqual(d1.query("SELECT COUNT(*) AS n FROM quorum_candles")[0]["n"], 350)
        self.assertEqual(d1.query("SELECT COUNT(*) AS n FROM quorum_candles WHERE provider='DERIV_PUBLIC'")[0]["n"], 0)

    def test_public_candles_do_not_leak_into_the_native_assessment(self):
        d1, clk, r = make()
        start = (clk.t // 300) * 300 - 300 * 100
        self._put(d1, "DERIV_PUBLIC", [start + 300 * i for i in range(100)])
        r.queue.enqueue("DATA_QUALITY", "native-empty", {"symbol": "STEP_INDEX", "provider": self.NATIVE, "tf": 300, "bucket": clk.t // 3600}, clk.t)
        self.assertEqual(r.run_one(), "DONE")
        q = json.loads(d1.query("SELECT report_json FROM lab_quality_reports WHERE dataset_key=?", ["STEP_INDEX:" + self.NATIVE + ":300"])[0]["report_json"])
        self.assertEqual(q["bars"], 0)
        self.assertNotEqual(q["verdict"], "QUALIFIED")

    def test_native_assessment_does_not_schedule_research_or_touch_holdouts(self):
        from quorum.lab_runner import DISCOVERY_MARKETS
        self.assertNotIn(("STEP_INDEX", self.NATIVE), list(DISCOVERY_MARKETS))
