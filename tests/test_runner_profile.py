import json, unittest
from quorum import lab_runner as lr
from quorum.d1 import SqliteD1
from quorum.runner_profile import CATEGORIES, FIELDS, OVERHEAD, category_for
from tests.test_lab_runner import make, Clock


def rows(d1):
    return {r["category"]: r for r in d1.query("SELECT * FROM quorum_runner_profile ORDER BY category")}


def noop(reads=0, backend_ref=None):
    def h(job, conn):
        for _ in range(reads):
            backend_ref[0].query("SELECT 1")
        return {"ok": True}
    return h


class RunnerProfileTests(unittest.TestCase):
    def setUp(self):
        self.d1, self.clock, self.r = make()
        ref = [self.d1]
        self.r.handlers = {"DATA_QUALITY": noop(3, ref), "ALERT_CHECK": noop(1, ref), "DISCOVERY_ROUND": noop(0, ref), "SOMETHING_NEW": noop(0, ref)}
        self.r.load_baseline(self.clock())
        self.now = self.clock()

    def run_kind(self, kind, key):
        self.r.queue.enqueue(kind, key, {"secret_param": "TOPSECRET"}, self.clock())
        return self.r.run_one()

    def test_counts_are_attributed_per_category_and_accurate(self):
        for i in range(3):
            self.assertEqual(self.run_kind("DATA_QUALITY", "dq%d" % i), "DONE")
        self.assertEqual(self.run_kind("ALERT_CHECK", "a1"), "DONE")
        self.r.flush_usage(self.clock())
        got = rows(self.d1)
        self.assertEqual(got["data_quality"]["jobs"], 3)
        self.assertEqual(got["alerts"]["jobs"], 1)
        self.assertGreaterEqual(got["data_quality"]["db_calls"], 9)       # three handler queries per job, three jobs
        self.assertGreater(got[OVERHEAD]["db_calls"], 0)                  # claims and completions happen outside the job window
        for r in got.values():
            self.assertIn(r["category"], CATEGORIES)
            self.assertLessEqual(len(r), 12)

    def test_unknown_kind_is_other_and_failed_jobs_are_counted_not_done(self):
        self.r.handlers["DISCOVERY_ROUND"] = lambda job, conn: (_ for _ in ()).throw(RuntimeError("boom with details"))
        self.assertEqual(self.run_kind("DISCOVERY_ROUND", "d1"), "FAILED")
        self.assertEqual(category_for("NEVER_SEEN"), "other")
        self.r.flush_usage(self.clock())
        got = rows(self.d1)
        self.assertEqual(got["discovery"]["jobs"], 1)
        self.assertEqual(got["discovery"]["jobs_not_done"], 1)

    def test_second_flush_does_not_count_again(self):
        self.run_kind("DATA_QUALITY", "x")
        self.r.flush_usage(self.clock())
        first = rows(self.d1)["data_quality"]["jobs"]
        for _ in range(3):
            self.r.flush_usage(self.clock())
        self.assertEqual(rows(self.d1)["data_quality"]["jobs"], first)
        self.run_kind("DATA_QUALITY", "y")
        self.r.flush_usage(self.clock())
        self.assertEqual(rows(self.d1)["data_quality"]["jobs"], first + 1)

    def test_restart_starts_from_zero_and_adds_to_the_stored_row(self):
        self.run_kind("DATA_QUALITY", "x")
        self.r.flush_usage(self.clock())
        b = lr.Runner(self.d1, "runner-B", clock=self.clock, sleep=lambda s: None)
        b.handlers = dict(self.r.handlers)
        b.load_baseline(self.clock())
        b.queue.enqueue("DATA_QUALITY", "z", {}, self.clock())
        b.run_one()
        b.flush_usage(self.clock())
        self.assertEqual(rows(self.d1)["data_quality"]["jobs"], 2)         # one from each process, none repeated

    def test_write_applied_but_answer_lost_is_not_counted_twice(self):
        self.run_kind("DATA_QUALITY", "x")
        real = self.d1.query
        state = {"lose_answer": True}
        def lossy(sql, params=()):
            out = real(sql, params)                                          # the write is applied in D1 ...
            if state["lose_answer"] and "quorum_runner_profile" in sql and sql.startswith("INSERT"):
                raise RuntimeError("response lost")                          # ... but the runner never hears back
            return out
        self.d1.query = lossy
        self.r.flush_usage(self.clock())
        state["lose_answer"] = False
        for _ in range(3):
            self.r.flush_usage(self.clock())
        self.assertEqual(rows(self.d1)["data_quality"]["jobs"], 1)          # exactly once, not twice
        self.assertGreaterEqual(self.r.profile.dropped, 1)

    def test_write_not_applied_is_dropped_and_never_overcounts(self):
        self.run_kind("DATA_QUALITY", "x")
        real = self.d1.query
        def down(sql, params=()):
            if "quorum_runner_profile" in sql and sql.startswith("INSERT"):
                raise RuntimeError("down")
            return real(sql, params)
        self.d1.query = down
        self.r.flush_usage(self.clock())
        self.d1.query = real
        self.r.flush_usage(self.clock())
        self.assertNotIn("data_quality", rows(self.d1))                      # an undercount, documented; never an overcount

    def test_prolonged_unavailability_keeps_memory_and_attempts_bounded(self):
        from quorum.runner_profile import MAX_PENDING, MAX_FAILED_FLUSHES
        real = self.d1.query
        attempts = {"n": 0}
        def down(sql, params=()):
            if "quorum_runner_profile" in sql and sql.startswith("INSERT"):
                attempts["n"] += 1
                raise RuntimeError("table missing")
            return real(sql, params)
        self.d1.query = down
        p = self.r.profile
        for day in range(400):                                               # 400 different days, each with every category, no flush succeeding
            for kind in ("DATA_QUALITY", "ALERT_CHECK", "DISCOVERY_ROUND", "RESEARCH_ROUND"):
                p.record_job("2027-%03d" % day, kind, (0, 0, 0, 0, 0), (5, 1, 2, 0, 0), 0, 1, True, day)
            self.assertLessEqual(len(p.pending), MAX_PENDING)
            if day % 20 == 19:
                p.flush(self.d1, "2027-%03d" % day, day)
        for _ in range(50):
            p.flush(self.d1, "2027-399", 400)
        self.assertLessEqual(attempts["n"], MAX_FAILED_FLUSHES * 2)          # stops trying after repeated failures (each failed flush stops at its first error)
        self.assertGreater(p.dropped, 0)

    def test_stored_data_contains_only_counts_and_category_names(self):
        self.run_kind("DATA_QUALITY", "x")
        self.r.flush_usage(self.clock())
        dump = json.dumps([dict(r) for r in self.d1.query("SELECT * FROM quorum_runner_profile")])
        self.assertNotIn("TOPSECRET", dump)
        cols = [c["name"] for c in self.d1.query("PRAGMA table_info(quorum_runner_profile)")]
        self.assertEqual(set(cols), {"day", "category", "first_at", "updated_at", "jobs_not_done"} | set(FIELDS) - {"jobs_not_done"} | {"jobs_not_done"})

    def test_missing_table_never_stops_the_runner_and_cap_logic_is_unchanged(self):
        self.run_kind("DATA_QUALITY", "x")
        self.d1.query("DROP TABLE quorum_runner_profile")
        self.run_kind("DATA_QUALITY", "z")
        self.r.flush_usage(self.clock())                                    # must not raise
        self.assertEqual(self.run_kind("DATA_QUALITY", "y"), "DONE")
        self.assertEqual(self.r.queue.daily_budget, 1_000_000)

    def test_cache_hits_and_misses_are_counted(self):
        from quorum.runner_profile import CACHE_STATS
        h0, m0 = CACHE_STATS["hits"], CACHE_STATS["misses"]
        d = SqliteD1()
        d.query("CREATE TABLE quorum_candles(symbol TEXT,provider TEXT,timeframe_seconds INTEGER,epoch INTEGER,open REAL,high REAL,low REAL,close REAL,volume REAL,collected_at INTEGER,PRIMARY KEY(symbol,provider,timeframe_seconds,epoch))")
        for i in range(30):
            d.query("INSERT INTO quorum_candles(symbol,provider,timeframe_seconds,epoch,open,high,low,close) VALUES ('S','P',300,?,1,2,0.5,1.5)", [i * 300])
        lr.load_candles(d, "S", "P", 300, 100, clock=lambda: 10.0)
        lr.load_candles(d, "S", "P", 300, 100, clock=lambda: 20.0)
        self.assertEqual((CACHE_STATS["misses"] - m0, CACHE_STATS["hits"] - h0), (1, 1))


if __name__ == "__main__":
    unittest.main()
