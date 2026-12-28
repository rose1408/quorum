"""Scheduled drain-mode runner (private-repo architecture): bounded, durable, observable, non-duplicating. Isolated; nothing here touches production."""
import json
import unittest
from unittest import mock

from quorum import lab_runner, runner_runs as rr
from quorum.d1 import D1QuotaError
from tests.test_lab_runner import make, Clock

ENV = {"GITHUB_RUN_ID": "100", "GITHUB_RUN_ATTEMPT": "1", "RUNNER_INTERVAL_SECONDS": "7200", "RUNNER_MAX_JOBS": "40", "RUNNER_MONTHLY_MINUTES_CAP": "1200"}


def go(d1, clk, **env):
    e = dict(ENV, **{k: str(v) for k, v in env.items()})
    return lab_runner.drain_main(d1, "gha-" + e["GITHUB_RUN_ID"], 40, 120, clock=clk, env=e)


def runs(d1):
    return d1.query("SELECT * FROM lab_runner_runs ORDER BY started_at, run_id")


class Drain(unittest.TestCase):
    def setUp(self):
        self.d1, self.clk, self.r = make()
        self.addCleanup(self.d1.close)

    def test_a_run_drains_then_exits_and_leaves_one_durable_record(self):
        self.assertEqual(go(self.d1, self.clk), 0)
        row = runs(self.d1)
        self.assertEqual(len(row), 1)
        self.assertEqual(row[0]["status"], "ENDED")
        self.assertEqual(row[0]["stop_reason"], "IDLE_DRAINED")
        self.assertGreaterEqual(row[0]["billed_minutes_est"], 1)
        self.assertEqual(row[0]["backlog_end"], 0)
        self.assertEqual(row[0]["interval_s"], 7200)

    def test_jobs_per_invocation_are_bounded_and_unfinished_work_continues_next_run_exactly_once(self):
        self.assertEqual(go(self.d1, self.clk, RUNNER_MAX_JOBS=2), 0)
        first = runs(self.d1)[0]
        self.assertEqual(first["stop_reason"], "MAX_JOBS")
        self.assertEqual(first["jobs_done"] + first["jobs_failed"] + first["jobs_stale"], 2)
        self.assertGreater(first["backlog_end"], 0, "work remains for the next scheduled run")
        done_before = {x["job_id"] for x in self.d1.query("SELECT job_id FROM lab_jobs WHERE status='DONE'")}
        self.clk.t += 7200
        go(self.d1, self.clk, GITHUB_RUN_ID="101", RUNNER_MAX_JOBS=1000)
        self.assertEqual(runs(self.d1)[-1]["stop_reason"], "IDLE_DRAINED")
        attempts = self.d1.query("SELECT MAX(attempts) m FROM lab_jobs WHERE status='DONE'")[0]["m"]
        self.assertEqual(attempts, 1, "no job was executed twice across the two invocations")
        self.assertTrue(done_before <= {x["job_id"] for x in self.d1.query("SELECT job_id FROM lab_jobs WHERE status='DONE'")})

    def test_a_concurrent_second_run_does_not_duplicate_work(self):
        rr.ensure(self.d1)
        rr.start(self.d1, "other-1", self.clk(), interval_s=7200, max_jobs=40, max_seconds=2400)
        self.assertEqual(go(self.d1, self.clk), 0)
        mine = [x for x in runs(self.d1) if x["run_id"] == "100-1"][0]
        self.assertEqual(mine["stop_reason"], "ALREADY_RUNNING")
        self.assertEqual(self.d1.query("SELECT COUNT(*) n FROM lab_jobs")[0]["n"], 0, "it claimed and scheduled nothing")

    def test_an_interrupted_run_is_visible_and_does_not_block_the_next_one(self):
        rr.ensure(self.d1)
        rr.start(self.d1, "dead-1", self.clk() - 5000, interval_s=7200, max_jobs=40, max_seconds=2400)     # RUNNING, heartbeat long stale
        go(self.d1, self.clk)
        by = {x["run_id"]: x for x in runs(self.d1)}
        self.assertEqual(by["dead-1"]["status"], "RUNNING")                       # left as found: the dashboard classifies it as interrupted
        self.assertEqual(by["100-1"]["status"], "ENDED")

    def test_monthly_minute_cap_self_limits_before_any_work_and_is_recorded(self):
        rr.ensure(self.d1)
        for i in range(3):
            rr.record_unstarted(self.d1, f"old-{i}", self.clk() - 86400 * (i + 1), "IDLE_DRAINED", 7200)
        self.d1.query("UPDATE lab_runner_runs SET billed_minutes_est=500")
        go(self.d1, self.clk, RUNNER_MONTHLY_MINUTES_CAP=1200)
        last = runs(self.d1)[-1]
        self.assertEqual(last["stop_reason"], "MONTHLY_MINUTE_CAP")
        self.assertEqual(self.d1.query("SELECT COUNT(*) n FROM lab_jobs")[0]["n"], 0)

    def test_d1_quota_stops_the_run_with_a_named_reason(self):
        with mock.patch.object(lab_runner.JobQueue, "claim", side_effect=D1QuotaError("RUNNER_DAILY_BUDGET_REACHED")):
            go(self.d1, self.clk)
        self.assertEqual(runs(self.d1)[0]["stop_reason"], "BUDGET_D1")

    def test_governance_unavailable_stops_the_run_instead_of_burning_minutes(self):
        with mock.patch.object(lab_runner.Runner, "_execute", return_value="FAILED"), mock.patch.object(lab_runner.Runner, "_last_failure_was_governance", return_value=True):
            go(self.d1, self.clk)
        row = runs(self.d1)[0]
        self.assertEqual(row["stop_reason"], "GOVERNANCE_UNAVAILABLE")
        self.assertEqual(row["jobs_failed"], 1)

    def test_a_crash_leaves_an_interrupted_record_not_a_false_success(self):
        with mock.patch.object(lab_runner.Runner, "_execute", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                go(self.d1, self.clk)
        row = runs(self.d1)[0]
        self.assertEqual((row["status"], row["stop_reason"]), ("INTERRUPTED", "CRASHED"))

    def test_without_a_durable_run_history_no_unobserved_research_starts(self):
        real = self.d1.query
        def deny(sql, *a, **k):
            if "lab_runner_runs" in sql:
                raise RuntimeError("table creation refused")
            return real(sql, *a, **k)
        with mock.patch.object(self.d1, "query", side_effect=deny):
            self.assertEqual(go(self.d1, self.clk), 4)
        self.assertEqual(self.d1.query("SELECT COUNT(*) n FROM lab_jobs")[0]["n"], 0)

    def test_market_data_is_never_touched_by_the_research_runner(self):
        before = self.d1.query("SELECT COUNT(*) n FROM quorum_candles")[0]["n"]
        go(self.d1, self.clk)
        self.assertEqual(self.d1.query("SELECT COUNT(*) n FROM quorum_candles")[0]["n"], before)

    def test_run_records_hold_counts_and_reasons_only(self):
        go(self.d1, self.clk)
        cols = {r["name"] for r in self.d1.query("PRAGMA table_info(lab_runner_runs)")}
        self.assertFalse(cols & {"params_json", "result_json", "error", "source_text", "detail"})


if __name__ == "__main__":
    unittest.main()
