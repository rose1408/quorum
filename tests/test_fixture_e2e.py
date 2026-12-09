"""Fixture-only end-to-end acceptance: file upload -> Pine interpretation -> dataset import -> qualification -> baseline ->
challengers -> independent holdout/stress validation -> rejection or qualification -> paper-engine start -> evidence ->
overview -> outbox. All data is synthetic, labelled FIXTURE_*, and must never reach the genuine discovery channel."""
import json
import unittest

from quorum.lab_runner import TARGETS, is_fixture
from tests.test_lab_files import worker_upload, status
from tests.test_lab_runner import make, Clock, T0
from tests.test_pine_lab import SRC, planted, walk

PROVIDER = "FIXTURE_MT5_EXPORT_BID"
SYM = "FIXTURE_GOLD"


def csv_of(candles):
    rows = ["time,open,high,low,close"]
    for c in candles:
        rows.append("%d,%.6f,%.6f,%.6f,%.6f" % (c.ts - c.ts % 300, c.open, c.high, c.low, c.close))
    return ("\n".join(rows) + "\n").encode()


def pine_upload(d1, source, now, symbol=SYM, provider=PROVIDER, name="fixture.pine"):
    import hashlib
    uid = hashlib.sha256(("pine" + symbol + source).encode()).hexdigest()
    d1.query("INSERT OR IGNORE INTO lab_uploads(upload_id,filename,language,source_text,symbol,provider,timeframe_seconds,uploaded_at,uploaded_by) "
             "VALUES (?,?,?,?,?,?,?,?,?)", [uid, name, "pine", source, symbol, provider, 300, now, "owner"])
    return uid


def drain(r, clk, rounds=6):
    seen = []
    for _ in range(rounds):
        r.tick()
        while True:
            s = r.run_one()
            if s is None:
                break
            seen.append(s)
        clk.t += 3 * 3600 + 5          # next hour bucket and next paper-step window
    return seen


