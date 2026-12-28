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
        self.assertEqual(by["dead-1"]["status"], "INTERRUPTED")                   # reaped by the next run: history says what happened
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


class Gaps(unittest.TestCase):
    """The four verification gaps: private-unavailable end to end, 40-minute heartbeat and duplicate protection, stale recovery, projected cap."""

    def setUp(self):
        self.d1, self.clk, self.r = make()
        self.addCleanup(self.d1.close)

    def test_private_package_unavailable_end_to_end_through_main(self):
        env = {"QUORUM_PRIVATE_MODE": "required", "QUORUM_PRIVATE_PACKAGE_DIR": "/nonexistent/private-package", "CF_ACCOUNT_ID": "a", "CF_D1_DATABASE_ID": "b",
               "CF_API_TOKEN": "t", "RUNNER_MODE": "drain", "GITHUB_RUN_ID": "900", "GITHUB_RUN_ATTEMPT": "1"}
        with mock.patch.dict("os.environ", env, clear=False), mock.patch("quorum.d1.RestD1", return_value=self.d1), mock.patch("sys.stderr"):
            code = lab_runner.main([])
        self.assertEqual(code, 3, "no research without a verified private package")
        row = runs(self.d1)
        self.assertEqual([(x["run_id"], x["stop_reason"], x["status"]) for x in row], [("900-1", "PRIVATE_UNAVAILABLE", "ENDED")])
        self.assertEqual(self.d1.query("SELECT COUNT(*) n FROM lab_jobs")[0]["n"], 0, "nothing was scheduled or claimed")

    def test_heartbeat_is_renewed_throughout_a_forty_minute_run_and_a_second_run_is_refused_every_time(self):
        beats, refused = [], []
        real_beat, real_exec = rr.beat, lab_runner.Runner._execute

        def exec_slow(runner, job):
            self.clk.t += 400                                  # each job takes ~6.7 minutes: 6 jobs fill the 40-minute window
            out = real_exec(runner, job)
            go(self.d1, self.clk, GITHUB_RUN_ID=str(2000 + len(refused)))      # a duplicate invocation arrives mid-run
            refused.append(self.d1.query("SELECT stop_reason FROM lab_runner_runs WHERE run_id=?", [str(2000 + len(refused)) + "-1"])[0]["stop_reason"])
            return out

        def beat(backend, run_id, now, stats):
            beats.append(now)
            return real_beat(backend, run_id, now, stats)

        with mock.patch.object(rr, "beat", beat), mock.patch.object(lab_runner.Runner, "_execute", exec_slow):
            go(self.d1, self.clk, RUNNER_MAX_JOBS=100)
        main_run = [x for x in runs(self.d1) if x["run_id"] == "100-1"][0]
        self.assertGreaterEqual(main_run["duration_s"], 40 * 60 - 1)
        self.assertTrue(beats)
        gaps = [b - a for a, b in zip(beats, beats[1:])]
        self.assertLess(max(gaps), rr.STALE_AFTER, "the run is never visible as stale while it is alive")
        self.assertTrue(refused and all(r == "ALREADY_RUNNING" for r in refused), refused)

    def test_staleness_thresholds_are_consistent_with_job_and_lease_limits(self):
        from quorum.lab_jobs import LEASE_SECONDS
        self.assertEqual(rr.JOB_TIME_LIMIT, lab_runner.JOB_TIME_LIMIT)
        self.assertGreater(rr.STALE_AFTER, rr.JOB_TIME_LIMIT + lab_runner.HEARTBEAT_EVERY, "a live run mid-job is never mistaken for a dead one")
        self.assertGreater(LEASE_SECONDS, rr.JOB_TIME_LIMIT, "a job inside its time limit never loses its lease")
        self.assertLess(rr.worst_case_minutes(35 * 60) , 50, "the deployed loop bound plus one job and overhead fits inside timeout-minutes: 50")

    def test_a_killed_run_is_reaped_its_job_resumes_exactly_once_and_its_minutes_count(self):
        rr.ensure(self.d1)
        rr.start(self.d1, "dead-1", self.clk(), interval_s=7200, max_jobs=40, max_seconds=2400)
        self.r.tick()
        job = self.r.queue.claim("gha-dead-1", self.clk())            # the killed run held this job when it died
        self.assertIsNotNone(job)
        self.clk.t += 7200
        go(self.d1, self.clk)
        by = {x["run_id"]: x for x in runs(self.d1)}
        self.assertEqual((by["dead-1"]["status"], by["dead-1"]["stop_reason"]), ("INTERRUPTED", "STALE_HEARTBEAT"))
        self.assertEqual(by["dead-1"]["billed_minutes_est"], rr.worst_case_minutes(2400), "a killed run is counted at the worst case, never at zero")
        row = self.d1.query("SELECT status,attempts FROM lab_jobs WHERE job_id=?", [job["job_id"]])[0]
        self.assertEqual((row["status"], row["attempts"]), ("DONE", 2), "resumed once after the lease expired, completed once")
        self.assertEqual(self.d1.query("SELECT COUNT(*) n FROM lab_jobs WHERE job_id=? AND status='DONE'", [job["job_id"]])[0]["n"], 1)

    def test_cap_accounts_for_the_projected_next_invocation_and_overhead(self):
        worst = rr.worst_case_minutes(40 * 60)
        self.assertEqual(worst, 52)                                         # 40 min loop + one 10 min job + 90 s overhead, rounded up
        rr.ensure(self.d1)
        rr.record_unstarted(self.d1, "old", self.clk() - 3600, "IDLE_DRAINED", 7200)
        for used, expect in ((1200 - worst, "IDLE_DRAINED"), (1200 - worst + 1, "MONTHLY_MINUTE_CAP")):
            self.d1.query("UPDATE lab_runner_runs SET billed_minutes_est=?", [used])
            self.d1.query("DELETE FROM lab_runner_runs WHERE run_id<>'old'")
            go(self.d1, self.clk, GITHUB_RUN_ID=str(used))
            self.assertEqual([x for x in runs(self.d1) if x["run_id"] == f"{used}-1"][0]["stop_reason"], expect, used)

    def test_an_unfinished_run_counts_at_the_worst_case_in_the_projection(self):
        rr.ensure(self.d1)
        rr.start(self.d1, "live", self.clk(), interval_s=7200, max_jobs=40, max_seconds=2400)        # RUNNING, heartbeat fresh, no cost recorded yet
        self.assertEqual(rr.month_minutes(self.d1, self.clk(), unfinished_cost=52), 52)
        self.assertEqual(rr.month_minutes(self.d1, self.clk()), 0)

    def test_an_idle_run_is_billed_at_least_the_overhead_not_zero(self):
        go(self.d1, self.clk)
        self.assertGreaterEqual(runs(self.d1)[0]["billed_minutes_est"], 2)


if __name__ == "__main__":
    unittest.main()
