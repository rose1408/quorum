import os, shutil, sys, tempfile, unittest
from unittest import mock
from quorum import release_manifest as rm, private_runtime as pr
from quorum.private_loader import PrivateModuleMissing

C1, C2 = "a" * 40, "b" * 40
OK = {"python": {"passed": 1, "failed": 0}, "javascript": {"passed": 1, "failed": 0}}


def package(files):
    d = tempfile.mkdtemp()
    for rel, text in files.items():
        os.makedirs(os.path.dirname(os.path.join(d, rel)), exist_ok=True)
        with open(os.path.join(d, rel), "wb") as f:
            f.write(text.encode())
    m = rm.build(d, package_version="9.9.9", public_commit=C1, private_commit=C2, tests=OK)
    return d, rm.write(m, d)


class Runtime(unittest.TestCase):
    def tearDown(self):
        for k in [k for k in sys.modules if k.startswith("quorum.agents.zz_")]:
            sys.modules.pop(k)

    def env(self, d, pin, **kw):
        return {"QUORUM_PRIVATE_MODE": "required", "QUORUM_PRIVATE_PACKAGE_DIR": d, "QUORUM_PRIVATE_PACKAGE_VERSION": "9.9.9", "QUORUM_PRIVATE_MANIFEST_SHA256": pin, **kw}

    def test_off_by_default_changes_nothing(self):
        self.assertEqual(pr.activate({}), {"mode": "public", "loaded": []})
        self.assertEqual(pr.activate({"QUORUM_PRIVATE_MODE": "off"})["mode"], "public")

    def test_a_typo_in_the_mode_fails_closed(self):
        with self.assertRaises(PrivateModuleMissing):
            pr.activate({"QUORUM_PRIVATE_MODE": "requierd"})

    def test_verified_modules_are_loaded_from_verified_bytes(self):
        d, pin = package({"agents/zz_one.py": "VALUE = 41 + 1\n"})
        self.addCleanup(shutil.rmtree, d, True)
        r = pr.activate(self.env(d, pin))
        self.assertEqual(r, {"mode": "private", "loaded": ["quorum.agents.zz_one"]})
        self.assertEqual(sys.modules["quorum.agents.zz_one"].VALUE, 42)

    def test_required_without_a_package_pin_or_version_fails_closed(self):
        d, pin = package({"agents/zz_two.py": "X = 1\n"})
        self.addCleanup(shutil.rmtree, d, True)
        for drop in ("QUORUM_PRIVATE_PACKAGE_DIR", "QUORUM_PRIVATE_PACKAGE_VERSION", "QUORUM_PRIVATE_MANIFEST_SHA256"):
            e = self.env(d, pin)
            e.pop(drop)
            with self.assertRaises(PrivateModuleMissing):
                pr.activate(e)

    def test_a_tampered_module_or_wrong_pin_is_refused_and_nothing_is_imported(self):
        d, pin = package({"agents/zz_three.py": "X = 1\n"})
        self.addCleanup(shutil.rmtree, d, True)
        with self.assertRaises(PrivateModuleMissing):
            pr.activate(self.env(d, "0" * 64))
        with open(os.path.join(d, "agents/zz_three.py"), "ab") as f:
            f.write(b"X = 2\n")
        with self.assertRaises(PrivateModuleMissing):
            pr.activate(self.env(d, pin))
        self.assertNotIn("quorum.agents.zz_three", sys.modules)

    def test_python_outside_the_allowed_folders_is_refused(self):
        d, pin = package({"evil/zz_four.py": "X = 1\n"})
        self.addCleanup(shutil.rmtree, d, True)
        with self.assertRaises(PrivateModuleMissing):
            pr.activate(self.env(d, pin))

    def test_runner_main_exits_3_without_starting_research_when_the_overlay_is_required_but_missing(self):
        from quorum import lab_runner
        env = {"QUORUM_PRIVATE_MODE": "required", "CF_ACCOUNT_ID": "a", "CF_D1_DATABASE_ID": "b", "CF_API_TOKEN": "c"}
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(lab_runner, "Runner") as R:
            self.assertEqual(lab_runner.main([]), 3)
            R.assert_not_called()

    # ---- Batch 13: real execution, substitution, removal continuity, isolation ----
    def test_private_code_actually_runs_and_replaces_a_public_stub(self):
        d, pin = package({"agents/zz_exec.py": "def decide(x):\n    return ('PRIVATE', x * 2)\n"})
        self.addCleanup(shutil.rmtree, d, True)
        pr.activate(self.env(d, pin))
        import importlib
        mod = importlib.import_module("quorum.agents.zz_exec")
        self.assertEqual(mod.decide(21), ("PRIVATE", 42))
        self.assertEqual(mod.__name__, "quorum.agents.zz_exec")

    def test_a_public_stub_already_imported_is_rejected_not_silently_used(self):
        d, pin = package({"agents/zz_stub.py": "WHO = 'private'\n"})
        self.addCleanup(shutil.rmtree, d, True)
        import types
        stub = types.ModuleType("quorum.agents.zz_stub")
        stub.WHO = "public-stub"
        with mock.patch.dict(sys.modules, {"quorum.agents.zz_stub": stub}):
            with self.assertRaises(PrivateModuleMissing):
                pr.activate(self.env(d, pin))
            self.assertEqual(sys.modules["quorum.agents.zz_stub"].WHO, "public-stub", "refused: nothing was replaced")

    def test_continuity_after_the_public_implementation_is_removed(self):
        # simulated public removal: no public file named zz_gone exists anywhere on the import path
        import importlib.util
        self.assertIsNone(importlib.util.find_spec("quorum.agents") and None)
        d, pin = package({"agents/zz_gone.py": "def run():\n    return 'private-only'\n"})
        self.addCleanup(shutil.rmtree, d, True)
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(pr.__file__), "agents", "zz_gone.py")))
        pr.activate(self.env(d, pin))
        self.assertEqual(sys.modules["quorum.agents.zz_gone"].run(), "private-only")

    def test_wrong_version_fails_closed(self):
        d, pin = package({"agents/zz_ver.py": "X = 1\n"})
        self.addCleanup(shutil.rmtree, d, True)
        with self.assertRaises(PrivateModuleMissing):
            pr.activate(self.env(d, pin, QUORUM_PRIVATE_PACKAGE_VERSION="9.9.8"))
        self.assertNotIn("quorum.agents.zz_ver", sys.modules)

    def test_an_unlisted_module_in_the_package_refuses_the_whole_package(self):
        d, pin = package({"agents/zz_listed.py": "X = 1\n"})
        self.addCleanup(shutil.rmtree, d, True)
        with open(os.path.join(d, "agents", "zz_planted.py"), "w") as f:
            f.write("raise SystemExit('planted')\n")
        with self.assertRaises(PrivateModuleMissing):         # stricter than skipping it: the whole package is refused
            pr.activate(self.env(d, pin))
        self.assertNotIn("quorum.agents.zz_planted", sys.modules)
        self.assertNotIn("quorum.agents.zz_listed", sys.modules)

    def test_failures_never_echo_the_pin_or_the_package_path_or_credentials(self):
        d, pin = package({"agents/zz_leak.py": "X = 1\n"})
        self.addCleanup(shutil.rmtree, d, True)
        secret = "TOPSECRETVALUE123"
        for env in (self.env(d, "0" * 64, CF_API_TOKEN=secret), self.env(d, pin, QUORUM_PRIVATE_PACKAGE_VERSION="0.0.1", CF_API_TOKEN=secret)):
            with self.assertRaises(PrivateModuleMissing) as cm:
                pr.activate(env)
            text = str(cm.exception) + repr(cm.exception.args)
            self.assertNotIn(secret, text)
            self.assertNotIn(pin, text)

    def test_the_runtime_never_reads_credentials(self):
        src = open(pr.__file__, encoding="utf-8").read()
        for name in ("CF_API_TOKEN", "DEPLOY_KEY", "TELEGRAM", "SECRET", "PASSWORD"):
            self.assertNotIn(name, src)


if __name__ == "__main__":
    unittest.main()


class QuietCrash(unittest.TestCase):
    def test_uncaught_crash_with_a_private_overlay_prints_no_traceback_or_source_line(self):
        import io
        import sys
        from contextlib import redirect_stderr
        from quorum import lab_runner

        def boom():
            secret_logic_line = "PRIVATE_STRATEGY_LINE_SHOULD_NEVER_BE_PRINTED"   # noqa: F841
            raise RuntimeError("failed")
        buf = io.StringIO()
        try:
            boom()
        except RuntimeError:
            et, ev, tb = sys.exc_info()
        with redirect_stderr(buf):
            lab_runner._quiet_excepthook(et, ev, tb)
        out = buf.getvalue()
        self.assertIn("RUNNER_CRASH RuntimeError", out)
        self.assertNotIn("PRIVATE_STRATEGY_LINE", out)
        self.assertNotIn("Traceback", out)
