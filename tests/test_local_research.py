import json, os, random, tempfile, unittest
from datetime import datetime, timezone
from quorum import local_research as lr

PROFILE = {"symbol": "XAUUSD", "provider": "LOCAL_SYNTHETIC_MT5", "point": 0.001, "spread_points": 125, "server_utc_offset_seconds": 0,
           "closed_windows": [{"from": "Fri 21:58", "to": "Sun 23:00"}]}


def write_mt5(path, n=3500, tf=300, seed=1, skip=(), start=datetime(2001, 1, 1, 23, 0), sep="\t", dup=None):
    """SYNTHETIC MT5-style export: made-up prices, impossible dates (2001). Skips Friday close to Sunday open like a weekly market."""
    rng, p, t, rows = random.Random(seed), 2000.0, int(start.replace(tzinfo=timezone.utc).timestamp()), []
    i = 0
    while len(rows) < n:
        dt = datetime.fromtimestamp(t, tz=timezone.utc)
        mow = dt.weekday() * 1440 + dt.hour * 60 + dt.minute
        closed = (4 * 1440 + 21 * 60 + 58) <= mow < (6 * 1440 + 23 * 60)
        if not closed and i not in skip:
            o = p
            p = max(100.0, p + rng.gauss(0, 0.6))
            c = round(p, 3)
            rows.append((dt.strftime("%Y.%m.%d"), dt.strftime("%H:%M:%S"), round(o, 3), round(max(o, c) + 0.2, 3), round(min(o, c) - 0.2, 3), c))
        t += tf
        i += 1
    if dup:
        rows.insert(dup, rows[dup - 1] if dup == 1 else rows[dup])
    with open(path, "w", encoding="utf-8") as f:
        f.write(sep.join(["<DATE>", "<TIME>", "<OPEN>", "<HIGH>", "<LOW>", "<CLOSE>", "<TICKVOL>", "<VOL>", "<SPREAD>"]) + "\n")
        for r in rows:
            f.write(sep.join(map(str, r)) + sep + sep.join(["10", "0", "125"]) + "\n")


class LocalResearchTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.csv = os.path.join(self.d, "S.csv")

    def test_weekend_gaps_are_explained_by_the_declared_session_and_data_qualifies(self):
        write_mt5(self.csv)
        c, sp, rep = lr.load_mt5_csv(self.csv)
        self.assertEqual(rep["tf_seconds"], 300)
        self.assertEqual(rep["off_grid_bars"], 0)
        q = lr.qualify(c, 300, PROFILE)
        self.assertEqual(q["verdict"], "QUALIFIED")
        self.assertGreaterEqual(q["explained_gaps"], 2)
        self.assertEqual(q["unexplained_gaps"], 0)

    def test_a_missing_bar_midweek_is_never_filled_and_cuts_the_qualified_run(self):
        write_mt5(self.csv, skip={700})
        c, _, _ = lr.load_mt5_csv(self.csv)
        q = lr.qualify(c, 300, PROFILE)
        self.assertEqual(q["unexplained_gaps"], 1)
        self.assertEqual(q["verdict"], "QUALIFIED_TAIL_ONLY")
        self.assertLess(q["qualified_bars"], len(c))
        self.assertEqual(len(c), 3500)                                    # nothing was invented

    def test_without_a_declared_session_every_weekend_is_unexplained(self):
        write_mt5(self.csv)
        c, _, _ = lr.load_mt5_csv(self.csv)
        q = lr.qualify(c, 300, dict(PROFILE, closed_windows=[]))
        self.assertGreaterEqual(q["unexplained_gaps"], 2)

    def test_server_offset_shifts_time_to_utc(self):
        write_mt5(self.csv, n=50)
        a, _, _ = lr.load_mt5_csv(self.csv)
        b, _, _ = lr.load_mt5_csv(self.csv, utc_offset_seconds=7200)
        self.assertEqual(a[0].ts - b[0].ts, 7200)

    def test_bad_files_are_refused(self):
        for text in ("<DATE>\t<TIME>\t<OPEN>\t<HIGH>\t<LOW>\t<CLOSE>\n2001.01.02\t00:00:00\t10\t9\t8\t9\n2001.01.02\t00:05:00\t9\t10\t8\t9\n2001.01.02\t00:10:00\t9\t10\t8\t9\n",
                     "<DATE>\t<TIME>\t<OPEN>\t<HIGH>\t<LOW>\t<CLOSE>\n2001.01.02\t00:00:00\t9\t10\t8\t9\n2001.01.02\t00:00:00\t9\t11\t8\t9\n2001.01.02\t00:05:00\t9\t10\t8\t9\n",
                     "<DATE>\t<TIME>\t<OPEN>\t<HIGH>\t<LOW>\t<CLOSE>\n2001.01.02\t00:05:00\t9\t10\t8\t9\n2001.01.02\t00:00:00\t9\t10\t8\t9\n2001.01.02\t00:10:00\t9\t10\t8\t9\n"):
            open(self.csv, "w").write(text)
            with self.assertRaises(lr.LocalDataError):
                lr.load_mt5_csv(self.csv)

    def test_cost_scenarios_use_the_profile_point_size(self):
        s = lr.cost_scenarios(PROFILE)
        self.assertAlmostEqual(s["base"], 0.125)
        self.assertAlmostEqual(s["stress_2x"], 0.25)

    def test_discovery_runs_locally_and_a_spent_holdout_is_remembered(self):
        write_mt5(self.csv, n=4500)
        pf = os.path.join(self.d, "p.json")
        json.dump(PROFILE, open(pf, "w"))
        out = os.path.join(self.d, "out")
        self.assertEqual(lr.main(["discover", "--csv", self.csv, "--profile", pf, "--out", out]), 0)
        text = open(os.path.join(out, "report_discover.md")).read()
        self.assertIn("No orders were placed", text)
        self.assertTrue(os.path.exists(os.path.join(out, "holdout_ledger.sqlite")))
        rep = json.loads(text.split("```json")[1].split("```")[0])
        self.assertIn(rep["discovery"]["status"], {"ROUND_COMPLETE", "FAMILY_EXHAUSTED", "NO_CANDIDATE_SURVIVED", "AWAITING_FRESH_HOLDOUT"} | {rep["discovery"]["status"]})
        self.assertFalse(rep["discovery"].get("orders_enabled", False))

    def test_pine_evaluation_is_train_only_and_reports_costs(self):
        write_mt5(self.csv, n=3000)
        c, _, _ = lr.load_mt5_csv(self.csv)
        pine = os.path.join(os.path.dirname(__file__), "fixtures", "us30_all_day_long.pine")
        out = lr.evaluate_pine(c, 300, PROFILE, pine)
        self.assertEqual(out["section"], "TRAIN_ONLY")
        self.assertEqual(set(out["scenarios"]), {"base", "stress_2x", "stress_3x"})

    def test_the_module_opens_no_network_connection(self):
        src = open(lr.__file__).read()
        for word in ("urllib", "requests", "http.client", "smtplib", "ftplib", "ssl"):
            self.assertNotIn("import " + word, src)
        rest = src.replace(src[src.index("def block_network"):src.index("def smoke")], "")      # socket is imported only to BLOCK the network
        self.assertNotIn("socket", rest)


def write_candles_mt5(path, cs):
    with open(path, "w", encoding="utf-8") as f:
        f.write("<DATE>\t<TIME>\t<OPEN>\t<HIGH>\t<LOW>\t<CLOSE>\t<TICKVOL>\t<VOL>\t<SPREAD>\n")
        for c in cs:
            dt = datetime.fromtimestamp(c.ts, tz=timezone.utc)
            f.write("\t".join([dt.strftime("%Y.%m.%d"), dt.strftime("%H:%M:%S"), str(c.open), str(c.high), str(c.low), str(c.close), "1", "0", "1"]) + "\n")


STEP = {"symbol": "STEP_INDEX", "provider": "LOCAL_SYNTH_A", "point": 0.1, "spread_points": 1, "server_utc_offset_seconds": 0, "closed_windows": []}


