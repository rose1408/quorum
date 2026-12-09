import json, os, re, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = os.path.join(ROOT, "docs", "branch_protection.json")


def workflow_checks():
    """Check names the PR workflows produce: Quorum tests (matrix), source-history, parser-tests."""
    out = set()
    t = open(os.path.join(ROOT, ".github/workflows/tests.yml")).read()
    oses = re.search(r"os:\s*\[([^\]]*)\]", t).group(1).replace(" ", "").split(",")
    pys = [p.strip().strip("'\"") for p in re.search(r"python:\s*\[([^\]]*)\]", t).group(1).split(",")]
    for o in oses:
        for p in pys:
            out.add(f"tests ({p}, {o})")
    out.add("source-history") if "source-history:" in open(os.path.join(ROOT, ".github/workflows/security.yml")).read() else None
    out.add("parser-tests") if "parser-tests:" in open(os.path.join(ROOT, ".github/workflows/cloud-tests.yml")).read() else None
    return out


class BranchProtection(unittest.TestCase):
    def test_required_checks_match_the_workflows_exactly_and_admins_are_enforced(self):
        cfg = json.load(open(CONFIG))
        self.assertEqual(set(cfg["required_status_checks"]["contexts"]), workflow_checks())
        self.assertEqual(len(cfg["required_status_checks"]["contexts"]), 6)
        self.assertTrue(cfg["enforce_admins"])
        self.assertFalse(cfg["allow_force_pushes"])
        self.assertFalse(cfg["allow_deletions"])

    def test_no_required_check_is_path_filtered_away(self):
        for f in ("tests.yml", "security.yml", "cloud-tests.yml"):
            t = open(os.path.join(ROOT, ".github/workflows", f)).read()
            pr = t.split("pull_request:")[1].split("permissions:")[0]
            self.assertNotIn("paths", pr, f)


if __name__ == "__main__":
    unittest.main()
