"""Autonomous research runner for GitHub Actions (stdlib only; D1 is the single source of truth).

Design rules
- Priority: candle collection and monitoring live in the collectors; this runner only does background research, and
  stops (cleanly) when its D1 daily row budget is reached.
- No busy polling: when no job is runnable it sleeps IDLE_SLEEP seconds; scheduling ticks enqueue at most a handful
  of idempotent jobs per hour bucket.
- Every job write is fenced (see lab_jobs.FencedConnection): an expired/superseded worker cannot overwrite newer results.
- Jobs carry parameters only. Uploaded strategy text is data, parsed by quorum.pine (never executed).
- Real trading and order execution do not exist in this code path.
"""
from __future__ import annotations
import json, time
from types import SimpleNamespace

from .d1 import D1Connection, D1QuotaError
from .lab_jobs import JobQueue, FencedConnection, StaleFence, LEASE_SECONDS

MAX_CANDLES = 60000          # bounded read per job (~7 months of M5)
JOB_TIME_LIMIT = 600         # seconds a single job may run before it is abandoned (lease then expires)
IDLE_SLEEP = 120
TARGETS = (("XAUUSD", "BIQUOTE_AGGREGATE", 300), ("US30", "BIQUOTE_AGGREGATE", 300), ("BTCUSD", "BIQUOTE_AGGREGATE", 300))

STRATEGY_SCHEMA = [
    """CREATE TABLE IF NOT EXISTS lab_strategies(
        artifact_id TEXT PRIMARY KEY, root_id TEXT NOT NULL, parent_id TEXT, filename TEXT NOT NULL, language TEXT NOT NULL,
        source_sha256 TEXT NOT NULL, source_text TEXT NOT NULL, symbol TEXT NOT NULL, provider TEXT NOT NULL,
        timeframe_seconds INTEGER NOT NULL, uploaded_at INTEGER NOT NULL, uploaded_by TEXT NOT NULL)""",
    "CREATE TRIGGER IF NOT EXISTS lab_strategies_no_update BEFORE UPDATE ON lab_strategies BEGIN SELECT RAISE(ABORT,'uploaded strategies are immutable'); END",
    "CREATE TRIGGER IF NOT EXISTS lab_strategies_no_delete BEFORE DELETE ON lab_strategies BEGIN SELECT RAISE(ABORT,'uploaded strategies are immutable'); END",
    """CREATE TABLE IF NOT EXISTS lab_quality_reports(
        dataset_key TEXT NOT NULL, bucket INTEGER NOT NULL, report_json TEXT NOT NULL, created_at INTEGER NOT NULL,
        PRIMARY KEY(dataset_key, bucket))""",
]


def load_candles(d1, symbol, provider, tf, limit=MAX_CANDLES):
    rows = d1.query(
        "SELECT epoch,open,high,low,close FROM (SELECT epoch,open,high,low,close FROM quorum_candles "
        "WHERE symbol=? AND provider=? AND timeframe_seconds=? ORDER BY epoch DESC LIMIT ?) ORDER BY epoch",
        [symbol, provider, tf, limit])
    return [SimpleNamespace(ts=r["epoch"], open=r["open"], high=r["high"], low=r["low"], close=r["close"]) for r in rows]