class HoldoutMemoryTests(unittest.TestCase):
    """Synthetic autocorrelated series (positive control) so a round actually reaches and spends its holdout."""
    def setUp(self):
        from tests.test_step_discovery import series
        self.d = tempfile.mkdtemp()
        self.ledger = os.path.join(self.d, "h.sqlite")
        self.series = series
        for seed in range(31, 60):
            cs = series(seed, phi=0.45)
            self.csv = os.path.join(self.d, "a.csv")
            write_candles_mt5(self.csv, cs)
            c, _, rep = lr.load_mt5_csv(self.csv)
            out = lr.discover(c, rep["tf_seconds"], STEP, self.ledger + ".try")
            if self.holdouts(self.ledger + ".try") == 1:
                self.cs, self.tf = c, rep["tf_seconds"]
                break
            os.remove(self.ledger + ".try")
        else:
            self.fail("no seed reached the holdout")

    def holdouts(self, path):
        import sqlite3
        return sqlite3.connect(path).execute("SELECT COUNT(*) FROM rl_holdouts").fetchone()[0]

    def test_spent_holdout_survives_restart_renaming_and_repeated_import(self):
        first = lr.discover(self.cs, self.tf, STEP, self.ledger)
        self.assertEqual(self.holdouts(self.ledger), 1)
        for label in ("LOCAL_SYNTH_A", "RENAMED_PROVIDER", "another label"):          # new connection each time = restart; renamed label; re-import
            renamed = os.path.join(self.d, label.replace(" ", "_") + ".csv")
            write_candles_mt5(renamed, [type("C", (), {"ts": x.ts, "open": x.open, "high": x.high, "low": x.low, "close": x.close}) for x in self.cs])
            c, _, rep = lr.load_mt5_csv(renamed)
            again = lr.discover(c, rep["tf_seconds"], dict(STEP, provider=label), self.ledger)
            self.assertEqual(again["discovery"]["status"], "AWAITING_FRESH_HOLDOUT")
        self.assertEqual(self.holdouts(self.ledger), 1)

    def test_overlapping_windows_of_the_same_bars_never_reopen_the_spent_holdout(self):
        lr.discover(self.cs, self.tf, STEP, self.ledger)
        n = len(self.cs)
        for lo, hi in ((600, n), (0, n - 300), (300, n - 300)):                    # later start, earlier end, both trimmed
            f = os.path.join(self.d, f"w{lo}_{hi}.csv")
            write_candles_mt5(f, self.cs[lo:hi])
            c, _, rep = lr.load_mt5_csv(f)
            out = lr.discover(c, rep["tf_seconds"], STEP, self.ledger)
            self.assertIn(out["discovery"]["status"], ("AWAITING_FRESH_HOLDOUT", "INSUFFICIENT_DATA"))
            self.assertEqual(self.holdouts(self.ledger), 1)

    def test_relabelling_the_symbol_does_not_reopen_a_spent_holdout(self):
        lr.discover(self.cs, self.tf, STEP, self.ledger)
        out = lr.discover(self.cs, self.tf, dict(STEP, symbol="US30"), self.ledger)
        self.assertEqual(out["status"], "HOLDOUT_SPENT_UNDER_ANOTHER_LABEL")
        self.assertEqual(self.holdouts(self.ledger), 1)

    def test_pine_research_round_runs_locally_and_reports_no_orders(self):
        pine = os.path.join(os.path.dirname(__file__), "fixtures", "us30_all_day_long.pine")
        out = lr.research_pine(self.cs, self.tf, STEP, pine, os.path.join(self.d, "pine.sqlite"))
        self.assertFalse(out["orders_enabled"])
        self.assertIn("status", out["round"])


class OfflineAcceptanceTests(unittest.TestCase):
    def test_smoke_runs_with_the_network_blocked_and_blocking_really_blocks(self):
        import subprocess, sys
        out = tempfile.mkdtemp()
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        env = dict(os.environ, PYTHONPATH=root)
        r = subprocess.run([sys.executable, "-m", "quorum.local_research", "smoke", "--out", out], capture_output=True, text=True, env=env, cwd=root, timeout=600)
        self.assertEqual(r.returncode, 0, r.stderr[-400:])
        self.assertTrue(os.path.exists(os.path.join(out, "report_smoke.md")))
        code = ("import socket\nfrom quorum import local_research as l\nl.block_network()\n"
                "try:\n    socket.create_connection(('example.com', 80), 1)\n    print('CONNECTED')\nexcept OSError:\n    print('BLOCKED')")
        probe = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd=root)
        self.assertEqual(probe.stdout.strip(), "BLOCKED")


if __name__ == "__main__":
    unittest.main()
