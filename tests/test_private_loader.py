import hashlib, os, shutil, tempfile, unittest
from quorum import release_manifest as rm
from quorum.private_loader import PrivateModuleMissing, PrivatePackage, NeutralStubStrategy, StubRejected, reject_stub, is_stub

def _symlink(src, dst):
    try:
        os.symlink(src, dst)
    except (OSError, NotImplementedError):
        raise unittest.SkipTest("symlinks cannot be created on this platform or account")


C1, C2 = "a" * 40, "b" * 40
OK = {"python": {"passed": 5, "failed": 0}, "javascript": {"passed": 3, "failed": 0}}


def make(d, extra=None):
    os.makedirs(os.path.join(d, "agents"))
    for rel, text in (("agents/m.py", "VALUE = 7\n"), ("rules.mjs", "export const x=1;\n"), *(extra or {}).items()):
        with open(os.path.join(d, rel), "wb") as f:                      # bytes, so line endings are identical on every platform
            f.write(text.encode())


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        make(self.d)
        self.m = rm.build(self.d, package_version="1.0.0", public_commit=C1, private_commit=C2, tests=OK)
        self.pin = rm.write(self.m, self.d)
        self.addCleanup(shutil.rmtree, self.d, True)

    def open(self, **kw):
        a = dict(expected_version="1.0.0", expected_manifest_sha256=self.pin)
        a.update(kw)
        return PrivatePackage.open(self.d, **a)


class ManifestTests(Base):
    def test_clean_package_passes(self):
        self.assertEqual(rm.verify(self.d, expected_version="1.0.0", expected_manifest_sha256=self.pin, expected_public_commit=C1, require_tests_passed=True), [])

    def test_one_byte_change_fails(self):
        p = os.path.join(self.d, "rules.mjs")
        b = bytearray(open(p, "rb").read()); b[0] ^= 1; open(p, "wb").write(bytes(b))
        self.assertTrue(any("rules.mjs" in w for w in rm.verify(self.d)))

    def test_missing_extra_symlink_and_traversal_fail(self):
        os.remove(os.path.join(self.d, "rules.mjs"))
        self.assertTrue(rm.verify(self.d))
        make2 = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, make2, True)
        make(make2); m = rm.build(make2, package_version="1", public_commit=C1, private_commit=C2, tests=OK); rm.write(m, make2)
        open(os.path.join(make2, "extra.py"), "w").write("x=1\n")
        self.assertTrue(any("not in the manifest" in w for w in rm.verify(make2)))
        os.remove(os.path.join(make2, "extra.py")); os.remove(os.path.join(make2, "rules.mjs"))
        _symlink(os.path.join(make2, "agents", "m.py"), os.path.join(make2, "rules.mjs"))
        self.assertTrue(any("rules.mjs" in w for w in rm.verify(make2)))
        m["modules"]["../evil.py"] = "0" * 64; rm.write(m, make2)
        self.assertTrue(any("unsafe" in w for w in rm.verify(make2)))

    def test_manifest_rewritten_is_caught_by_pin_and_version_and_commit(self):
        self.m["modules"]["rules.mjs"] = "0" * 64; rm.write(self.m, self.d)
        w = rm.verify(self.d, expected_manifest_sha256=self.pin)
        self.assertTrue(any("pinned hash" in x for x in w))
        self.assertTrue(rm.verify(self.d, expected_version="2.0.0"))
        self.assertTrue(rm.verify(self.d, expected_public_commit=C2))

    def test_failed_tests_and_bundle_mismatch_close_the_gate(self):
        bad = rm.build(self.d, package_version="1", public_commit=C1, private_commit=C2, tests={"python": {"passed": 5, "failed": 1}}); rm.write(bad, self.d)
        self.assertTrue(rm.verify(self.d, require_tests_passed=True))
        bundle = os.path.join(self.d, "..", "b.bin"); open(bundle, "wb").write(b"abc")
        self.addCleanup(os.remove, bundle)
        m = rm.build(self.d, package_version="1", public_commit=C1, private_commit=C2, tests=OK, bundle_path=bundle); rm.write(m, self.d)
        self.assertEqual(rm.verify(self.d, bundle_path=bundle), [])
        open(bundle, "wb").write(b"abd")
        self.assertTrue(rm.verify(self.d, bundle_path=bundle))

    def test_missing_and_malformed_manifest(self):
        os.remove(os.path.join(self.d, rm.MANIFEST_NAME)); self.assertEqual(rm.verify(self.d), ["manifest is missing"])
        open(os.path.join(self.d, rm.MANIFEST_NAME), "w").write("{nope"); self.assertTrue(rm.verify(self.d))
        self.assertEqual(rm.verify("/nonexistent/x"), ["package directory is missing"])