def data_quality(candles, tf, now):
    """Raw, calendar-agnostic quality report. Gaps are listed, not excused: session/holiday classification is the
    Worker's calendar job, so everything here is reported as UNCLASSIFIED."""
    gaps, bad = [], 0
    for a, b in zip(candles, candles[1:]):
        if b.ts - a.ts > tf:
            gaps.append((a.ts, b.ts, (b.ts - a.ts) // tf - 1))
        if b.ts <= a.ts:
            bad += 1
    insane = sum(1 for c in candles if not (c.low <= min(c.open, c.close) and c.high >= max(c.open, c.close) and c.low > 0))
    return {
        "bars": len(candles), "first": candles[0].ts if candles else None, "last": candles[-1].ts if candles else None,
        "age_seconds": (now - candles[-1].ts) if candles else None, "non_monotonic": bad, "invalid_ohlc": insane,
        "gap_count": len(gaps), "missing_bars_unclassified": sum(g[2] for g in gaps), "largest_gaps": sorted(gaps, key=lambda g: -g[2])[:5],
        "calendar": "none applied (raw)", "verdict": "CLEAN" if not (bad or insane or gaps) else "HAS_UNCLASSIFIED_GAPS" if not (bad or insane) else "INVALID",
    }


class Runner:
    def __init__(self, backend, owner, clock=time.time, sleep=time.sleep, handlers=None):
        self.backend, self.owner, self.clock, self.sleep = backend, owner, (lambda: int(clock())), sleep
        self.queue = JobQueue(backend)
        for sql in STRATEGY_SCHEMA:
            backend.query(sql)
        self.handlers = handlers or {"DATA_QUALITY": self.h_quality, "RESEARCH_ROUND": self.h_round}

    # ---- scheduling: idempotent, bucketed, bounded -------------------------------------------------
    def tick(self):
        now = self.clock()
        hour = now // 3600
        n = 0
        for sym, prov, tf in TARGETS:
            self.queue.enqueue("DATA_QUALITY", f"{sym}:{prov}:{tf}:{hour}", {"symbol": sym, "provider": prov, "tf": tf, "bucket": hour}, now)
            n += 1
        # research: one round per uploaded strategy that has not been researched against the current data day
        day = now // 86400
        for r in self.backend.query("SELECT artifact_id,symbol,provider,timeframe_seconds FROM lab_strategies ORDER BY uploaded_at LIMIT 20"):
            self.queue.enqueue("RESEARCH_ROUND", f"{r['artifact_id']}:{day}",
                               {"artifact_id": r["artifact_id"], "symbol": r["symbol"], "provider": r["provider"], "tf": r["timeframe_seconds"], "day": day}, now)
            n += 1
        return n

    # ---- handlers -----------------------------------------------------------------------------------
    def h_quality(self, job, conn):
        p = job["params"]
        candles = load_candles(self.backend, p["symbol"], p["provider"], p["tf"], limit=MAX_CANDLES)
        rep = data_quality(candles, p["tf"], self.clock())
        conn.execute("INSERT OR REPLACE INTO lab_quality_reports VALUES (?,?,?,?)",
                     (f"{p['symbol']}:{p['provider']}:{p['tf']}", p["bucket"], json.dumps(rep, sort_keys=True), self.clock()))
        conn.commit()
        return {"verdict": rep["verdict"], "bars": rep["bars"]}

    def h_round(self, job, conn):
        from .research_ledger import ResearchLedger
        from .evolution_store import EvolutionStore
        from .pine_lab import research_round
        p = job["params"]
        row = self.backend.query("SELECT source_text FROM lab_strategies WHERE artifact_id=?", [p["artifact_id"]])
        if not row:
            return {"status": "NO_SUCH_STRATEGY"}
        candles = load_candles(self.backend, p["symbol"], p["provider"], p["tf"])
        if len(candles) < 1000:
            return {"status": "INSUFFICIENT_DATA", "bars": len(candles)}
        ledger = ResearchLedger(conn)
        store = EvolutionStore(conn, baseline_markets=("XAUUSD", "US30", "BTCUSD"))
        rep = research_round(ledger, store, source=row[0]["source_text"], candles=candles, tf=p["tf"], symbol=p["symbol"],
                             provider=p["provider"], now=self.clock(), spread=0.0, source_label="cloud-runner")
        conn.commit()
        return {"status": rep.get("status"), "reason": rep.get("reason")}

    # ---- execution ----------------------------------------------------------------------------------
    def run_one(self):
        """Claim and execute one job. Returns the job status string, or None if nothing was runnable."""
        job = self.queue.claim(self.owner, self.clock())
        if job is None:
            return None
        started = self.clock()
        conn = FencedConnection(self.backend, job, self.clock)
        try:
            fn = self.handlers[job["kind"]]
            result = fn(job, conn)
            if self.clock() - started > JOB_TIME_LIMIT:
                raise TimeoutError("JOB_TIME_LIMIT")
            self.queue.complete(job, result, self.clock())
            return "DONE"
        except StaleFence:
            return "STALE"  # a newer worker owns this job; write nothing
        except D1QuotaError:
            raise
        except Exception as e:  # bounded retry, then dead-letter
            conn.rollback()
            self.queue.fail(job, f"{type(e).__name__}: {e}", self.clock())
            return "FAILED"

    SOURCE = "github-lab-runner"

    def _day(self, now):
        import datetime
        return datetime.datetime.fromtimestamp(now, datetime.timezone.utc).strftime("%Y-%m-%d")

    def load_baseline(self, now):
        """Rows this runner has already used today (other runs). The budget is per UTC day, not per process."""
        try:
            r = self.backend.query("SELECT rows_read+rows_written AS n FROM quorum_read_budget WHERE day=? AND source=?", [self._day(now), self.SOURCE])
        except Exception:
            r = []
        self.queue.baseline = r[0]["n"] if r else 0
        self._flushed = (self.backend.reads, self.backend.writes)
        self._day_loaded = self._day(now)

    def flush_usage(self, now):
        dr, dw = self.backend.reads - self._flushed[0], self.backend.writes - self._flushed[1]
        if not (dr or dw):
            return
        try:
            self.backend.query(
                "INSERT INTO quorum_read_budget(day,source,rows_read,rows_written,updated_at) VALUES (?,?,?,?,?) "
                "ON CONFLICT(day,source) DO UPDATE SET rows_read=rows_read+excluded.rows_read,rows_written=rows_written+excluded.rows_written,updated_at=excluded.updated_at",
                [self._day(now), self.SOURCE, dr, dw, now])
            self.queue.baseline += dr + dw
            self._flushed = (self.backend.reads, self.backend.writes)
        except Exception:
            pass

    def loop(self, max_seconds):
        """Run until max_seconds elapse or the daily D1 budget is reached. Heartbeats go to quorum_workers."""
        end = self.clock() + max_seconds
        last_tick = 0
        stats = {"DONE": 0, "FAILED": 0, "STALE": 0}
        self.load_baseline(self.clock())
        last_flush = self.clock()
        while self.clock() < end:
            now = self.clock()
            if self._day(now) != self._day_loaded:
                self.flush_usage(now)
                self.load_baseline(now)
            try:
                self._beat("RUNNING", now)
                if now - last_tick >= 3600:
                    self.tick()
                    last_tick = now
                out = self.run_one()
            except D1QuotaError as e:
                # Budget reached: stay alive and idle (never exit-and-restart in a tight chain) until the UTC day rolls over.
                stats["paused"] = str(e)
                self._beat("PAUSED_BUDGET", self.clock())
                self.sleep(min(600, max(1, end - self.clock())))
                continue
            if out:
                stats[out] += 1
            else:
                self.sleep(min(IDLE_SLEEP, max(1, end - self.clock())))
            if self.clock() - last_flush >= 900:
                self.flush_usage(self.clock())
                last_flush = self.clock()
        self.flush_usage(self.clock())
        self._beat("STOPPED", self.clock())
        return stats

    def _beat(self, status, now):
        try:
            self.backend.query(
                "INSERT INTO quorum_workers(worker_id,worker_type,status,heartbeat_at) VALUES (?,?,?,?) "
                "ON CONFLICT(worker_id) DO UPDATE SET status=excluded.status,heartbeat_at=excluded.heartbeat_at",
                ["lab-runner", "research", status, now])
        except Exception:
            pass  # a heartbeat failure must never stop research or the collectors


def main(argv=None):
    import os, sys
    from .d1 import RestD1
    need = ("CF_ACCOUNT_ID", "CF_D1_DATABASE_ID", "CF_API_TOKEN")
    if any(not os.environ.get(k) for k in need):
        print("Missing " + ", ".join(k for k in need if not os.environ.get(k)), file=sys.stderr)
        return 2
    minutes = float(os.environ.get("LOOP_MINUTES", "300"))
    owner = "gha-" + os.environ.get("GITHUB_RUN_ID", "local") + "-" + os.environ.get("GITHUB_RUN_ATTEMPT", "1")
    d1 = RestD1(os.environ["CF_ACCOUNT_ID"], os.environ["CF_D1_DATABASE_ID"], os.environ["CF_API_TOKEN"])
    stats = Runner(d1, owner).loop(int(minutes * 60))
    print(json.dumps(stats))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
