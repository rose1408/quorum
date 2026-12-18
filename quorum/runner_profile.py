"""Bounded runner-side read counters by job category (diagnostics only).

Records, per UTC day and category: jobs processed, jobs that did not finish DONE, database calls, rows read and written, candle cache
hits and misses, and aggregate processing time. Nothing else: no SQL text, no parameters, no candle data, no credentials, no names.
The category set is fixed (CATEGORIES), so the table has at most about ten rows a day. Counts are held in memory and added to the table
at the runner's existing 15-minute usage flush and at exit; a tally is removed when its write is attempted (a failed or unanswered write is
never retried: a write whose answer is lost may already have been applied, so a retry could count it twice; diagnostics are at-most-once and may undercount, never overcount; a restart starts from zero). The table is optional: if it cannot be written
the runner carries on, and the counters never change job order, the daily cap or any gate."""
KIND_CATEGORY = {
    "DATA_QUALITY": "data_quality",
    "ALERT_CHECK": "alerts",
    "DISCOVERY_ROUND": "discovery",
    "RESEARCH_ROUND": "strategy_research",
    "IMPORT_FILE": "historical_import",
    "VALIDATE_UPLOAD": "historical_import",
    "AGGREGATION_CHECK": "maintenance",
    "PAPER_STEP": "paper_testing",
}
OVERHEAD = "scheduling_and_diagnostics"   # claims, completions, ticks, budget reads and these counters' own writes (everything not inside a job)
CATEGORIES = tuple(sorted(set(KIND_CATEGORY.values()) | {"other", OVERHEAD}))
FIELDS = ("jobs", "jobs_not_done", "db_calls", "rows_read", "rows_written", "cache_hits", "cache_misses", "duration_ms")

SCHEMA = """CREATE TABLE IF NOT EXISTS quorum_runner_profile(
  day TEXT NOT NULL, category TEXT NOT NULL,
  jobs INTEGER NOT NULL DEFAULT 0, jobs_not_done INTEGER NOT NULL DEFAULT 0, db_calls INTEGER NOT NULL DEFAULT 0,
  rows_read INTEGER NOT NULL DEFAULT 0, rows_written INTEGER NOT NULL DEFAULT 0,
  cache_hits INTEGER NOT NULL DEFAULT 0, cache_misses INTEGER NOT NULL DEFAULT 0, duration_ms INTEGER NOT NULL DEFAULT 0,
  first_at INTEGER NOT NULL, updated_at INTEGER NOT NULL, PRIMARY KEY(day, category))"""

MAX_PENDING = 40            # pending (day, category) tallies; the oldest are dropped beyond this, so memory stays bounded when D1 is down for long
MAX_FAILED_FLUSHES = 3      # after this many consecutive failed flushes the runner stops attempting diagnostic writes until it restarts
CACHE_STATS = {"hits": 0, "misses": 0}   # incremented by lab_runner.load_candles (single runner process)


def category_for(kind):
    return KIND_CATEGORY.get(str(kind), "other")


class RunnerProfile:
    def __init__(self):
        self.pending = {}                       # (day, category) -> {field: n, "first_at": t}
        self.attributed = {"rows_read": 0, "rows_written": 0, "db_calls": 0, "cache_hits": 0, "cache_misses": 0}
        self._flushed_totals = None             # backend totals at the last flush
        self.failed_flushes = 0
        self.dropped = 0                        # tallies discarded (failed write, unanswered write, or bound); the sum of undercounts, in tallies

    def snapshot(self, backend):
        return (getattr(backend, "reads", 0), getattr(backend, "writes", 0), getattr(backend, "calls", 0),
                CACHE_STATS["hits"], CACHE_STATS["misses"])

    def record_job(self, day, kind, before, after, started, finished, done, now):
        cat = category_for(kind)
        d = {"jobs": 1, "jobs_not_done": 0 if done else 1, "rows_read": after[0] - before[0], "rows_written": after[1] - before[1],
             "db_calls": after[2] - before[2], "cache_hits": after[3] - before[3], "cache_misses": after[4] - before[4],
             "duration_ms": max(0, int(round((finished - started) * 1000)))}
        self._add(day, cat, d, now)
        for k in ("rows_read", "rows_written", "db_calls", "cache_hits", "cache_misses"):
            self.attributed[k] += d[k]

    def _add(self, day, cat, d, now):
        e = self.pending.setdefault((day, cat), {f: 0 for f in FIELDS} | {"first_at": now})
        for k, v in d.items():
            e[k] += v
        while len(self.pending) > MAX_PENDING:
            oldest = min(self.pending, key=lambda k: (k[0], self.pending[k]["first_at"]))
            del self.pending[oldest]
            self.dropped += 1

    def flush(self, backend, day, now):
        """Add the pending tallies (and the not-in-a-job remainder) to the table. Returns the number of rows written."""
        cur = self.snapshot(backend)
        if self._flushed_totals is None:
            self._flushed_totals = (0, 0, 0, 0, 0)
        # Everything the backend did since the last flush that no job claimed is overhead (claims, ticks, budget reads, this flush's own earlier writes).
        rest = {"rows_read": cur[0] - self._flushed_totals[0] - self.attributed["rows_read"],
                "rows_written": cur[1] - self._flushed_totals[1] - self.attributed["rows_written"],
                "db_calls": cur[2] - self._flushed_totals[2] - self.attributed["db_calls"]}
        if any(v > 0 for v in rest.values()):
            self._add(day, OVERHEAD, {k: max(0, v) for k, v in rest.items()}, now)
        n = 0
        batch, self.pending = list(self.pending.items()), {}      # removed before any write: at-most-once, never counted twice
        ok, attempted = True, False
        for (d, cat), e in batch:
            if self.failed_flushes >= MAX_FAILED_FLUSHES or not ok:
                self.dropped += 1
                continue
            attempted = True
            try:
                backend.query(
                    "INSERT INTO quorum_runner_profile(day,category,jobs,jobs_not_done,db_calls,rows_read,rows_written,cache_hits,cache_misses,duration_ms,first_at,updated_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(day,category) DO UPDATE SET jobs=jobs+excluded.jobs,jobs_not_done=jobs_not_done+excluded.jobs_not_done,"
                    "db_calls=db_calls+excluded.db_calls,rows_read=rows_read+excluded.rows_read,rows_written=rows_written+excluded.rows_written,"
                    "cache_hits=cache_hits+excluded.cache_hits,cache_misses=cache_misses+excluded.cache_misses,duration_ms=duration_ms+excluded.duration_ms,updated_at=excluded.updated_at",
                    [d, cat] + [e[f] for f in FIELDS] + [e["first_at"], now])
                n += 1
            except Exception:
                ok = False                      # the answer may have been lost after the write was applied: do not retry this tally
                self.dropped += 1
        if attempted:
            self.failed_flushes = 0 if ok else self.failed_flushes + 1
        # Totals are re-read after the writes so this flush's own writes count as overhead of the next period, never as a gap.
        self._flushed_totals = (cur[0], cur[1], cur[2], 0, 0)
        for k in self.attributed:
            self.attributed[k] = 0
        return n
