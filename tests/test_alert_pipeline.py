"""Batch 8: the discovery-to-notification path, exercised only on an isolated in-memory database with synthetic rows.
Nothing here can send a real notification (delivery is disabled without SMTP secrets) or create production evidence."""
import json
import os
import unittest

from quorum import lab_outbox, research_alerts, step_index_spec as spec
from quorum.d1 import D1Connection, D1QuotaError, SqliteD1
from quorum.demo_package import REQUIRED, build_package, render
from quorum.lab_runner import STRATEGY_SCHEMA
from quorum.notify_email import compose, deliver
from quorum.pine_paper import SCHEMA as PAPER_SCHEMA
from quorum.research_ledger import ResearchLedger

NOW = 1_800_000_000
SCHEMA_FILE = os.path.join(os.path.dirname(__file__), "..", "cloud", "lab-schema.sql")


def world(symbol="STEP_INDEX", verified=True, package=True):
    d1 = SqliteD1()
    for sql in STRATEGY_SCHEMA:
        d1.query(sql)
    d1.query("\n".join(l for l in open(SCHEMA_FILE).read().splitlines() if not l.lstrip().startswith("--")))
    conn = D1Connection(d1)
    ResearchLedger(conn)
    conn.executescript(PAPER_SCHEMA)
    for sql in spec.SCHEMA:
        d1.query(sql)
    d1.query("INSERT INTO lab_strategies VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", ["root", "root", None, "orig.pine", "pine", "h0", "//@version=5 original rules", symbol, "DERIV_PUBLIC", 300, 1, "owner"])
    d1.query("INSERT INTO lab_strategies VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", ["chal", "root", "root", "chal.pine", "pine", "h1", "//@version=5 challenger rules", symbol, "DERIV_PUBLIC", 300, 2, "owner"])
    if verified:
        d1.query("INSERT INTO lab_control(k,v,updated_at,updated_by) VALUES ('strategy_profile:root','acct-1',1,'owner')")      # the challenger inherits its lineage root's account profile
        for f in spec.required_for(symbol):
            spec.record_verification(d1, f, "ok", "synthetic test source", 1, recorded_by="test", provider="DERIV_PUBLIC", profile="acct-1", symbol=symbol)
    if package:
        led = ResearchLedger(conn)
        led.record_experiment("root", "baseline_holdout", "RECORDED", {"net": 0.01, "trades": 40}, now=NOW)
        led.record_experiment("chal", "holdout", "RECORDED", {"net": 0.05, "trades": 42}, now=NOW)
        led.record_experiment("chal", "stress", "RECORDED", {"net": 0.03}, now=NOW)
        conn.execute("INSERT INTO pp_watch VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", ("chal", symbol, "DERIV_PUBLIC", 300, 0.1, NOW, "hash", "cal1", 0, "REVIEW_ELIGIBLE", None, NOW, None, NOW))
        for i in range(3):
            conn.execute("INSERT INTO pp_trades VALUES (?,?,?,?,?,?,?,?)", ("chal", NOW + i, NOW + i + 1, "LONG", 1.0, 1.1, 0.1, 0.05))
        conn.commit()
    return d1, conn


class AlertSchemaAndFailures(unittest.TestCase):
    def test_schema_is_explicit_and_idempotent(self):
        d1, _ = world()
        self.assertEqual(lab_outbox.collect_alerts(d1, NOW)["QUEUED"], 0)     # table did not exist before: created, no error
        self.assertTrue(d1.query("SELECT name FROM sqlite_master WHERE name='rl_alerts'"))
        research_alerts.ensure_schema(d1)
        research_alerts.ensure_schema(d1)
        d1.query("INSERT INTO rl_alerts VALUES ('i','CRITICAL_RESEARCH_BLOCKER','chal','m',1)")
        with self.assertRaises(Exception):
            d1.query("DELETE FROM rl_alerts")                                    # append-only trigger survived re-creation

    def test_a_broken_alert_path_is_loud_not_silent(self):
        d1, _ = world()

        class Broken:
            def query(self, sql, params=()):
                if "rl_alerts" in sql:
                    raise RuntimeError("no such table: rl_alerts")
                return d1.query(sql, list(params))
        with self.assertRaises(lab_outbox.AlertPathError):
            lab_outbox.collect_alerts(Broken(), NOW)

    def test_quota_errors_still_propagate_as_quota_errors(self):
        class Quota:
            def query(self, sql, params=()):
                raise D1QuotaError("quota")
        with self.assertRaises(D1QuotaError):
            lab_outbox.collect_alerts(Quota(), NOW)