class LoaderTests(Base):
    def test_loads_and_executes_declared_module(self):
        self.assertEqual(self.open().load_python("agents/m.py", "quorum._t_private_m", "quorum").VALUE, 7)

    def test_unconfigured_fails_closed(self):
        with self.assertRaises(PrivateModuleMissing) as c:
            PrivatePackage.open(environ={})
        self.assertEqual(c.exception.code, "PRIVATE_MODULE_MISSING")
        self.assertEqual(c.exception.record()["strategy_work_done"], False)

    def test_pin_and_version_are_required_not_optional(self):
        with self.assertRaises(PrivateModuleMissing):
            PrivatePackage.open(self.d, expected_version="1.0.0")
        with self.assertRaises(PrivateModuleMissing):
            PrivatePackage.open(self.d, expected_manifest_sha256=self.pin)

    def test_tampering_modification_missing_and_swap_after_open(self):
        pkg = self.open()
        open(os.path.join(self.d, "agents", "m.py"), "w").write("VALUE = 8\n")        # swapped after verification
        with self.assertRaises(PrivateModuleMissing):
            pkg.load_python("agents/m.py", "quorum._t_private_m2", "quorum")
        with self.assertRaises(PrivateModuleMissing):
            self.open()
        with self.assertRaises(PrivateModuleMissing):
            pkg.read("undeclared.py")

    def test_environment_configuration_and_no_stub_fallback(self):
        env = {"QUORUM_PRIVATE_PACKAGE_DIR": self.d, "QUORUM_PRIVATE_PACKAGE_VERSION": "1.0.0", "QUORUM_PRIVATE_MANIFEST_SHA256": self.pin}
        self.assertIsNotNone(PrivatePackage.open(environ=env))
        env["QUORUM_PRIVATE_PACKAGE_DIR"] = self.d + "-gone"
        with self.assertRaises(PrivateModuleMissing):
            PrivatePackage.open(environ=env)


class RaceAndPathTests(Base):
    def test_open_hashes_and_parses_the_same_manifest_bytes(self):
        import unittest.mock as mock
        calls = []
        real = rm.read_manifest_bytes
        def once(d):
            calls.append(d); return real(d)
        with mock.patch.object(rm, "read_manifest_bytes", once), mock.patch.object(rm, "load", side_effect=AssertionError("second read")), \
                mock.patch.object(rm, "verify", side_effect=AssertionError("re-read path")):
            pkg = self.open()
        self.assertEqual(len(calls), 1)
        self.assertEqual(pkg.manifest, rm.parse(real(self.d)))
        self.assertEqual(pkg.manifest["modules"], self.m["modules"])

    def test_manifest_swapped_after_open_does_not_change_what_was_trusted(self):
        pkg = self.open()
        trusted = dict(pkg.manifest["modules"])
        bad = dict(self.m); bad["modules"] = dict(self.m["modules"], **{"rules.mjs": "0" * 64}); rm.write(bad, self.d)
        self.assertEqual(pkg.manifest["modules"], trusted)
        self.assertEqual(pkg.read("rules.mjs"), b"export const x=1;\n")        # still judged against the digest that was verified

    def test_symlinked_directory_is_refused_everywhere(self):
        outside = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, outside, True)
        with open(os.path.join(outside, "m.py"), "w") as f: f.write("VALUE = 7\n")
        shutil.rmtree(os.path.join(self.d, "agents")); _symlink(outside, os.path.join(self.d, "agents"))     # same bytes, reached through a symlinked directory
        self.assertIsNone(rm.safe_module_path(self.d, "agents/m.py"))
        self.assertTrue(rm.verify(self.d, expected_manifest_sha256=self.pin))
        with self.assertRaises(PrivateModuleMissing):
            self.open()

    def test_traversal_and_odd_paths_are_refused(self):
        for rel in ("../x.py", "agents/../rules.mjs", "/etc/passwd", "a\\b.py", "", "agents/", "./rules.mjs", "agents//m.py", "rules.mjs\0"):
            self.assertIsNone(rm.safe_module_path(self.d, rel), repr(rel))
        self.assertIsNone(rm.safe_module_path(self.d, "agents"))              # a directory is not a module
        self.assertIsNotNone(rm.safe_module_path(self.d, "agents/m.py"))
        pkg = self.open()
        for rel in ("../x.py", "/etc/passwd"):
            with self.assertRaises(PrivateModuleMissing):
                pkg.read(rel)

    def test_symlinked_package_root_and_symlinked_manifest_are_refused(self):
        link = self.d + "-link"; _symlink(self.d, link); self.addCleanup(os.remove, link)
        self.assertTrue(rm.verify(link))
        os.rename(os.path.join(self.d, rm.MANIFEST_NAME), os.path.join(self.d, "real.json")); _symlink("real.json", os.path.join(self.d, rm.MANIFEST_NAME))
        self.assertIsNone(rm.read_manifest_bytes(self.d))
        with self.assertRaises(PrivateModuleMissing):
            self.open()


