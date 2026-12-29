"""Independent-review corrections (2026-12-29): delivery-time eligibility, withdrawal-notice accuracy, atomic alert insertion."""
import json
import unittest

from quorum import lab_outbox, research_alerts as ra
from quorum.d1 import D1Connection, SqliteD1


def db():
    d = SqliteD1()
    ddl = open("cloud/lab-schema.sql", encoding="utf-8").read()
    for stmt in __import__("quorum.d1", fromlist=["split_script"]).split_script(ddl):
        if "lab_outbox" in stmt:
            d.query(stmt)
    d.query("CREATE TABLE pp_watch(artifact_id TEXT PRIMARY KEY, state TEXT NOT NULL)")
    d.query("CREATE TABLE rl_states(seq INTEGER PRIMARY KEY AUTOINCREMENT, artifact_id TEXT NOT NULL, state TEXT NOT NULL)")
    ra.ensure_schema(d)
    return d


def eligible(d, aid="a1"):
    d.query("INSERT OR REPLACE INTO pp_watch VALUES (?,?)", [aid, "REVIEW_ELIGIBLE"])
    d.query("INSERT INTO rl_states(artifact_id,state) VALUES (?,?)", [aid, "REVIEW_ELIGIBLE"])


def queue(d, aid="a1", kind="DEMO_REVIEW_ELIGIBLE", status="PENDING", oid=None):
    oid = oid or f"o-{aid}-{kind}"
    d.query("INSERT INTO lab_outbox(outbox_id,kind,dedupe_key,cooldown_key,evidence_ref,payload_json,status,next_attempt_at,created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            [oid, kind, oid, f"{kind}|{aid}", "e", json.dumps({"artifact_id": aid, "kind": kind}), status, 0, 1])
    return oid


class DeliveryTimeEligibility(unittest.TestCase):
    def test_an_eligible_notice_is_delivered(self):
        d = db(); eligible(d); queue(d)
        self.assertEqual([r["outbox_id"] for r in lab_outbox.due(d, 10)], ["o-a1-DEMO_REVIEW_ELIGIBLE"])

    def test_withdrawal_between_enqueue_and_delivery_is_never_delivered_and_history_is_kept(self):
        for state in ("SUSPENDED", "HALTED", "RETIRED"):
            with self.subTest(state=state):
                d = db(); eligible(d); oid = queue(d)                               # enqueued while eligible
                d.query("UPDATE pp_watch SET state=? WHERE artifact_id='a1'", [state])      # withdrawn before the consumer fetches it
                self.assertEqual(lab_outbox.due(d, 10), [])
                row = d.query("SELECT status,last_error,attempts FROM lab_outbox WHERE outbox_id=?", [oid])[0]
                self.assertEqual(row["status"], "WITHDRAWN")
                self.assertIn("ELIGIBILITY_WATCH_" + state, row["last_error"])
                att = d.query("SELECT outcome FROM lab_outbox_attempts WHERE outbox_id=?", [oid])
                self.assertEqual([a["outcome"] for a in att], ["WITHDRAWN_BEFORE_DELIVERY"])
                self.assertEqual(lab_outbox.due(d, 10), [], "and it stays withdrawn on later fetches")
                self.assertEqual(lab_outbox.acknowledge(d, oid, "DELIVERED", 20), "WITHDRAWN", "a late acknowledgement cannot turn it into a delivered eligibility notice")

    def test_a_ledger_rejection_or_missing_state_also_withdraws(self):
        d = db(); eligible(d); queue(d)
        d.query("INSERT INTO rl_states(artifact_id,state) VALUES ('a1','REJECTED')")
        self.assertEqual(lab_outbox.due(d, 10), [])
        d2 = db(); queue(d2)                                                                    # no watch at all: eligibility cannot be established
        self.assertEqual(lab_outbox.due(d2, 10), [])

    def test_unreadable_eligibility_delivers_nothing_and_keeps_the_notice_pending(self):
        d = db(); eligible(d); oid = queue(d); queue(d, kind="DAILY_RESEARCH_REPORT", oid="rep")
        d.query("DROP TABLE pp_watch")
        with self.assertRaises(lab_outbox.EligibilityUnavailable):
            lab_outbox.due(d, 10)
        self.assertEqual(d.query("SELECT status FROM lab_outbox WHERE outbox_id=?", [oid])[0]["status"], "PENDING")

    def test_other_notice_kinds_are_not_blocked_by_eligibility(self):
        d = db(); queue(d, aid="x", kind="CRITICAL_RESEARCH_BLOCKER")
        self.assertEqual(len(lab_outbox.due(d, 10)), 1)


class WithdrawalAccuracy(unittest.TestCase):
    def _withdraw(self, d, now=100):
        conn = D1Connection(d)
        return ra.from_watch(conn, "a1", "SUSPENDED", {}, now=now), conn

    def kinds(self, d):
        return sorted(r["kind"] for r in d.query("SELECT kind FROM rl_alerts"))

    def test_a_recorded_alert_alone_is_not_proof_the_owner_was_told(self):
        d = db(); ra.emit(D1Connection(d), "DEMO_REVIEW_ELIGIBLE", "a1", "m", now=1, key="eligible")
        self.assertEqual(ra.eligibility_notice_history(D1Connection(d), "a1"), "RECORDED")
        self._withdraw(d)
        self.assertEqual(self.kinds(d), ["DEMO_REVIEW_ELIGIBLE", "ELIGIBILITY_WITHDRAWN_RECORDED"])      # no owner-facing blocker

    def test_queued_but_undelivered_gives_recorded_withdrawal_only(self):
        d = db(); ra.emit(D1Connection(d), "DEMO_REVIEW_ELIGIBLE", "a1", "m", now=1, key="eligible"); queue(d)
        self.assertEqual(ra.eligibility_notice_history(D1Connection(d), "a1"), "QUEUED")
        self._withdraw(d)
        self.assertNotIn("CRITICAL_RESEARCH_BLOCKER", self.kinds(d))

    def test_delivered_eligibility_gets_an_owner_facing_withdrawal(self):
        d = db(); ra.emit(D1Connection(d), "DEMO_REVIEW_ELIGIBLE", "a1", "m", now=1, key="eligible"); queue(d, status="DELIVERED")
        self.assertEqual(ra.eligibility_notice_history(D1Connection(d), "a1"), "DELIVERED")
        self._withdraw(d)
        self.assertIn("CRITICAL_RESEARCH_BLOCKER", self.kinds(d))

    def test_dead_and_withdrawn_before_delivery_are_not_delivered(self):
        for status, want in (("DEAD", "DEAD"), ("WITHDRAWN", "WITHDRAWN_BEFORE_DELIVERY")):
            d = db(); queue(d, status=status)
            self.assertEqual(ra.eligibility_notice_history(D1Connection(d), "a1"), want)

    def test_delivery_that_lands_after_the_withdrawal_is_reconciled_once(self):
        d = db(); eligible(d); queue(d, status="DELIVERED")                         # acknowledged only after the watch was suspended
        d.query("UPDATE pp_watch SET state='SUSPENDED'")
        self.assertEqual(lab_outbox.reconcile_withdrawals(d, 50), 1)
        self.assertEqual(lab_outbox.reconcile_withdrawals(d, 60), 0, "idempotent")
        self.assertEqual(self.kinds(d), ["CRITICAL_RESEARCH_BLOCKER"])

    def test_nothing_is_reconciled_for_an_undelivered_or_still_eligible_notice(self):
        d = db(); eligible(d); queue(d, status="DELIVERED")
        self.assertEqual(lab_outbox.reconcile_withdrawals(d, 50), 0)
        d2 = db(); queue(d2, status="PENDING"); d2.query("INSERT INTO pp_watch VALUES ('a1','SUSPENDED')")
        self.assertEqual(lab_outbox.reconcile_withdrawals(d2, 50), 0)

    def test_all_withdrawal_evidence_is_preserved(self):
        d = db(); ra.emit(D1Connection(d), "DEMO_REVIEW_ELIGIBLE", "a1", "m", now=1, key="eligible")
        self._withdraw(d)
        with self.assertRaises(Exception):
            d.query("DELETE FROM rl_alerts")


class AtomicAlertInsertion(unittest.TestCase):
    def test_two_callers_exactly_one_reports_insertion(self):
        d = db()
        a = ra.emit(D1Connection(d), "DEMO_REVIEW_ELIGIBLE", "a1", "m", now=1, key="k")
        b = ra.emit(D1Connection(d), "DEMO_REVIEW_ELIGIBLE", "a1", "m", now=1, key="k")
        self.assertEqual((a, b), (True, False))
        self.assertEqual(d.query("SELECT COUNT(*) n FROM rl_alerts")[0]["n"], 1)

    def test_interleaved_competitor_between_check_and_insert_cannot_cause_a_false_success(self):
        """The competitor's insert lands after caller A would have looked and before A's insert executes: A must report False."""
        d = db()
        real = d.query
        fired = []

        def interleave(sql, params=()):
            if sql.lstrip().startswith("INSERT INTO rl_alerts") and not fired:
                fired.append(1)
                real(sql, params)                                   # caller B's insert wins the race
            return real(sql, params)

        d.query = interleave
        self.assertFalse(ra.emit(D1Connection(d), "DEMO_REVIEW_ELIGIBLE", "a1", "m", now=1, key="race"), "A lost the race and must not claim success")
        self.assertEqual(d.query("SELECT COUNT(*) n FROM rl_alerts")[0]["n"], 1)

    def test_works_on_a_plain_sqlite_connection_too(self):
        import sqlite3
        c = sqlite3.connect(":memory:")
        self.assertTrue(ra.emit(c, "DEMO_REVIEW_ELIGIBLE", "a1", "m", now=1, key="k"))
        self.assertFalse(ra.emit(c, "DEMO_REVIEW_ELIGIBLE", "a1", "m", now=1, key="k"))

    def test_the_adapters_unconditional_rowcount_is_not_relied_on(self):
        d = db(); conn = D1Connection(d)
        self.assertEqual(conn.execute("INSERT OR IGNORE INTO rl_alerts VALUES ('x','CRITICAL_RESEARCH_BLOCKER','a','m',1)").rowcount, 1)
        self.assertEqual(conn.execute("INSERT OR IGNORE INTO rl_alerts VALUES ('x','CRITICAL_RESEARCH_BLOCKER','a','m',1)").rowcount, 1)   # still 1: documents why rowcount cannot be used


if __name__ == "__main__":
    unittest.main()