class OwnerPolicy(unittest.TestCase):
    def test_only_genuine_demo_eligibility_and_blockers_reach_the_owner(self):
        d1, conn = world()
        research_alerts.emit(conn, "VERIFIED_RESEARCH_DISCOVERY", "chal", "passed research gates", now=NOW)
        out = lab_outbox.collect_alerts(d1, NOW + 10)
        self.assertEqual(out["RECORDED_ONLY"], 1)
        self.assertEqual(d1.query("SELECT COUNT(*) n FROM lab_outbox")[0]["n"], 0)

    def test_unverified_execution_blocks_for_every_instrument(self):
        d1, conn = world(symbol="XAUUSD", verified=False)
        research_alerts.emit(conn, "DEMO_REVIEW_ELIGIBLE", "chal", "eligible", now=NOW, key="eligible")
        out = lab_outbox.collect_alerts(d1, NOW + 10)
        self.assertEqual(out.get("BLOCKED_EXECUTION_UNVERIFIED"), 1)
        self.assertEqual(d1.query("SELECT COUNT(*) n FROM lab_outbox")[0]["n"], 0)

    def test_incomplete_package_blocks_the_notice(self):
        d1, conn = world(package=False)
        research_alerts.emit(conn, "DEMO_REVIEW_ELIGIBLE", "chal", "eligible", now=NOW, key="eligible")
        self.assertEqual(lab_outbox.collect_alerts(d1, NOW + 10).get("BLOCKED_PACKAGE_INCOMPLETE"), 1)
        pkg, missing = build_package(d1, "chal")
        self.assertIn("research_evidence", missing)
        self.assertIn("prospective_evidence", missing)


class SyntheticDrill(unittest.TestCase):
    def test_full_lifecycle_creates_one_complete_package_without_sending_anything(self):
        d1, conn = world()
        research_alerts.emit(conn, "DEMO_REVIEW_ELIGIBLE", "chal", "Eligible for human review.", now=NOW, key="eligible")
        out = lab_outbox.collect_alerts(d1, NOW + 10)
        self.assertEqual(out["QUEUED"], 1)
        row = d1.query("SELECT * FROM lab_outbox")[0]
        payload = json.loads(row["payload_json"])
        self.assertFalse(payload["orders_enabled"])
        pkg = payload["package"]
        for k in REQUIRED:
            self.assertIn(k, pkg)
            self.assertNotIn(pkg[k], (None, "", [], {}), k)
        self.assertEqual(pkg["instrument"], "STEP_INDEX")
        self.assertIn("challenger rules", pkg["rules_source"])
        self.assertEqual(pkg["original_vs_challenger"]["original_holdout"]["net"], 0.01)
        self.assertEqual(pkg["prospective_evidence"]["trades"], 3)
        # dedupe: collecting again queues nothing new
        again = lab_outbox.collect_alerts(d1, NOW + 20)
        self.assertEqual(again["QUEUED"], 0)
        self.assertEqual(d1.query("SELECT COUNT(*) n FROM lab_outbox")[0]["n"], 1)
        # email body carries the package; delivery stays disabled without SMTP secrets, so the row remains PENDING
        msg = compose(dict(row), {"from": "a@b.c", "to": "x@y.z"})
        body = msg.get_content()
        self.assertIn("MANUAL DEMO EVALUATION PACKAGE", body)
        self.assertIn("INVALIDATION CONDITIONS", body)
        self.assertIn("Orders: DISABLED", body)
        deliver(d1, NOW + 30, {})
        self.assertEqual(d1.query("SELECT status FROM lab_outbox")[0]["status"], "PENDING")
        self.assertIn("MANUAL DEMO EVALUATION PACKAGE", render(pkg))

    def test_retry_backoff_and_dead_letter_are_visible(self):
        d1, conn = world()
        research_alerts.emit(conn, "DEMO_REVIEW_ELIGIBLE", "chal", "Eligible.", now=NOW, key="eligible")
        lab_outbox.collect_alerts(d1, NOW + 10)
        oid = d1.query("SELECT outbox_id FROM lab_outbox")[0]["outbox_id"]
        t = NOW + 100
        results = []
        for _ in range(lab_outbox.MAX_ATTEMPTS):
            results.append(lab_outbox.acknowledge(d1, oid, "FAILED", t, "smtp down"))
            t += 10 ** 6
        self.assertEqual(results[0], "RETRY")
        self.assertEqual(results[-1], "DEAD")
        self.assertEqual(d1.query("SELECT status,last_error FROM lab_outbox")[0]["status"], "DEAD")


