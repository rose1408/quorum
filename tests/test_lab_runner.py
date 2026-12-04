import json
import unittest

from quorum.d1 import SqliteD1, D1QuotaError
from quorum.lab_jobs import LEASE_SECONDS, MAX_ATTEMPTS, JobQueue
from quorum.lab_runner import Runner, data_quality, load_candles, STRATEGY_SCHEMA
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
    for c in cs:
        d1.query("INSERT INTO quorum_candles VALUES (?,?,?,?,?,?,?,?,NULL,0)", [sym, "BIQUOTE_AGGREGATE", 300, c.ts, c.open, c.high, c.low, c.close])


class RunnerTests(unittest.TestCase):
    def test_tick_is_idempotent_within_a_bucket(self):
        d1, clk, r = make()
        a = r.tick()
        r.tick()
        self.assertEqual(a, 3)
        self.assertEqual(r.queue.summary(), {"PENDING": 3})
        clk.t += 3600
        r.tick()
        self.assertEqual(r.queue.summary(), {"PENDING": 6})

    def test_quality_report_flags_gaps_and_is_stored(self):
        d1, clk, r = make()
        cs = walk(1, 100)
        put_candles(d1, "XAUUSD", cs[:50] + cs[60:])
        r.tick()
        while r.run_one():
            pass
        rep = d1.query("SELECT report_json FROM lab_quality_reports WHERE dataset_key='XAUUSD:BIQUOTE_AGGREGATE:300'")
        q = json.loads(rep[0]["report_json"])
        self.assertEqual((q["gap_count"], q["missing_bars_unclassified"], q["verdict"]), (1, 10, "HAS_UNCLASSIFIED_GAPS"))
        self.assertEqual(r.queue.summary().get("DONE"), 3)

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
        put_candles(d1, "XAUUSD", cs)
        d1.query("INSERT INTO lab_strategies VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                 ["art1", "art1", None, "t.pine", "pine", "h", SRC, "XAUUSD", "BIQUOTE_AGGREGATE", 300, 1, "owner"])
        r.tick()
        while r.run_one():
            pass
        job = d1.query("SELECT status,result_json FROM lab_jobs WHERE kind='RESEARCH_ROUND'")[0]
        self.assertEqual(job["status"], "DONE")
        self.assertIsNotNone(json.loads(job["result_json"])["status"])  # whatever the gates decided is recorded; no outcome is forced
        self.assertGreater(d1.query("SELECT COUNT(*) n FROM evolution_artifacts")[0]["n"], 0)

    def test_uploaded_strategies_are_immutable(self):
        d1, clk, r = make()
        d1.query("INSERT INTO lab_strategies VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", ["a", "a", None, "f", "pine", "h", "x", "US30", "P", 300, 1, "o"])
        with self.assertRaises(Exception):
            d1.query("UPDATE lab_strategies SET source_text='y'")


if __name__ == "__main__":
    unittest.main()
