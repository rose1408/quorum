import json, unittest
from quorum.d1 import SqliteD1
from quorum import lab_outbox
from quorum.lab_runner import shared_schema
from quorum.notify_email import config, compose, deliver

ENV = {"QUORUM_SMTP_HOST": "smtp.example.test", "QUORUM_SMTP_USER": "u@example.test", "QUORUM_SMTP_PASS": "SECRET-PASS", "QUORUM_MAIL_TO": "me@example.test"}
T = 1_800_000_000


def db():
    d = SqliteD1()
    for s in shared_schema():
        d.query(s)
    return d


class EmailTests(unittest.TestCase):
    def test_disabled_without_complete_config_and_rows_stay_pending(self):
        d = db()
        lab_outbox.enqueue(d, "TEST_NOTIFICATION", artifact_id="t", key="1", message="hi", evidence_ref="", now=T)
        for env in ({}, {k: v for k, v in ENV.items() if k != "QUORUM_SMTP_PASS"}, {**ENV, "QUORUM_MAIL_TO": "no-at-sign"}):
            self.assertFalse(deliver(d, T, env, send=lambda *a: 1 / 0)["enabled"])
        self.assertEqual(d.query("SELECT status,attempts FROM lab_outbox")[0]["status"], "PENDING")

    def test_delivers_once_and_labels_test_and_disables_orders(self):
        d = db()
        lab_outbox.enqueue(d, "TEST_NOTIFICATION", artifact_id="t", key="1", message="check", evidence_ref="", now=T)
        seen = []
        out = deliver(d, T, ENV, send=lambda cfg, msg: seen.append(msg))
        self.assertEqual(out, {"enabled": True, "sent": 1, "failed": 0})
        self.assertIn("TEST", seen[0]["Subject"])
        self.assertIn("Orders: DISABLED", seen[0].get_content())
        self.assertEqual(deliver(d, T + 1, ENV, send=lambda *a: seen.append(1))["sent"], 0)   # idempotent: delivered rows are not due
        self.assertEqual(len(seen), 1)

    def test_status_is_published_without_secrets_and_test_body_is_labelled(self):
        d = db()
        lab_outbox.enqueue(d, "TEST_NOTIFICATION", artifact_id="t", key="1", message="check", evidence_ref="", now=T)
        seen = []
        deliver(d, T, ENV, send=lambda cfg, msg: seen.append(msg))
        v = d.query("SELECT v FROM lab_control WHERE k='email_status'")[0]["v"]
        self.assertEqual(json.loads(v), {"enabled": True, "checked_at": T})
        for secret in ("SECRET-PASS", "example.test"):
            self.assertNotIn(secret, v)
        self.assertTrue(seen[0].get_content().startswith("*** TEST NOTIFICATION - NOT A STRATEGY DISCOVERY ***"))
        deliver(d, T + 5, {}, send=lambda *a: 1 / 0)
        self.assertFalse(json.loads(d.query("SELECT v FROM lab_control WHERE k='email_status'")[0]["v"])["enabled"])

    def test_failures_back_off_then_dead_letter_without_leaking_secrets(self):
        d = db()
        lab_outbox.enqueue(d, "TEST_NOTIFICATION", artifact_id="t", key="1", message="x", evidence_ref="", now=T)
        def boom(cfg, msg):
            raise RuntimeError("login failed for SECRET-PASS")
        t = T
        for _ in range(lab_outbox.MAX_ATTEMPTS):
            deliver(d, t, ENV, send=boom)
            t += 50_000
        row = d.query("SELECT status,attempts,last_error FROM lab_outbox")[0]
        self.assertEqual((row["status"], row["attempts"]), ("DEAD", lab_outbox.MAX_ATTEMPTS))
        dump = repr(d.query("SELECT * FROM lab_outbox")) + repr(d.query("SELECT * FROM lab_outbox_attempts"))
        self.assertNotIn("SECRET-PASS", dump)
        self.assertEqual(deliver(d, t, ENV, send=boom)["failed"], 0)    # dead rows are never retried

    def test_failed_attempt_waits_for_backoff(self):
        d = db()
        lab_outbox.enqueue(d, "TEST_NOTIFICATION", artifact_id="t", key="1", message="x", evidence_ref="", now=T)
        deliver(d, T, ENV, send=lambda *a: 1 / 0)
        self.assertEqual(deliver(d, T + 60, ENV, send=lambda *a: 1 / 0), {"enabled": True, "sent": 0, "failed": 0})

    def test_header_injection_in_config_is_refused(self):
        self.assertIsNone(config({**ENV, "QUORUM_MAIL_TO": "a@b.test\r\nBcc: x@y.test"}))


if __name__ == "__main__":
    unittest.main()