if __name__ == "__main__":
    unittest.main()


class WithdrawalNotices(unittest.TestCase):
    def test_withdrawal_after_a_genuine_notice_is_a_separate_deduplicated_blocker(self):
        d1, conn = world()
        research_alerts.emit(conn, "DEMO_REVIEW_ELIGIBLE", "chal", "eligible", now=NOW)
        # the owner must have actually been told: the eligibility notice is queued AND acknowledged as delivered (a recorded alert alone is not proof)
        self.assertEqual(lab_outbox.collect_alerts(d1, NOW + 1)["QUEUED"], 1)
        oid = d1.query("SELECT outbox_id FROM lab_outbox WHERE kind='DEMO_REVIEW_ELIGIBLE'")[0]["outbox_id"]
        self.assertEqual(lab_outbox.acknowledge(d1, oid, "DELIVERED", NOW + 2), "DELIVERED")
        st = {"state": "SUSPENDED", "reason": "ELIGIBILITY_WITHDRAWN", "trades": 3}
        self.assertTrue(research_alerts.from_watch(conn, "chal", "SUSPENDED", st, now=NOW + 5))
        self.assertFalse(research_alerts.from_watch(conn, "chal", "SUSPENDED", st, now=NOW + 9))     # dedup
        kinds = [r["kind"] for r in d1.query("SELECT kind FROM rl_alerts ORDER BY created")]
        self.assertEqual(kinds, ["DEMO_REVIEW_ELIGIBLE", "CRITICAL_RESEARCH_BLOCKER"])
        lab_outbox.collect_alerts(d1, NOW + 10)
        sent = {r["kind"] for r in d1.query("SELECT kind FROM lab_outbox")}
        self.assertNotIn("VERIFIED_RESEARCH_DISCOVERY", sent)
        self.assertTrue(sent <= {"DEMO_REVIEW_ELIGIBLE", "CRITICAL_RESEARCH_BLOCKER"})
        msg = d1.query("SELECT message FROM rl_alerts WHERE kind='CRITICAL_RESEARCH_BLOCKER'")[0]["message"]
        self.assertIn("withdrawn", msg.lower())

    def test_withdrawal_of_a_strategy_the_owner_was_never_told_about_is_recorded_not_sent(self):
        d1, conn = world()
        st = {"state": "SUSPENDED", "reason": "ELIGIBILITY_WITHDRAWN", "trades": 3}
        research_alerts.from_watch(conn, "chal", "SUSPENDED", st, now=NOW)
        out = lab_outbox.collect_alerts(d1, NOW + 10)
        self.assertEqual(out["RECORDED_ONLY"], 1)
        self.assertEqual(d1.query("SELECT COUNT(*) n FROM lab_outbox")[0]["n"], 0)
