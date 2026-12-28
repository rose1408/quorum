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


if __name__ == "__main__":
    unittest.main()
