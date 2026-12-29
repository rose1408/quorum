"""Exploratory MTF paper tests (quorum_vta_*) must never reach a promotion, eligibility or notification path. Structural guard: only the daily report may
read these tables on the Python side."""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
ALLOWED_READERS = {"daily_report.py"}
FORBIDDEN = ("research_ledger.py", "research_alerts.py", "lab_outbox.py", "demo_package.py", "pine_paper.py", "step_index_spec.py", "evolution.py", "evolution_store.py")


class Isolation(unittest.TestCase):
    def test_only_the_daily_report_reads_the_paper_test_tables(self):
        users = {p.name for p in (ROOT / "quorum").rglob("*.py") if re.search(r"quorum_vta_|vtaSummary", p.read_text(encoding="utf-8"))}
        self.assertTrue(users <= ALLOWED_READERS, users)

    def test_promotion_and_notification_modules_do_not_mention_them(self):
        for name in FORBIDDEN:
            self.assertNotRegex((ROOT / "quorum" / name).read_text(encoding="utf-8"), r"quorum_vta|vta_")

    def test_the_worker_only_displays_them(self):
        app = (ROOT / "cloud" / "app.mjs").read_text(encoding="utf-8")
        self.assertNotRegex(app, r"INSERT\s+INTO\s+(lab_outbox|rl_alerts)")
        for f in ("vta.mjs", "vta-runner.mjs"):
            self.assertNotRegex((ROOT / "cloud" / f).read_text(encoding="utf-8"), r"lab_outbox|rl_alerts|rl_states|DEMO_REVIEW")


class FrozenStrategyEvidenceCannotQualify(unittest.TestCase):
    """The frozen rule-runner and MTF paper tests have confirmed defects (late fills, skipped late closes, incomplete HTF candles). Their observations are
    exploratory by construction: no table they write is read by any qualification, eligibility, governance or notification path."""
    TABLES = r"quorum_vta_|quorum_rule_|vtaSummary|ruleSummary"

    def test_python_qualification_paths_never_read_them(self):
        users = {p.name for p in (ROOT / "quorum").rglob("*.py") if re.search(self.TABLES, p.read_text(encoding="utf-8"))}
        self.assertTrue(users <= ALLOWED_READERS, users)

    def test_worker_governance_lab_and_alert_code_never_read_them(self):
        for f in ("governance.mjs", "lab.mjs", "lab-runner-support.mjs"):
            path = ROOT / "cloud" / f
            if path.exists():
                self.assertNotRegex(path.read_text(encoding="utf-8"), self.TABLES, f)

    def test_the_runners_never_write_qualification_tables(self):
        for f in ("rule-runner.mjs", "vta-runner.mjs", "vta.mjs"):
            self.assertNotRegex((ROOT / "cloud" / f).read_text(encoding="utf-8"), r"(INSERT|UPDATE|DELETE)[^;`'\"]*\b(rl_|lab_|pp_)", f)

    def test_exploratory_summaries_are_never_promotable_even_when_clean(self):
        src = (ROOT / "cloud" / "vta-runner.mjs").read_text(encoding="utf-8")
        self.assertIn("qualifiesForPromotion:false", src)
        self.assertNotIn("qualifiesForPromotion:true", src)

    def test_unreliable_flags_exist_for_each_confirmed_defect_class(self):
        runner = (ROOT / "cloud" / "vta-runner.mjs").read_text(encoding="utf-8")
        for flag in ("MISSING_CANDLES_WHILE_OPEN", "REPLAY_TRUNCATED"):
            self.assertIn(flag, runner)


if __name__ == "__main__":
    unittest.main()
