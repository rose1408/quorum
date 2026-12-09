import datetime, importlib.util, os, tempfile, unittest
from types import SimpleNamespace as C

from quorum import ctrader_export as ex, ctrader_package as pk, step_discovery as sd, step_signals as ss
from quorum.pine import parse
from quorum.pine_lab import evaluate
from tests.test_step_discovery import series


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class Package(unittest.TestCase):
    def test_package_is_complete_and_every_build_has_orders_compiled_out(self):
        with tempfile.TemporaryDirectory() as d:
            files = pk.build(d)
            for f in ("README.md", "compare_signals.py", "step_signals.py", "candidates.json", "QuorumParity.csproj"):
                self.assertIn(f, files)
            cs = [f for f in files if f.endswith(".cs")]
            self.assertEqual(len(cs), 5)
            for f in cs:
                code = open(os.path.join(d, f), encoding="utf-8").read()
                self.assertIn("ExecutionVerifiedBuild = false", code)
                self.assertIn("if (!ExecutionVerifiedBuild) return;", code)
                self.assertLess(code.index("if (!ExecutionVerifiedBuild) return;"), code.index("ExecuteMarketOrder"))
            with open(os.path.join(d, "README.md"), encoding="utf-8") as fh:
                self.assertIn("UNVERIFIED", fh.read())

    def test_compare_script_passes_identical_signals_and_fails_perturbed_ones(self):
        with tempfile.TemporaryDirectory() as d:
            pk.build(d)
            cmp_ = load(os.path.join(d, "compare_signals.py"), "cmp")
            cs = series(8, n=900)
            hist = [C(t=datetime.datetime.fromtimestamp(c.ts, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), open=c.open, high=c.high, low=c.low, close=c.close) for i, c in enumerate(cs)]
            cand = C(template="ema_cross", params=(8, 21), sl=2, rr=1)
            ref = cmp_.reference(hist, cand)
            self.assertTrue(ref)
            ok = cmp_.compare(ref, set(ref), hist)
            self.assertEqual(ok["verdict"], "PASS")
            bad = set(list(ref)[: max(1, len(ref) // 2)])
            self.assertEqual(cmp_.compare(ref, bad, hist)["verdict"], "FAIL")
            self.assertEqual(cmp_.compare(set(), set(), hist)["verdict"], "FAIL")      # nothing to compare is not a pass

    def test_reference_signals_cover_every_interpreter_entry_after_warmup(self):
        cs = series(5, n=2500)
        idx = {x.ts: i for i, x in enumerate(cs)}
        for tpl in ("band_revert", "donchian_break", "ema_cross", "momentum", "rsi_revert"):
            c = [x for x in sd.pool() if x.template == tpl][0]
            sig = {i for i, _ in ss.signals(cs, c)}
            trades, _ = evaluate(parse(c.source()), cs, 300, spread=0.1)
            self.assertTrue(trades, tpl)
            for t in trades:
                i = idx[t["entry_ts"]]
                if i >= 60:
                    self.assertIn(i, sig, (tpl, i))

    def test_a_verified_build_is_the_only_one_with_orders_compiled_in_and_still_gated_by_parameter(self):
        c = sd.pool()[0]
        self.assertFalse(ex.export_for_survivor(c, {"status": "PASSED_RESEARCH_GATES"})["orders_compiled_in"])
        out = ex.export_for_survivor(c, {"status": "PASSED_RESEARCH_GATES"}, execution_verified=True)
        self.assertTrue(out["orders_compiled_in"])
        self.assertIn("ExecutionVerifiedBuild = true", out["cbot_cs"])
        self.assertIn("DefaultValue = false", out["cbot_cs"])
        self.assertEqual(ex.structural_check(out["cbot_cs"]), [])

    def test_lint_rejects_a_build_that_could_order_without_the_gate(self):
        code = ex.cbot(sd.pool()[0]).replace("if (!ExecutionVerifiedBuild) return;", "")
        self.assertTrue(ex.structural_check(code))


if __name__ == "__main__":
    unittest.main()


class Zip(unittest.TestCase):
    def test_zip_is_deterministic_complete_checksummed_and_orders_are_off(self):
        import hashlib, zipfile
        with tempfile.TemporaryDirectory() as d:
            a, b = os.path.join(d, "a.zip"), os.path.join(d, "b.zip")
            pk.build_zip(a)
            pk.build_zip(b)
            with open(a, "rb") as fa, open(b, "rb") as fb:
                self.assertEqual(fa.read(), fb.read())
            with zipfile.ZipFile(a) as z:                # closed before the temp dir is removed (Windows cannot delete an open file)
                self.assertIsNone(z.testzip())
                names = {n.split("/", 1)[1]: z.read(n) for n in z.namelist()}
            self.assertEqual(len([n for n in names if n.endswith(".cs")]), 5)
            for line in names["SHA256SUMS.txt"].decode().splitlines():
                h, n = line.split("  ")
                self.assertEqual(hashlib.sha256(names[n]).hexdigest(), h)
            for n, data in names.items():
                if n.endswith(".cs"):
                    self.assertIn(b"ExecutionVerifiedBuild = false", data)
            readme = names["README.md"].decode()
            for word in ("DEMO", "Build", "compare_signals.py", "UNVERIFIED", "SHA256SUMS"):
                self.assertIn(word, readme)
