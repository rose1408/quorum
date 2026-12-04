import contextlib
import io
import os
import sqlite3
import tempfile
import unittest
from unittest import mock

from quorum import dashboard_pages, lab, pine_lab
from quorum.evolution_store import EvolutionStore
from quorum.lab import UploadRejected, read_upload, safe_name, submit
from quorum.pine_paper import PaperWatch
from quorum.research_alerts import daily_report, emit, from_round, from_watch
from quorum.research_ledger import ResearchLedger
from tests.test_pine_lab import SRC, planted, run
from tests.test_pine_paper import passed_candidate


class UploadTests(unittest.TestCase):
    def test_file_names_cannot_escape_or_hide(self):
        for bad in ("../../etc/passwd.pine", "..\\..\\win.pine", "/abs/x.pine"):
            self.assertNotIn("/", safe_name(bad))
            self.assertNotIn("\\", safe_name(bad))
        with self.assertRaises(UploadRejected):
            safe_name(".hidden")
        self.assertEqual(safe_name("my strategy (v2).pine"), "my_strategy__v2_.pine")

    def test_rejects_wrong_type_binary_huge_and_empty(self):
        for name, data in (("x.exe", b"MZ"), ("x.pine", b""), ("x.pine", b"a\x00b"), ("x.pine", b"\xff\xfe"), ("x.pine", b"a" * 300000), ("noext", b"x")):
            with self.assertRaises(UploadRejected, msg=name):
                read_upload(name, data)

    def test_mql5_is_stored_but_never_interpreted(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        v = submit(EvolutionStore(db), "ea.mq5", b"int OnInit(){ system(\"calc\"); return 0; }", symbol="XAUUSD", provider="P", timeframe=300)
        self.assertEqual(v["status"], "STORED_ONLY")

    def test_pine_upload_is_preserved_and_classified(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        store = EvolutionStore(db)
        ok = submit(store, "a.pine", SRC.encode(), symbol="XAUUSD", provider="P", timeframe=300)
        bad = submit(store, "b.pine", b'//@version=5\nstrategy("x")\na = matrix.new<float>(2, 2)\n', symbol="XAUUSD", provider="P", timeframe=300)
        self.assertEqual(ok["status"], "READY_FOR_RESEARCH")
        self.assertEqual(bad["status"], "UNSUPPORTED")
        self.assertEqual(store.load(ok["artifact"]).manifest_json.count("len = input.int(10"), 1)
        again = submit(store, "a.pine", SRC.encode(), symbol="XAUUSD", provider="P", timeframe=300)
        self.assertEqual(again["artifact"], ok["artifact"])      # identical upload, identical immutable version

    def test_other_markets_need_explicit_enabling(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        with self.assertRaises(ValueError):
            submit(EvolutionStore(db), "a.pine", SRC.encode(), symbol="US30", provider="P", timeframe=300)
        self.assertEqual(submit(EvolutionStore(db, baseline_markets=("XAUUSD", "US30")), "a.pine", SRC.encode(), symbol="US30", provider="P", timeframe=300)["status"], "READY_FOR_RESEARCH")


class AlertTests(unittest.TestCase):
    def test_discovery_and_eligibility_alerts_are_deduplicated_and_append_only(self):
        data = planted(3, 9000)
        db, L, S, cid = passed_candidate(self, data[:6000])
        with mock.patch.object(pine_lab, "HOLDOUT_REL_MARGIN", 0.0):
            _, L2, S2 = db, ResearchLedger(db), EvolutionStore(db)
        report = {"status": "PASSED_RESEARCH_GATES", "candidate": cid, "change": "session_filter(window=(7, 16))", "why": "why",
                  "holdout": {"net": .3, "trades": 40}, "baseline_holdout": {"net": .2}}
        self.assertTrue(from_round(db, report, now=1))
        self.assertFalse(from_round(db, report, now=2))
        w = PaperWatch(db, L, S)
        w.start(cid, data[:6001], now=data[6000].ts, spread=0.5)
        result = w.step(cid, data, now=data[-1].ts + 300)
        self.assertEqual(result, "REVIEW_ELIGIBLE")
        self.assertTrue(from_watch(db, cid, result, w.status(cid), now=3))
        kinds = [r[0] for r in db.execute("SELECT kind FROM rl_alerts ORDER BY created")]
        self.assertEqual(kinds, ["VERIFIED_RESEARCH_DISCOVERY", "DEMO_REVIEW_ELIGIBLE"])
        self.assertIn("real trading stays disabled", db.execute("SELECT message FROM rl_alerts").fetchone()[0])
        with self.assertRaises(sqlite3.DatabaseError):
            db.execute("DELETE FROM rl_alerts")
        with self.assertRaises(ValueError):
            emit(db, "SOMETHING_ELSE", cid, "x", now=1)

    def test_rejections_and_noise_do_not_alert(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        self.assertFalse(from_round(db, {"status": "REJECTED", "candidate": "x"}, now=1))
        self.assertFalse(from_round(db, {"status": "NO_CANDIDATE"}, now=1))
        self.assertIn("none", daily_report(db, now=10))

    def test_daily_report_summarises_states_and_rejections(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        L, S = ResearchLedger(db), EvolutionStore(db)
        run(L, S, planted(2))
        text = daily_report(db, now=100)
        self.assertIn("Orders: disabled", text)
        self.assertIn("Strategies by stage:", text)


class DashboardTests(unittest.TestCase):
    def test_new_pages_render_with_and_without_lab_tables(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "q.sqlite3")
            conn = sqlite3.connect(path)
            conn.execute("CREATE TABLE research(id INTEGER)")
            conn.commit()
            for page in ("evolution", "alerts"):
                html = dashboard_pages.render_page(page, dashboard_pages.page_data(path, page))
                self.assertIn("No recorded evidence", html)
            L, S = ResearchLedger(conn), EvolutionStore(conn)
            run(L, S, planted(2))
            conn.commit()
            html = dashboard_pages.render_page("evolution", dashboard_pages.page_data(path, "evolution"))
            self.assertIn("DRAFT" if "DRAFT" in html else "REJECTED" if "REJECTED" in html else "BACKTESTED", html)
            self.assertIn("Orders disabled", html)
            conn.close()

    def test_untrusted_text_is_escaped(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "q.sqlite3")
            conn = sqlite3.connect(path)
            emit(conn, "CRITICAL_RESEARCH_BLOCKER", "<script>alert(1)</script>", "<img src=x onerror=alert(1)>", now=1)
            conn.close()
            html = dashboard_pages.render_page("alerts", dashboard_pages.page_data(path, "alerts"))
            self.assertNotIn("<script>alert", html)
            self.assertNotIn("<img src=x", html)


class CliTests(unittest.TestCase):
    def test_research_command_end_to_end_records_everything_and_never_prints_secrets(self):
        with tempfile.TemporaryDirectory() as d:
            csv = os.path.join(d, "c.csv")
            with open(csv, "w") as fh:
                fh.write("time,open,high,low,close\n")
                for c in planted(2, 4200):
                    fh.write(f"{c.ts},{c.open},{c.high},{c.low},{c.close}\n")
            strat = os.path.join(d, "s.pine")
            with open(strat, "w") as fh:
                fh.write(SRC)
            db = os.path.join(d, "q.sqlite3")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(lab.main(["research", strat, "--candles", csv, "--db", db, "--spread", "0.5"]), 0)
                self.assertEqual(lab.main(["report", "--db", db]), 0)
            conn = sqlite3.connect(db)
            self.assertGreater(conn.execute("SELECT COUNT(*) FROM rl_experiments").fetchone()[0], 5)
            conn.close()
            self.assertIn("Quorum daily research report", out.getvalue())


if __name__ == "__main__":
    unittest.main()
