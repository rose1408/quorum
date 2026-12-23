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
from .d1 import D1QuotaError, D1Connection, render


class StaleFence(Exception):
    pass

KINDS = ("RESEARCH_ROUND", "PAPER_STEP", "ALERT_CHECK", "DATA_QUALITY", "VALIDATE_UPLOAD", "IMPORT_FILE", "AGGREGATION_CHECK", "DISCOVERY_ROUND")
MAX_ATTEMPTS = 3
LEASE_SECONDS = 900
DAILY_ROW_BUDGET = 1_000_000  # research runner share of the 5M/day D1 free read allowance

SCHEMA = [
    """CREATE TABLE IF NOT EXISTS lab_jobs(
        job_id TEXT PRIMARY KEY, kind TEXT NOT NULL, idem_key TEXT NOT NULL, params_json TEXT NOT NULL,
        status TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, fence INTEGER NOT NULL DEFAULT 0, lease_owner TEXT, lease_until INTEGER,
        created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL, result_json TEXT, error TEXT,
        UNIQUE(kind, idem_key))""",
    "CREATE INDEX IF NOT EXISTS lab_jobs_status ON lab_jobs(status, lease_until)",
    # Additive: lets the dashboard read the latest rounds per kind from the end of the index. Rollback: DROP INDEX lab_jobs_kind_updated;
    "CREATE INDEX IF NOT EXISTS lab_jobs_kind_updated ON lab_jobs(kind, updated_at)",
    # A write batch inserts NULL here when its fence is stale; the NOT NULL violation rolls the whole batch back.
    "CREATE TABLE IF NOT EXISTS lab_fence_guard(token INTEGER NOT NULL)",
]


def job_id(kind, idem_key):
    return hashlib.sha256(f"{kind}\0{idem_key}".encode()).hexdigest()[:24]


class JobQueue:
    def __init__(self, d1, daily_budget=DAILY_ROW_BUDGET):
        self.d1 = d1
        self.daily_budget = daily_budget
        self.baseline = 0  # rows this runner already used today in earlier processes (set by the Runner)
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
        return self.baseline + self.d1.reads + self.d1.writes < self.daily_budget

    def claim(self, owner, now):
        """Atomically take one runnable job (pending, or lease expired). Returns the job (with its fencing token) or None."""
        if not self.budget_ok():
            raise D1QuotaError("RUNNER_DAILY_BUDGET_REACHED")
        self._dead_letter(now)
        rows = self.d1.query(
            "SELECT job_id FROM lab_jobs WHERE (status='PENDING' OR (status='RUNNING' AND lease_until<?)) AND attempts<? "
            "ORDER BY created_at LIMIT 1", [now, MAX_ATTEMPTS])
        if not rows:
            return None
        jid = rows[0]["job_id"]
        # One conditional UPDATE is the atomic claim: only a runnable job changes, and every claim bumps the fence.
        self.d1.query(
            "UPDATE lab_jobs SET status='RUNNING',attempts=attempts+1,fence=fence+1,lease_owner=?,lease_until=?,updated_at=? "
            "WHERE job_id=? AND attempts<? AND (status='PENDING' OR (status='RUNNING' AND lease_until<?))",
            [owner, now + LEASE_SECONDS, now, jid, MAX_ATTEMPTS, now])
        got = self.d1.query("SELECT * FROM lab_jobs WHERE job_id=?", [jid])[0]
        if got["lease_owner"] != owner or got["updated_at"] != now or got["status"] != "RUNNING":
            return None  # another worker won the race
        got["params"] = json.loads(got["params_json"])
        return got

    def _dead_letter(self, now):
        self.d1.query(
            "UPDATE lab_jobs SET status='DEAD',error=COALESCE(error,'LEASE_EXPIRED_MAX_ATTEMPTS'),updated_at=? "
            "WHERE status='RUNNING' AND lease_until<? AND attempts>=?", [now, now, MAX_ATTEMPTS])

    def _own(self, job):
        return "job_id=? AND fence=? AND lease_owner=? AND status='RUNNING'", [job["job_id"], job["fence"], job["lease_owner"]]

    def renew(self, job, now):
        w, p = self._own(job)
        self.d1.query(f"UPDATE lab_jobs SET lease_until=?,updated_at=? WHERE {w}", [now + LEASE_SECONDS, now] + p)
        row = self.d1.query("SELECT lease_until FROM lab_jobs WHERE " + w, p)
        return bool(row) and row[0]["lease_until"] == now + LEASE_SECONDS

    def guarded_write(self, job, statements, now):
        """Run evidence-writing statements [(sql, params)] atomically, only while this job still holds the newest fence.
        A stale worker's write rolls back entirely and raises StaleFence."""
        guard = ("INSERT INTO lab_fence_guard(token) SELECT NULL WHERE NOT EXISTS "
                 "(SELECT 1 FROM lab_jobs WHERE job_id=? AND fence=? AND lease_owner=? AND status='RUNNING' AND lease_until>=?)",
                 [job["job_id"], job["fence"], job["lease_owner"], now])
        batch = [guard] + list(statements)
        script = ";\n".join(render(sql, params) for sql, params in batch)
        try:
            self.d1.query(script, ())
        except Exception as e:
            if "lab_fence_guard" in str(e) or "NOT NULL" in str(e):
                raise StaleFence("stale fencing token") from None
            raise

    def complete(self, job, result, now):
        w, p = self._own(job)
        self.d1.query(f"UPDATE lab_jobs SET status='DONE',result_json=?,lease_until=NULL,updated_at=? WHERE {w}",
                      [json.dumps(result, sort_keys=True), now] + p)

    def fail(self, job, error, now):
        w, p = self._own(job)
        self.d1.query(f"UPDATE lab_jobs SET status=CASE WHEN attempts>=? THEN 'DEAD' ELSE 'PENDING' END,error=?,"
                      f"lease_until=NULL,updated_at=? WHERE {w}", [MAX_ATTEMPTS, str(error)[:200], now] + p)

    def summary(self):
        return {r["status"]: r["n"] for r in self.d1.query("SELECT status, COUNT(*) n FROM lab_jobs GROUP BY status")}


def fence_guard_sql(job, now):
    return render(
        "INSERT INTO lab_fence_guard(token) SELECT NULL WHERE NOT EXISTS "
        "(SELECT 1 FROM lab_jobs WHERE job_id=? AND fence=? AND lease_owner=? AND status='RUNNING' AND lease_until>=?)",
        [job["job_id"], job["fence"], job["lease_owner"], now])


class FencedConnection(D1Connection):
    """Every commit starts with the fence guard, so a worker whose lease expired or was superseded cannot persist anything."""
    def __init__(self, backend, job, clock):
        super().__init__(backend)
        self.job = job
        self.clock = clock

    def commit(self):
        if self._pending:
            stmts, self._pending = self._pending, []
            try:
                self.backend.query(";\n".join([fence_guard_sql(self.job, self.clock())] + stmts), ())
            except Exception as e:
                if "lab_fence_guard" in str(e) or "NOT NULL" in str(e):
                    raise StaleFence("stale fencing token") from None
                raise
