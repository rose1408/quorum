import glob, json, os, unittest, subprocess, sys, collections

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FX = os.path.join(ROOT, "cloud", "fixtures")
NAMES = ["fusion_real.json", "fusion_real2.json", "stepq_real.json", "stepq_real2.json", "weekly_dip_real.json", "all_day_long_real.json"]


class SyntheticFixtureTests(unittest.TestCase):
    def test_every_candle_fixture_is_labelled_synthetic_and_dated_impossibly(self):
        for n in NAMES:
            d = json.load(open(os.path.join(FX, n)))
            self.assertTrue(d["provenance"].startswith("SYNTHETIC"), n)
            self.assertLess(d["candles"][0][0], 1_100_000_000, n)         # before 2004: no market in these files can be live data

    def test_no_fixture_is_stored_unlabelled(self):
        for path in glob.glob(os.path.join(FX, "*.json")):
            d = json.load(open(path))
            if isinstance(d, dict) and "candles" in d:
                self.assertIn("provenance", d, path)

    def test_the_generators_reproduce_the_files_exactly(self):
        before = {n: open(os.path.join(FX, n), "rb").read() for n in NAMES}
        env = dict(os.environ, PYTHONPATH=ROOT)
        for gen in ("make_synthetic_fusion.py", "make_synthetic_rules.py"):
            subprocess.run([sys.executable, os.path.join(FX, gen)], check=True, cwd=ROOT, env=env, capture_output=True)
        for n in NAMES:
            self.assertEqual(open(os.path.join(FX, n), "rb").read(), before[n], n)

    def test_breakout_source_is_present_on_both_sides(self):
        d = json.load(open(os.path.join(FX, "fusion_real2.json")))
        c = collections.Counter((s[2], s[1]) for s in d["signals"])
        self.assertGreaterEqual(c[("BREAKOUT", 1)], 3)
        self.assertGreaterEqual(c[("BREAKOUT", -1)], 3)
        self.assertGreater(c[("TREND", 1)] + c[("TREND", -1)], 20)

    def test_no_production_module_reads_the_fixture_folder(self):
        for path in glob.glob(os.path.join(ROOT, "quorum", "**", "*.py"), recursive=True):
            self.assertNotIn("cloud/fixtures", open(path, encoding="utf-8").read(), path)


if __name__ == "__main__":
    unittest.main()