class ReleaseGateTests(Base):
    def setUp(self):
        super().setUp()
        self.bundle = os.path.join(tempfile.mkdtemp(), "worker.mjs"); self.addCleanup(shutil.rmtree, os.path.dirname(self.bundle), True)
        with open(self.bundle, "wb") as f: f.write(b"bundle")
        self.m = rm.build(self.d, package_version="1.0.0", public_commit=C1, private_commit=C2, tests=OK, bundle_path=self.bundle)
        self.pin = rm.write(self.m, self.d)
        self.mods = sorted(self.m["modules"])

    def gate(self, **kw):
        a = dict(expected_version="1.0.0", expected_manifest_sha256=self.pin, expected_public_commit=C1, expected_private_commit=C2,
                 required_modules=self.mods, bundle_path=self.bundle)
        a.update(kw)
        return rm.release_gate(self.d, **a)

    def test_all_inputs_matching_passes(self):
        self.assertEqual(self.gate(), [])

    def test_every_input_is_mandatory(self):
        for k in ("expected_version", "expected_manifest_sha256", "expected_public_commit", "expected_private_commit", "required_modules", "bundle_path"):
            self.assertTrue(self.gate(**{k: None}), k)

    def test_wrong_identity_inventory_tests_and_bundle_each_close_the_gate(self):
        self.assertTrue(self.gate(expected_public_commit="c" * 40))
        self.assertTrue(self.gate(expected_private_commit="c" * 40))
        self.assertTrue(self.gate(expected_public_commit="abc"))
        self.assertTrue(self.gate(required_modules=self.mods + ["more.py"]))
        self.assertTrue(self.gate(required_modules=self.mods[:-1]))
        with open(self.bundle, "wb") as f: f.write(b"bundlE")
        self.assertTrue(any("bundle" in w for w in self.gate()))
        with open(self.bundle, "wb") as f: f.write(b"bundle")
        failing = rm.build(self.d, package_version="1.0.0", public_commit=C1, private_commit=C2, tests={"python": {"passed": 5, "failed": 0}}, bundle_path=self.bundle)
        pin = rm.write(failing, self.d)
        self.assertTrue(any("test suite" in w for w in self.gate(expected_manifest_sha256=pin)))        # javascript evidence absent
        zero = rm.build(self.d, package_version="1.0.0", public_commit=C1, private_commit=C2, tests={"python": {"passed": 0, "failed": 0}, "javascript": OK["javascript"]}, bundle_path=self.bundle)
        self.assertTrue(self.gate(expected_manifest_sha256=rm.write(zero, self.d)))


class StubTests(unittest.TestCase):
    def test_stub_is_inert_and_rejected_outside_fixture_runs(self):
        s = NeutralStubStrategy()
        self.assertTrue(is_stub(s)); self.assertEqual(s.signals([1, 2]), [None, None]); self.assertIsNone(s.on_candle(1))
        with self.assertRaises(StubRejected):
            reject_stub(s)
        self.assertIs(reject_stub(s, test_fixture_run=True), s)
        self.assertTrue(is_stub({"marker": "NEUTRAL_STUB"})); self.assertFalse(is_stub(object()))
        o = object(); self.assertIs(reject_stub(o), o)


if __name__ == "__main__":
    unittest.main()


class LeakScanTests(unittest.TestCase):
    def test_scanner_flags_planted_secrets_and_data_but_not_clean_files(self):
        import subprocess, importlib.util
        spec = importlib.util.spec_from_file_location("leak_scan", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "leak_scan.py"))
        ls = importlib.util.module_from_spec(spec); spec.loader.exec_module(ls)
        d = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, d, True)
        subprocess.run(["git", "init", "-q"], cwd=d, check=True)
        with open(os.path.join(d, "ok.py"), "w") as f: f.write("x = 1\n")
        with open(os.path.join(d, "bad.py"), "w") as f: f.write("t = 'ghp_" + "A" * 36 + "'\n")
        with open(os.path.join(d, "data.csv"), "w") as f: f.write("a,b\n")
        with open(os.path.join(d, "rows.txt"), "w") as f: f.write("".join(f"2026-01-01 00:{i % 60:02d}:00,{i}.10,{i}.20,{i}.00,{i}.15\n" for i in range(80)))
        got = {(p, r) for p, r in ls.scan(d)}
        self.assertIn(("bad.py", "github-token"), got)
        self.assertIn(("data.csv", "data-file-extension"), got)
        self.assertTrue(any(p == "rows.txt" for p, _ in got))
        self.assertFalse(any(p == "ok.py" for p, _ in got))
        self.assertTrue(all("ghp_" not in r for _, r in got))                # the value is never reported
