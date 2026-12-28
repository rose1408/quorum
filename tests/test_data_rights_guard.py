"""Integration guard for the data-rights remediation (#112): after it is merged, nothing derived from restricted provider data may come back through
overlapping changes, generated bundles or documentation. It is skipped on a tree that does not yet contain the remediation (it would be testing the
problem #112 fixes) and becomes active the moment #112 is part of the tree, i.e. on the reconciled #113."""
import os
import re
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REMEDIATED = not os.path.exists(os.path.join(ROOT, "research", "offline-study-2026-12", "results_step.json"))
RESULT_FIGURE = re.compile(r"(?:[+\-]\d+(?:\.\d+)?R\s+over\s+\d+\s+trades|PF\s+\d+\.\d+,\s*max drawdown|\bover\s+\d+\s+trades\s*\(PF)")


def tracked(*suffixes):
    out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout.decode().split("\0")
    return [f for f in out if f.endswith(suffixes) and os.path.isfile(os.path.join(ROOT, f))]


@unittest.skipUnless(REMEDIATED, "the data-rights remediation (#112) is not in this tree yet")
class DataRightsRemainsRemediated(unittest.TestCase):
    def test_leak_scan_finds_nothing(self):
        r = subprocess.run([sys.executable, "tools/leak_scan.py", "."], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout[-400:])

    def test_no_study_result_figures_in_any_source_bundle_or_document(self):
        bad = []
        for rel in tracked(".mjs", ".py", ".md", ".json", ".yml", ".html"):
            if rel.startswith("tests/") or rel == "tools/leak_scan.py":
                continue
            with open(os.path.join(ROOT, rel), encoding="utf-8", errors="ignore") as f:
                if RESULT_FIGURE.search(f.read()):
                    bad.append(rel)                      # path only, never the matched text
        self.assertEqual(bad, [])

    def test_the_generated_bundle_equals_a_rebuild_so_no_stale_text_rides_in_it(self):
        bundle = os.path.join(ROOT, "cloud", "dist", "worker.single.mjs")
        before = open(bundle, "rb").read()
        subprocess.run(["node", "cloud/build-single.mjs"], cwd=ROOT, check=True, capture_output=True)
        try:
            self.assertEqual(open(bundle, "rb").read(), before)
        finally:
            open(bundle, "wb").write(before)

    def test_frozen_strategy_rule_files_hold_no_result_text(self):
        for rel in ("cloud/vta.mjs", "cloud/rules.mjs", "cloud/stepq.mjs", "cloud/rule-runner.mjs", "cloud/vta-runner.mjs"):
            text = open(os.path.join(ROOT, rel), encoding="utf-8").read()
            self.assertIsNone(RESULT_FIGURE.search(text), rel)


if __name__ == "__main__":
    unittest.main()
