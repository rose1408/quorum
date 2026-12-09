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
        a = r.tick()
        r.tick()
        self.assertEqual(a, 4)
        self.assertEqual(r.queue.summary(), {"PENDING": 4})
        clk.t += 3600
        r.tick()
        self.assertEqual(r.queue.summary(), {"PENDING": 8})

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
        self.assertEqual(r.queue.summary().get("DONE"), 4)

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
        self.assertEqual(kinds, {"DATA_QUALITY", "ALERT_CHECK"})

    def test_outbox_dedupe_cooldown_retry_dead_letter(self):
        from quorum import lab_outbox as ob
        k = "VERIFIED_RESEARCH_DISCOVERY"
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
        self.assertEqual(self.d1.query("SELECT COUNT(*) n FROM lab_outbox")[0]["n"], 1)


class EndToEnd(unittest.TestCase):
    """Upload -> validate -> research -> alert -> automatic prospective paper testing, all inside the D1-backed runner.
    Candles are synthetic TEST data; the holdout margin is relaxed for this fixture only (as in test_pine_paper)."""

    def test_full_cycle_without_a_manual_step(self):
        from unittest import mock
        from quorum import pine_lab
        from tests.test_pine_lab import planted
        data = planted(3, 9000)
        cut = 6000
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
        self.assertGreaterEqual(d1.query("SELECT COUNT(*) n FROM lab_outbox WHERE kind='VERIFIED_RESEARCH_DISCOVERY'")[0]["n"], 1)  # hourly ALERT_CHECK moved the discovery into the outbox


from quorum.lab_runner import PAPER_STEP_SECONDS as PAPER_BUCKET  # noqa: E402

if __name__ == "__main__":
    unittest.main()
