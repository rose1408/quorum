import unittest
from quorum.d1 import SqliteD1, D1QuotaError, RestD1, D1Error
from quorum.lab_jobs import JobQueue, MAX_ATTEMPTS, LEASE_SECONDS


class JobQueueTests(unittest.TestCase):
    def setUp(self):
        self.d1 = SqliteD1()
        self.q = JobQueue(self.d1)

    def tearDown(self):
        self.d1.close()

    def test_enqueue_is_idempotent(self):
        a = self.q.enqueue("RESEARCH_ROUND", "root1:round1", {"x": 1}, 100)
        b = self.q.enqueue("RESEARCH_ROUND", "root1:round1", {"x": 1}, 200)
        self.assertEqual(a, b)
        self.assertEqual(self.q.summary(), {"PENDING": 1})

    def test_unknown_kind_rejected(self):
        with self.assertRaises(ValueError):
            self.q.enqueue("RUN_ARBITRARY_CODE", "k", {}, 1)

    def test_claim_complete(self):
        self.q.enqueue("PAPER_STEP", "w1:t1", {"w": 1}, 100)
        j = self.q.claim("A", 101)
        self.assertEqual(j["params"], {"w": 1})
        self.assertIsNone(self.q.claim("B", 102))  # leased
        self.q.complete(j["job_id"], "A", {"ok": True}, 103)
        self.assertEqual(self.q.summary(), {"DONE": 1})

    def test_restart_recovery_after_lease_expiry(self):
        self.q.enqueue("PAPER_STEP", "w1:t1", {}, 100)
        self.q.claim("A", 101)  # worker A dies
        j = self.q.claim("B", 101 + LEASE_SECONDS + 1)
        self.assertEqual(j["lease_owner"], "B")
        self.assertEqual(j["attempts"], 2)

    def test_stale_owner_cannot_complete(self):
        self.q.enqueue("PAPER_STEP", "k", {}, 100)
        self.q.claim("A", 101)
        j = self.q.claim("B", 101 + LEASE_SECONDS + 1)
        self.q.complete(j["job_id"], "A", {"late": 1}, 2000)
        self.assertEqual(self.q.summary(), {"RUNNING": 1})

    def test_attempts_capped_then_failed_on_record(self):
        self.q.enqueue("DATA_QUALITY", "k", {}, 100)
        t = 101
        for _ in range(MAX_ATTEMPTS):
            j = self.q.claim("A", t)
            self.q.fail(j["job_id"], "A", "boom", t + 1)
            t += 2
        self.assertIsNone(self.q.claim("A", t))
        self.assertEqual(self.q.summary(), {"FAILED": 1})

    def test_crash_loop_ends_failed(self):
        self.q.enqueue("DATA_QUALITY", "k", {}, 100)
        t = 101
        for _ in range(MAX_ATTEMPTS):
            self.assertIsNotNone(self.q.claim("A", t))
            t += LEASE_SECONDS + 1
        self.assertIsNone(self.q.claim("A", t))
        self.assertEqual(self.q.summary(), {"FAILED": 1})

    def test_daily_budget_stops_runner(self):
        q = JobQueue(self.d1, daily_budget=1)
        q.enqueue("ALERT_CHECK", "k", {}, 1)
        self.d1.reads = 10
        with self.assertRaises(D1QuotaError):
            q.claim("A", 2)


class RestTests(unittest.TestCase):
    def test_token_never_in_error_and_quota_detected(self):
        import io, urllib.error

        def opener(req, timeout=0):
            raise urllib.error.HTTPError(req.full_url, 429, "x", {}, io.BytesIO(b"exceeded free tier row read limit SECRET"))
        d = RestD1("a", "d", "SECRET", opener)
        with self.assertRaises(D1QuotaError) as c:
            d.query("select 1")
        self.assertNotIn("SECRET", str(c.exception))

        def opener2(req, timeout=0):
            raise urllib.error.HTTPError(req.full_url, 500, "x", {}, io.BytesIO(b"oops"))
        with self.assertRaises(D1Error):
            RestD1("a", "d", "SECRET", opener2).query("select 1")


if __name__ == "__main__":
    unittest.main()
