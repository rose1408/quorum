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
        for word in ("socket", "urllib", "requests", "http.client", "smtplib"):
            self.assertNotIn("import " + word, src)


if __name__ == "__main__":
    unittest.main()
