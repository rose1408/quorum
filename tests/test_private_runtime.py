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


if __name__ == "__main__":
    unittest.main()
