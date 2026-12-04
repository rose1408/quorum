"""Persistent, idempotent research job queue stored in D1 (single source of truth for cloud research).

- A job is identified by (kind, idempotency_key): enqueueing the same experiment twice returns the same job.
- Workers take a lease; a crashed worker's lease expires and the job is retried (restart recovery).
- Attempts are capped; exhausted jobs become FAILED and stay on record (never silently dropped).
- A daily row budget stops the runner before it can exhaust the D1 free tier.
- Jobs carry only structured parameters and content hashes. Uploaded strategy source is never executed:
  it is parsed by the sandboxed Pine interpreter in quorum.pine.
"""
from __future__ import annotations
import hashlib, json
from .d1 import D1QuotaError

KINDS = ("RESEARCH_ROUND", "PAPER_STEP", "ALERT_CHECK", "DATA_QUALITY")
MAX_ATTEMPTS = 3
LEASE_SECONDS = 900
DAILY_ROW_BUDGET = 1_000_000  # research runner share of the 5M/day D1 free read allowance

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS lab_jobs(
        job_id TEXT PRIMARY KEY, kind TEXT NOT NULL, idem_key TEXT NOT NULL, params_json TEXT NOT NULL,
        status TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, lease_owner TEXT, lease_until INTEGER,
        created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL, result_json TEXT, error TEXT,
        UNIQUE(kind, idem_key))""",
    "CREATE INDEX IF NOT EXISTS lab_jobs_status ON lab_jobs(status, lease_until)",
]


def job_id(kind, idem_key):
    return hashlib.sha256(f"{kind}\0{idem_key}".encode()).hexdigest()[:24]


class JobQueue:
    def __init__(self, d1, daily_budget=DAILY_ROW_BUDGET):
        self.d1 = d1
        self.daily_budget = daily_budget
        for sql in SCHEMA:
            d1.query(sql)

    def enqueue(self, kind, idem_key, params, now):
        if kind not in KINDS:
            raise ValueError("unknown job kind")
        jid = job_id(kind, idem_key)
        self.d1.query(
            "INSERT OR IGNORE INTO lab_jobs(job_id,kind,idem_key,params_json,status,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",
            [jid, kind, idem_key, json.dumps(params, sort_keys=True), "PENDING", now, now])
        return jid

    def budget_ok(self):
        return (self.d1.reads + self.d1.writes) < self.daily_budget

    def claim(self, owner, now):
        """Take one runnable job (pending, or lease expired). Returns the job dict or None."""
        if not self.budget_ok():
            raise D1QuotaError("RUNNER_DAILY_BUDGET_REACHED")
        rows = self.d1.query(
            "SELECT * FROM lab_jobs WHERE (status='PENDING' OR (status='RUNNING' AND lease_until<?)) AND attempts<? "
            "ORDER BY created_at LIMIT 1", [now, MAX_ATTEMPTS])
        if not rows:
            self._fail_exhausted(now)
            return None
        j = rows[0]
        self.d1.query(
            "UPDATE lab_jobs SET status='RUNNING',attempts=attempts+1,lease_owner=?,lease_until=?,updated_at=? "
            "WHERE job_id=? AND attempts=?", [owner, now + LEASE_SECONDS, now, j["job_id"], j["attempts"]])
        got = self.d1.query("SELECT * FROM lab_jobs WHERE job_id=?", [j["job_id"]])[0]
        if got["lease_owner"] != owner or got["attempts"] != j["attempts"] + 1:
            return None  # another worker won the race
        got["params"] = json.loads(got["params_json"])
        return got

    def _fail_exhausted(self, now):
        self.d1.query(
            "UPDATE lab_jobs SET status='FAILED',error=COALESCE(error,'LEASE_EXPIRED_MAX_ATTEMPTS'),updated_at=? "
            "WHERE status='RUNNING' AND lease_until<? AND attempts>=?", [now, now, MAX_ATTEMPTS])

    def complete(self, jid, owner, result, now):
        self.d1.query("UPDATE lab_jobs SET status='DONE',result_json=?,lease_until=NULL,updated_at=? "
                      "WHERE job_id=? AND lease_owner=? AND status='RUNNING'",
                      [json.dumps(result, sort_keys=True), now, jid, owner])

    def fail(self, jid, owner, error, now):
        self.d1.query("UPDATE lab_jobs SET status=CASE WHEN attempts>=? THEN 'FAILED' ELSE 'PENDING' END,error=?,"
                      "lease_until=NULL,updated_at=? WHERE job_id=? AND lease_owner=? AND status='RUNNING'",
                      [MAX_ATTEMPTS, str(error)[:200], now, jid, owner])

    def summary(self):
        return {r["status"]: r["n"] for r in self.d1.query("SELECT status, COUNT(*) n FROM lab_jobs GROUP BY status")}
