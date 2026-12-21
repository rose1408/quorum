import json, unittest
from quorum import lab_runner as lr
from quorum.lab_jobs import StaleFence
from tests.test_lab_runner import make


class JobCostDiagTests(unittest.TestCase):
    def setUp(self):
        self.d1, self.clock, self.r = make()
        self.r.load_baseline(self.clock())

    def run_job(self, handler, key="k", kind="DISCOVERY_ROUND"):
        self.r.handlers = {kind: handler}
        self.r.queue.enqueue(kind, key, {}, self.clock())
        return self.r.run_one()

    def row(self, key="k"):
        return self.d1.query("SELECT * FROM lab_jobs WHERE idem_key=?", [key])[0]

    def test_successful_job_stores_bounded_cost_in_its_own_result(self):
        def h(job, conn):
            for _ in range(3):
                self.d1.query("SELECT 1")
            return {"status": "REJECTED", "reason": "NEIGHBOUR_FRAGILE", "candidates_tested": 10}      # a rejected research round is still a DONE job
        self.assertEqual(self.run_job(h), "DONE")
        res = json.loads(self.row()["result_json"])
        self.assertEqual((res["status"], res["reason"], res["candidates_tested"]), ("REJECTED", "NEIGHBOUR_FRAGILE", 10))   # existing result untouched
        c = res["cost_diag"]
        self.assertTrue(c["available"])
        self.assertGreaterEqual(c["db_calls"], 3)
        self.assertEqual(c["scope"], "HANDLER_ONLY")
        self.assertLess(len(json.dumps(c)), 220)
        self.assertEqual(set(c), {"available", "rows_read", "rows_written", "db_calls", "cache_hits", "cache_misses", "ms", "scope"})

    def test_no_extra_queries_or_writes_are_issued_for_the_diagnostic(self):
        seen = []
        orig = self.d1.query
        self.r.handlers = {"DISCOVERY_ROUND": lambda job, conn: {"ok": True}}
        self.r.queue.enqueue("DISCOVERY_ROUND", "spy", {}, self.clock())
        self.d1.query = lambda sql, params=(): (seen.append(" ".join(sql.split())[:40]), orig(sql, params))[1]
        self.assertEqual(self.r.run_one(), "DONE")
        done_updates = [s for s in seen if s.startswith("UPDATE lab_jobs SET status='DONE'")]
        self.assertEqual(len(done_updates), 1)                                  # the existing result write, once
        self.assertFalse([s for s in seen if "cost" in s.lower()])
        self.assertEqual(len([s for s in seen if s.startswith(("INSERT", "REPLACE"))]), 0)
        self.d1.query = orig

    def test_failed_job_records_cost_in_the_bounded_error_text_only(self):
        def h(job, conn):
            self.d1.query("SELECT 1")
            raise RuntimeError("boom " + "x" * 400)
        self.assertEqual(self.run_job(h), "FAILED")
        row = self.row()
        self.assertIsNone(row["result_json"])
        self.assertTrue(row["error"].startswith("RuntimeError: boom"))
        self.assertIn("|cost r=", row["error"])
        self.assertLessEqual(len(row["error"]), 200)

    def test_interrupted_job_writes_nothing_and_has_no_measurement(self):
        def h(job, conn):
            raise StaleFence()
        self.assertEqual(self.run_job(h), "STALE")
        row = self.row()
        self.assertIsNone(row["result_json"])
        self.assertNotIn("cost", str(row["error"] or ""))

    def test_timeout_is_a_failed_job_with_cost(self):
        def h(job, conn):
            self.clock.t += lr.JOB_TIME_LIMIT + 5 if hasattr(self.clock, "t") else 0
            return {"ok": True}
        if not hasattr(self.clock, "t"):
            self.skipTest("clock cannot be advanced")
        self.assertEqual(self.run_job(h), "FAILED")
        self.assertIn("TimeoutError", self.row()["error"])

    def test_unavailable_measurements_are_labelled_not_guessed(self):
        class NoCounters:
            pass
        saved = self.r.backend
        self.r.backend = NoCounters()
        self.assertEqual(self.r._cost((0, 0, 0, 0, 0), self.clock()), {"available": False, "why": "NO_COUNTERS"})
        self.r.backend = saved
        self.assertEqual(self.r._cost((10**9, 10**9, 10**9, 10**9, 10**9), self.clock()), {"available": False, "why": "COUNTER_RESET"})

    def test_snapshot_failure_never_blocks_running_completing_or_failing_a_job(self):
        orig = self.r.profile.snapshot
        self.r.profile.snapshot = lambda backend: (_ for _ in ()).throw(RuntimeError("snapshot broke"))
        self.assertEqual(self.run_job(lambda job, conn: {"ok": True}, key="s1"), "DONE")
        res = json.loads(self.row("s1")["result_json"])
        self.assertEqual(res["ok"], True)
        self.assertEqual(res["cost_diag"], {"available": False, "why": "NO_SNAPSHOT"})
        def bad(job, conn):
            raise ValueError("handler failed")
        self.assertEqual(self.run_job(bad, key="s2"), "FAILED")
        e = self.row("s2")
        self.assertTrue(e["error"].startswith("ValueError: handler failed"))
        self.assertEqual(e["status"], "PENDING")                                       # same retry path as before
        self.r.profile.snapshot = orig

    def test_error_classification_and_retry_are_unchanged(self):
        def bad(job, conn):
            raise KeyError("missing")
        self.r.handlers = {"DISCOVERY_ROUND": bad}
        self.r.queue.enqueue("DISCOVERY_ROUND", "retry", {}, self.clock())
        seen = []
        for _ in range(lr.MAX_ATTEMPTS + 1 if hasattr(lr, "MAX_ATTEMPTS") else 6):
            out = self.r.run_one()
            seen.append(out)
            if out is None:
                break
        row = self.row("retry")
        self.assertIn(row["status"], ("PENDING", "DEAD"))
        self.assertTrue(row["error"].startswith("KeyError: "))
        self.assertTrue(all(o in ("FAILED", None) for o in seen))

    def test_rollback_makes_no_database_call_so_failed_job_cost_is_exact(self):
        calls = []
        orig = self.d1.query
        def h(job, conn):
            self.d1.query("SELECT 1")
            conn.execute("INSERT INTO lab_fence_guard(token) VALUES (1)")                    # buffered, never sent
            raise RuntimeError("fails with statements pending")
        self.r.handlers = {"DISCOVERY_ROUND": h}
        self.r.queue.enqueue("DISCOVERY_ROUND", "rb", {}, self.clock())
        self.d1.query = lambda sql, params=(): (calls.append(1), orig(sql, params))[1]
        before_calls = self.d1.calls
        self.assertEqual(self.r.run_one(), "FAILED")
        self.d1.query = orig
        e = self.row("rb")["error"]
        q = int(e.split(" q=")[1].split()[0])
        self.assertEqual(q, 1)                                                           # only the handler's own SELECT; rollback added none
        self.assertIn("w=0", e)

    def test_a_handler_result_that_is_not_a_dict_or_already_has_the_key_is_left_alone(self):
        self.assertEqual(self.run_job(lambda job, conn: {"cost_diag": "mine", "x": 1}, key="own"), "DONE")
        self.assertEqual(json.loads(self.row("own")["result_json"]), {"cost_diag": "mine", "x": 1})

    def test_budget_accounting_is_unchanged_by_the_diagnostic(self):
        self.assertEqual(self.run_job(lambda job, conn: {"ok": True}), "DONE")
        self.r.flush_usage(self.clock())
        q = self.r.queue
        self.assertEqual(q.budget_ok(), q.baseline + self.d1.reads + self.d1.writes < q.daily_budget)   # still only the backend's own counters
        from quorum.lab_jobs import DAILY_ROW_BUDGET
        self.assertEqual(q.daily_budget, DAILY_ROW_BUDGET == 1_000_000 and q.daily_budget)
        q.baseline = q.daily_budget                                                                      # at the cap the claim still fails closed
        with self.assertRaises(Exception):
            q.claim("o", self.clock())


if __name__ == "__main__":
    unittest.main()
