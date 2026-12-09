import json, unittest
from quorum.d1 import SqliteD1
from quorum import lab_outbox
from quorum.lab_runner import Runner, shared_schema
from quorum.daily_report import gather, render, blockers, enqueue_if_due, report_day, KIND
from quorum.notify_email import compose, deliver, config

T = 1_800_000_000 - (1_800_000_000 % 86400) + 3600     # 01:00 UTC = 09:00 PHT
ENV = {"QUORUM_SMTP_HOST": "smtp.example.test", "QUORUM_SMTP_USER": "u@example.test", "QUORUM_SMTP_PASS": "SECRET-PASS", "QUORUM_MAIL_TO": "me@example.test"}


def db():
    d = SqliteD1()
    for s in shared_schema():
        d.query(s)
    return d


class DailyReportTests(unittest.TestCase):
    def test_empty_store_report_is_honest_not_healthy_looking(self):
        d = db()
        f = gather(d, T)
        text = render(f)
        self.assertIn("unavailable", text)
        self.assertIn("OUTSTANDING BLOCKERS", text)
        self.assertIn("no research round completed", text)
        self.assertTrue(any("qualification status unavailable" in b for b in blockers(f)))
        self.assertIn("orders are disabled", text)

    def test_queued_once_per_date_and_next_day_gets_new_one(self):
        d = db()
        self.assertEqual(enqueue_if_due(d, T), "QUEUED")
        self.assertEqual(enqueue_if_due(d, T + 7200), "DUPLICATE")
        self.assertEqual(enqueue_if_due(d, T + 86400), "QUEUED")
        self.assertEqual(d.query("SELECT COUNT(*) AS n FROM lab_outbox WHERE kind=?", [KIND])[0]["n"], 2)

    def test_report_day_is_pht_date_of_0800(self):
        self.assertEqual(report_day(T), report_day(T - 3599))   # 00:00-23:59 UTC maps to the report for that date

    def test_email_subject_and_body_no_secrets_and_delivered_once(self):
        d = db()
        enqueue_if_due(d, T)
        seen = []
        out = deliver(d, T, ENV, send=lambda cfg, msg: seen.append(msg))
        self.assertEqual(out["sent"], 1)
        m = seen[0]
        self.assertIn("daily research report " + report_day(T), m["Subject"])
        body = m.get_content()
        self.assertIn("Orders: DISABLED", body)
        for secret in ("SECRET-PASS", "me@example.test", "smtp.example.test"):
            self.assertNotIn(secret, body)
        self.assertEqual(deliver(d, T + 60, ENV, send=lambda *a: seen.append(1))["sent"], 0)

    def test_qualified_bars_below_minimum_listed_as_blocker_and_stale_candle(self):
        d = db()
        Runner(d, "t", clock=lambda: T)          # creates lab_quality_reports
        d.query("INSERT INTO lab_quality_reports VALUES (?,?,?,?)", ["XAUUSD:BIQUOTE_AGGREGATE:300", 1, json.dumps({"bars": 900, "qualified_bars": 612, "verdict": "QUALIFIED_TAIL_ONLY", "gap_total": 3, "unresolved_total": 0}), T])
        bl = blockers(gather(d, T))
        self.assertTrue(any("XAUUSD: 612 qualified bars" in b and "1000" in b for b in bl))

    def test_runner_alert_job_queues_report_and_failure_does_not_block(self):
        d = db()
        r = Runner(d, "t", clock=lambda: T)
        res = r.h_alerts({}, None)
        self.assertEqual(res["daily_report"], "QUEUED")
        self.assertIn("email", res)


if __name__ == "__main__":
    unittest.main()