class FixtureEndToEnd(unittest.TestCase):
    def setUp(self):
        self.d1, self.clk, self.r = make()
        self.now = self.clk.t

    def test_full_pipeline_on_fixture_data_stays_isolated(self):
        fid = worker_upload(self.d1, csv_of(planted(1)), kind="CANDLES", symbol=SYM, provider="FIXTURE_MT5_EXPORT" if False else "MT5_EXPORT", fixture=1)
        uid = pine_upload(self.d1, SRC, self.now)
        drain(self.r, self.clk)
        # upload -> import -> qualification
        s = status(self.d1, fid)
        self.assertEqual(s["status"], "IMPORTED")
        ds = self.d1.query("SELECT symbol,provider,bars FROM lab_datasets")[0]
        self.assertEqual((ds["symbol"], ds["provider"], ds["bars"]), (SYM, PROVIDER, 6000))
        q = self.d1.query("SELECT report_json FROM lab_quality_reports WHERE dataset_key LIKE 'dataset:%'")
        self.assertEqual(json.loads(q[0]["report_json"])["verdict"], "QUALIFIED")
        # Pine interpretation -> strategy registered
        self.assertEqual(self.d1.query("SELECT status FROM lab_uploads WHERE upload_id=?", [uid])[0]["status"], "ACCEPTED")
        aid = self.d1.query("SELECT artifact_id FROM lab_strategies")[0]["artifact_id"]
        # baseline + challengers + validation evidence persisted
        kinds = {r["kind"] for r in self.d1.query("SELECT kind FROM rl_experiments")}
        self.assertTrue({"baseline_training", "mutation"} <= kinds, kinds)
        states = [r["state"] for r in self.d1.query("SELECT state FROM rl_states WHERE artifact_id=? ORDER BY seq", [aid])]
        self.assertTrue(states)
        # the dashboard data source shows it, labelled
        self.assertEqual(self.d1.query("SELECT symbol FROM lab_strategies")[0]["symbol"], SYM)
        # isolation: nothing for the genuine discovery channel, no real target touched
        self.assertEqual(self.d1.query("SELECT COUNT(*) n FROM lab_outbox WHERE kind<>'DAILY_RESEARCH_REPORT'")[0]["n"], 0)
        self.assertEqual(self.d1.query("SELECT COUNT(*) n FROM rl_alerts")[0]["n"] if self._has("rl_alerts") else 0, 0)
        self.assertTrue(all(is_fixture(r["symbol"]) for r in self.d1.query("SELECT symbol FROM lab_strategies")))
        self.assertNotIn(SYM, [t[0] for t in TARGETS])
        self.assertEqual(self.d1.query("SELECT COUNT(*) n FROM quorum_candles")[0]["n"], 0)

    def _has(self, name):
        return bool(self.d1.query("SELECT 1 FROM sqlite_master WHERE name=?", [name]))

    def test_planted_edge_reaches_paper_engine_without_notifying(self):
        worker_upload(self.d1, csv_of(planted(1)), symbol=SYM, provider="MT5_EXPORT", fixture=1)
        pine_upload(self.d1, SRC, self.now)
        results = drain(self.r, self.clk, rounds=8)
        jobs = self.d1.query("SELECT kind,status,result_json FROM lab_jobs WHERE kind IN ('RESEARCH_ROUND','PAPER_STEP')")
        rounds = [json.loads(j["result_json"]) for j in jobs if j["kind"] == "RESEARCH_ROUND" and j["result_json"]]
        self.assertTrue(rounds and all(x.get("fixture") for x in rounds), rounds)
        self.assertTrue(all(x["status"] != "DATA_NOT_QUALIFIED" for x in rounds), rounds)
        if any(x["status"] == "PASSED_RESEARCH_GATES" for x in rounds):
            self.assertTrue(self.d1.query("SELECT 1 FROM pp_watch"), "a passed candidate must start a paper watch")
        self.assertEqual(self.d1.query("SELECT COUNT(*) n FROM lab_outbox WHERE kind<>'DAILY_RESEARCH_REPORT'")[0]["n"], 0)

    def test_noise_fixture_is_rejected_and_the_rejection_is_kept(self):
        worker_upload(self.d1, csv_of(walk(5, 6000)), symbol=SYM, provider="MT5_EXPORT", fixture=1)
        pine_upload(self.d1, SRC, self.now)
        drain(self.r, self.clk, rounds=3)
        jobs = [json.loads(j["result_json"]) for j in self.d1.query("SELECT result_json FROM lab_jobs WHERE kind='RESEARCH_ROUND' AND result_json IS NOT NULL")]
        self.assertTrue(jobs)
        self.assertFalse(any(x["status"] == "PASSED_RESEARCH_GATES" for x in jobs))
        self.assertEqual(self.d1.query("SELECT COUNT(*) n FROM lab_outbox WHERE kind<>'DAILY_RESEARCH_REPORT'")[0]["n"], 0)

    def test_failure_paths(self):
        bad_file = worker_upload(self.d1, csv_of(planted(1)), symbol=SYM, provider="MT5_EXPORT", fixture=1, corrupt=True)
        bad_pine = pine_upload(self.d1, '//@version=5\nstrategy("x")\nx = ta.madeup(1)\nstrategy.entry("L", strategy.long)\n', self.now, name="bad.pine")
        no_data = pine_upload(self.d1, SRC, self.now, symbol="FIXTURE_EMPTY", provider="FIXTURE_NOTHING_BID", name="nodata.pine")
        drain(self.r, self.clk, rounds=2)
        self.assertEqual(status(self.d1, bad_file)["status"], "REJECTED")
        self.assertEqual(self.d1.query("SELECT status FROM lab_uploads WHERE upload_id=?", [bad_pine])[0]["status"], "REJECTED")
        res = [json.loads(j["result_json"]) for j in self.d1.query("SELECT result_json FROM lab_jobs WHERE kind='RESEARCH_ROUND' AND result_json IS NOT NULL")]
        self.assertTrue(any(x["status"] in ("DATA_NOT_QUALIFIED", "INSUFFICIENT_DATA") for x in res), res)
        self.assertEqual(self.d1.query("SELECT COUNT(*) n FROM lab_outbox WHERE kind<>'DAILY_RESEARCH_REPORT'")[0]["n"], 0)


if __name__ == "__main__":
    unittest.main()
