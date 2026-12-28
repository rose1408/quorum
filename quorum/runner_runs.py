"""Durable run history for the scheduled drain-mode research runner (additive table, created by the runner itself like its other diagnostics tables).

One row per scheduled invocation. It lets the dashboard tell 'healthy and waiting for the next scheduled run' from 'the schedule stopped', and lets the owner
measure the real billed minutes of a trial. It records counts, times and reasons only: never anything about a job's content."""
import math

SCHEMA = """CREATE TABLE IF NOT EXISTS lab_runner_runs(
    run_id TEXT PRIMARY KEY, started_at INTEGER NOT NULL, heartbeat_at INTEGER NOT NULL, ended_at INTEGER, status TEXT NOT NULL,
    stop_reason TEXT, interval_s INTEGER NOT NULL, max_jobs INTEGER, max_seconds INTEGER,
    jobs_done INTEGER NOT NULL DEFAULT 0, jobs_failed INTEGER NOT NULL DEFAULT 0, jobs_stale INTEGER NOT NULL DEFAULT 0,
    duration_s INTEGER, billed_minutes_est INTEGER, backlog_start INTEGER, backlog_end INTEGER, oldest_pending_age_start INTEGER, oldest_pending_age_end INTEGER)"""
INDEX = "CREATE INDEX IF NOT EXISTS lab_runner_runs_started ON lab_runner_runs(started_at)"
SETUP_MINUTES = 1                 # checkout + interpreter start: charged even for an idle run
STALE_AFTER = 1200                # a RUNNING row whose heartbeat is older than this is an interrupted run


def ensure(backend):
    backend.query(SCHEMA)
    backend.query(INDEX)


def billed_minutes(duration_s):
    """GitHub bills each job in whole minutes, rounded up; setup is included. An estimate, to be checked against the account's billing page."""
    return max(1, math.ceil(duration_s / 60.0)) + SETUP_MINUTES - 1 if duration_s >= 1 else SETUP_MINUTES


def backlog(backend, now):
    r = backend.query("SELECT COUNT(*) AS n, MIN(created_at) AS oldest FROM lab_jobs WHERE status='PENDING' OR (status='RUNNING' AND lease_until<?)", [now])
    n = r[0]["n"] if r else 0
    oldest = r[0]["oldest"] if r and r[0]["oldest"] is not None else None
    return n, (max(0, now - oldest) if oldest is not None else 0)


def month_minutes(backend, now, window=30 * 86400):
    r = backend.query("SELECT COALESCE(SUM(billed_minutes_est),0) AS m FROM lab_runner_runs WHERE started_at>=? AND billed_minutes_est IS NOT NULL", [now - window])
    return int(r[0]["m"]) if r else 0


def other_active_run(backend, run_id, now):
    r = backend.query("SELECT run_id FROM lab_runner_runs WHERE status='RUNNING' AND run_id<>? AND heartbeat_at>=? LIMIT 1", [run_id, now - STALE_AFTER])
    return r[0]["run_id"] if r else None


def start(backend, run_id, now, *, interval_s, max_jobs, max_seconds):
    n, age = backlog(backend, now)
    backend.query("INSERT OR REPLACE INTO lab_runner_runs(run_id,started_at,heartbeat_at,status,interval_s,max_jobs,max_seconds,backlog_start,oldest_pending_age_start) "
                  "VALUES (?,?,?,'RUNNING',?,?,?,?,?)", [run_id, now, now, interval_s, max_jobs, max_seconds, n, age])


def beat(backend, run_id, now, stats):
    backend.query("UPDATE lab_runner_runs SET heartbeat_at=?,jobs_done=?,jobs_failed=?,jobs_stale=? WHERE run_id=? AND status='RUNNING'",
                  [now, stats.get("DONE", 0), stats.get("FAILED", 0), stats.get("STALE", 0), run_id])


def finish(backend, run_id, now, started, stop_reason, stats, *, status="ENDED"):
    n, age = backlog(backend, now)
    dur = max(0, int(now - started))
    backend.query("UPDATE lab_runner_runs SET ended_at=?,heartbeat_at=?,status=?,stop_reason=?,jobs_done=?,jobs_failed=?,jobs_stale=?,duration_s=?,billed_minutes_est=?,"
                  "backlog_end=?,oldest_pending_age_end=? WHERE run_id=?",
                  [now, now, status, stop_reason, stats.get("DONE", 0), stats.get("FAILED", 0), stats.get("STALE", 0), dur, billed_minutes(dur), n, age, run_id])


def record_unstarted(backend, run_id, now, stop_reason, interval_s):
    """A run that could not start research (private package unavailable, budget self-limit, another run active) still leaves a visible, honest record."""
    backend.query("INSERT OR REPLACE INTO lab_runner_runs(run_id,started_at,heartbeat_at,ended_at,status,stop_reason,interval_s,duration_s,billed_minutes_est) "
                  "VALUES (?,?,?,?,?,?,?,?,?)", [run_id, now, now, now, "ENDED", stop_reason, interval_s, 0, SETUP_MINUTES])
