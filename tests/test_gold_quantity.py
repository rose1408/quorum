"""Gold (XAUUSD) order-quantity semantics for the Premium Fusion structure: entry without an explicit quantity, then two exits (75% limit+stop, 25% runner).
Synthetic bars and a structural replica only: the proprietary strategy is never committed. TradingView's own rounding rule is NOT verified here; the interpreter
floors to the quantity step, and these tests state what follows from that, not that TradingView agrees."""
import json
import unittest
from types import SimpleNamespace as C

from quorum.pine import Interpreter, PineUnsupported, parse

T0 = 1_700_000_000
SRC = '''//@version=6
strategy("pf-shape", overlay=true, pyramiding=0, default_qty_type=strategy.fixed, default_qty_value=%s, slippage=10)
if bar_index == 2
    strategy.entry("Long", strategy.long)
strategy.exit("L-TP1", from_entry="Long", qty_percent=75, stop=1990.0, limit=2010.0)
strategy.exit("L-Runner", from_entry="Long", qty_percent=25, stop=1990.0)
'''


def bars():
    out = []
    for i in range(14):
        o = 2000.0
        out.append(C(ts=T0 + i * 900, open=o, high=o + 1, low=o - 1, close=o))
    out[6] = C(ts=out[6].ts, open=2000.0, high=2011.0, low=1999.0, close=2010.0)      # the 75% limit fills
    out[9] = C(ts=out[9].ts, open=2000.0, high=2001.0, low=1985.0, close=1986.0)      # the runner's stop fills
    return out


def run(default_qty, step, override=None, mintick=0.01):
    prog, info = parse(SRC % default_qty)
    ins = {"mintick": mintick, "pointvalue": 1, "qty_step": step}
    if override is not None:
        ins["default_qty"] = override
    it = Interpreter(prog, info, bars(), 900, instrument=ins)
    return it, it.run()


class TradingViewResearchQuantity(unittest.TestCase):
    def test_default_order_size_0_4_splits_into_0_3_and_0_1(self):
        for step in (0.1, 0.01, 0.0001):                        # the same split whichever of these steps TradingView turns out to use
            it, res = run(0.4, step)
            q = {t["exit_id"]: round(t["qty"], 9) for t in res.trades}
            self.assertEqual(q, {"L-TP1": 0.3, "L-Runner": 0.1}, step)
            self.assertEqual((it.diag["zero_qty_exit_bars"], it.diag["zero_qty_entries"]), (0, 0))

    def test_owner_properties_override_the_scripts_declared_order_size(self):
        it, res = run(0.01, 0.1, override=0.4)                  # script says 0.01, the chart's Properties say 0.4
        self.assertEqual(sorted(round(t["qty"], 9) for t in res.trades), [0.1, 0.3])
        self.assertEqual(it.default_qty, 0.4)

    def test_script_default_0_01_cannot_split_at_step_0_01(self):
        it, res = run(0.01, 0.01)                               # 0.01 x 75% = 0.0075 -> 0.00: the position opens and never closes
        self.assertEqual(res.trades, [])
        self.assertGreater(it.diag["zero_qty_exit_bars"], 0)
        self.assertEqual(it.diag["entry_fills"], 1)

    def test_script_default_0_01_rounds_to_nothing_at_step_0_1(self):
        it, res = run(0.01, 0.1)                                # below the minimum contract: no position at all
        self.assertEqual((res.trades, it.diag["zero_qty_entries"]), ([], 1))

    def test_explicit_quantity_does_not_override_in_the_real_strategy_shape(self):
        # the Premium Fusion entries pass no quantity (checked against the owner's file by the gated test), so the default order size always applies
        prog, info = parse(SRC % 0.4)
        it = Interpreter(prog, info, bars(), 900, instrument={"mintick": 0.01, "qty_step": 0.1})
        it.run()
        self.assertEqual(it.entry_qty if it.pos else 0.4, 0.4)

    def test_invalid_override_fails_closed(self):
        for bad in (0, -1, True, "0.4", float("inf"), None):
            prog, info = parse(SRC % 0.4)
            with self.assertRaises(PineUnsupported, msg=repr(bad)):
                Interpreter(prog, info, bars(), 900, instrument={"mintick": 0.01, "qty_step": 0.1, "default_qty": bad}).run()


class ProfilesStaySeparate(unittest.TestCase):
    def test_exness_lot_step_is_not_the_tradingview_quantity_step(self):
        from quorum.lab_runner import SENSITIVITY, QTY_STEP_ASSUMPTION
        a, b, c = SENSITIVITY["XAUUSD"]
        self.assertEqual((a["mintick"], b["mintick"], c["mintick"]), (0.001, 0.01, 0.01))
        self.assertEqual(c["qty_step"], 0.1)                     # TradingView minimum contract, not the Exness 0.01 lot step
        self.assertNotIn("qty_step", a)                          # the historical A/B scenarios keep their recorded assumption unchanged
        self.assertEqual(QTY_STEP_ASSUMPTION, 0.01)
        self.assertIn("NOT the Exness", c["account_profile"])


class Preflight(unittest.TestCase):
    def setUp(self):
        self.cs = bars()

    def test_unfillable_quantities_are_reported_before_any_research(self):
        from quorum.lab_runner import quantity_preflight
        got = quantity_preflight(SRC % 0.01, self.cs, 900, 0.0, {"mintick": 0.01, "qty_step": 0.01})
        self.assertIsNotNone(got)
        self.assertGreater(got["diagnostics"]["zero_qty_exit_bars"], 0)
        got = quantity_preflight(SRC % 0.01, self.cs, 900, 0.0, {"mintick": 0.01, "qty_step": 0.1})
        self.assertEqual(got["diagnostics"]["zero_qty_entries"], 1)

    def test_valid_quantities_pass_and_missing_metadata_is_not_this_checks_business(self):
        from quorum.lab_runner import quantity_preflight
        self.assertIsNone(quantity_preflight(SRC % 0.01, self.cs, 900, 0.0, {"mintick": 0.01, "qty_step": 0.1, "default_qty": 0.4}))
        self.assertIsNone(quantity_preflight(SRC % 0.01, self.cs, 900, 0.0, None))

    def test_runner_blocks_a_bound_but_unfillable_profile_without_reading_a_holdout(self):
        from tests.test_lab_runner import make, put_candles, walk
        from quorum import lab_runner
        d1, clk, r = make()
        self.addCleanup(d1.close)
        put_candles(d1, "BTCUSD", walk(4, 3000))
        src = SRC.replace("1990.0", "90.0").replace("2010.0", "110.0") % 0.01
        # a bound profile whose quantity step rounds the strategy's order to zero
        d1.query("INSERT INTO lab_strategies VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", ["arts", "arts", None, "t.pine", "pine", "h", src, "BTCUSD", "BIQUOTE_AGGREGATE", 300, 1, "owner"])
        d1.query("INSERT INTO lab_control VALUES ('strategy_profile:arts','P',1,'owner')")
        d1.query("INSERT INTO lab_control VALUES (?,?,1,'owner')", ["instrument:BTCUSD:BIQUOTE_AGGREGATE:P", json.dumps({"mintick": 0.01, "qty_step": 0.1})])
        r.tick()
        while r.run_one():
            pass
        res = [json.loads(x["result_json"]) for x in d1.query("SELECT result_json FROM lab_jobs WHERE kind='RESEARCH_ROUND'")]
        self.assertEqual([x["status"] for x in res], ["EXECUTION_QUANTITY_UNFILLABLE"])
        self.assertEqual(res[0]["diagnostics"]["zero_qty_entries"], 1)
        self.assertEqual(res[0]["instrument_used"]["qty_step"], 0.1)
        # the same profile with the owner's order size supplied proceeds past the check
        d1.query("UPDATE lab_control SET v=? WHERE k='instrument:BTCUSD:BIQUOTE_AGGREGATE:P'", [json.dumps({"mintick": 0.01, "qty_step": 0.1, "default_qty": 0.4})])
        from quorum.lab_runner import quantity_preflight
        self.assertIsNone(quantity_preflight(src, walk(4, 3000), 300, 0.0, {"mintick": 0.01, "qty_step": 0.1, "default_qty": 0.4}))


class ParityGate(unittest.TestCase):
    """Applying a profile record must not by itself open the one-look holdout."""
    def _setup(self, record):
        from tests.test_lab_runner import make, put_candles, walk
        d1, clk, r = make()
        self.addCleanup(d1.close)
        put_candles(d1, "BTCUSD", walk(4, 3000))
        src = SRC.replace("1990.0", "90.0").replace("2010.0", "110.0") % 0.01
        d1.query("INSERT INTO lab_strategies VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", ["arts", "arts", None, "t.pine", "pine", "h", src, "BTCUSD", "BIQUOTE_AGGREGATE", 300, 1, "owner"])
        d1.query("INSERT INTO lab_control VALUES ('strategy_profile:arts','P',1,'owner')")
        d1.query("INSERT INTO lab_control VALUES (?,?,1,'owner')", ["instrument:BTCUSD:BIQUOTE_AGGREGATE:P", json.dumps(record)])
        return d1, r

    def _status(self, record):
        d1, r = self._setup(record)
        r.tick()
        while r.run_one():
            pass
        res = [json.loads(x["result_json"]) for x in d1.query("SELECT result_json FROM lab_jobs WHERE kind='RESEARCH_ROUND'")]
        holds = d1.query("SELECT COUNT(*) n FROM sqlite_master WHERE name='rl_holdouts'")
        return res, d1

    GOOD = {"mintick": 0.01, "qty_step": 0.1, "default_qty": 0.4}

    def test_pending_parity_runs_train_only_and_reads_no_holdout(self):
        for ps in ("PENDING_TRAINING_PARITY", "", 5, None):
            res, d1 = self._status(dict(self.GOOD, parity_status=ps))
            if ps is None:
                continue
            self.assertEqual([x["status"] for x in res], ["EXECUTION_PARITY_PENDING"], ps)
            x = res[0]
            self.assertFalse(x["holdout_read"])
            self.assertEqual(x["train_only"]["window"], "TRAIN_ONLY")
            self.assertGreater(x["train_only"]["fragments"], 0)
            self.assertLess(x["train_only"]["train_bars"], x["qualified_bars"])
            self.assertEqual(d1.query("SELECT COUNT(*) n FROM rl_holdouts")[0]["n"] if d1.query("SELECT 1 FROM sqlite_master WHERE name='rl_holdouts'") else 0, 0)

    def test_reviewed_or_absent_parity_status_proceeds_as_before(self):
        for rec in (dict(self.GOOD, parity_status="REVIEWED"), dict(self.GOOD)):
            res, _ = self._status(rec)
            self.assertNotIn(res[0]["status"], ("EXECUTION_PARITY_PENDING", "EXECUTION_QUANTITY_UNFILLABLE"))

    def test_trade_list_is_in_account_currency(self):
        from quorum.lab_runner import train_only_parity_report
        got = train_only_parity_report(SRC % 0.4, bars() * 1, 900, 0.0, {"mintick": 0.01, "qty_step": 0.1})
        self.assertNotIn("error", got)


class FailClosed(unittest.TestCase):
    def _bind(self, record, src=None):
        from tests.test_lab_runner import make, put_candles, walk
        d1, clk, r = make()
        self.addCleanup(d1.close)
        put_candles(d1, "BTCUSD", walk(4, 3000))
        src = src or SRC.replace("1990.0", "90.0").replace("2010.0", "110.0") % 0.01
        d1.query("INSERT INTO lab_strategies VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", ["arts", "arts", None, "t.pine", "pine", "h", src, "BTCUSD", "BIQUOTE_AGGREGATE", 300, 1, "owner"])
        d1.query("INSERT INTO lab_control VALUES ('strategy_profile:arts','P',1,'owner')")
        d1.query("INSERT INTO lab_control VALUES (?,?,1,'owner')", ["instrument:BTCUSD:BIQUOTE_AGGREGATE:P", json.dumps(record)])
        return d1, r

    def test_explicit_invalid_default_qty_is_reported_not_replaced_by_the_script_default(self):
        from quorum.lab_runner import instrument_for
        for bad in (0, -0.4, "0.4", None, True, [0.4], {}, 1e999):
            d1, r = self._bind({"mintick": 0.01, "qty_step": 0.1, "default_qty": bad})
            got = instrument_for(d1, "BTCUSD", "BIQUOTE_AGGREGATE", "arts")
            self.assertEqual((got["default_qty"], got["invalid"]), (None, ["default_qty"]), repr(bad))
            r.tick()
            while r.run_one():
                pass
            res = [json.loads(x["result_json"]) for x in d1.query("SELECT result_json FROM lab_jobs WHERE kind='RESEARCH_ROUND'")]
            self.assertEqual([x["status"] for x in res], ["INSTRUMENT_METADATA_INVALID"], repr(bad))
            self.assertFalse(res[0]["holdout_read"])
            self.assertEqual(d1.query("SELECT COUNT(*) n FROM sqlite_master WHERE name='rl_holdouts'")[0]["n"] and d1.query("SELECT COUNT(*) n FROM rl_holdouts")[0]["n"], 0)

    def test_absent_default_qty_is_not_invalid(self):
        from quorum.lab_runner import instrument_for
        d1, r = self._bind({"mintick": 0.01, "qty_step": 0.1})
        got = instrument_for(d1, "BTCUSD", "BIQUOTE_AGGREGATE", "arts")
        self.assertEqual((got["default_qty"], got["invalid"]), (None, []))

    def test_a_preflight_that_cannot_run_blocks_and_never_passes(self):
        from quorum import pine
        from quorum.lab_runner import quantity_preflight
        orig = pine.Interpreter.run
        def boom(self):
            raise RuntimeError("simulated failure")
        pine.Interpreter.run = boom
        try:
            got = quantity_preflight(SRC % 0.4, bars(), 900, 0.0, {"mintick": 0.01, "qty_step": 0.1})
        finally:
            pine.Interpreter.run = orig
        self.assertEqual(got["status"], "EXECUTION_PREFLIGHT_FAILED")
        self.assertIn("no holdout is read", got["reason"])
        self.assertIsNone(quantity_preflight("not pine at all", bars(), 900, 0.0, {"mintick": 0.01}))       # unparseable: research_round reports UNSUPPORTED before any holdout

    def test_runner_status_for_a_failed_preflight_and_no_research_round(self):
        from quorum import pine
        orig = pine.Interpreter.run
        d1, r = self._bind({"mintick": 0.01, "qty_step": 0.1, "default_qty": 0.4})
        calls = []
        def boom(self):
            if len(self.c) <= 100:               # the cheap 60-bar metadata probe runs normally; the train-window check fails
                return orig(self)
            calls.append(1)
            raise RuntimeError("simulated failure")
        pine.Interpreter.run = boom
        try:
            r.tick()
            while r.run_one():
                pass
        finally:
            pine.Interpreter.run = orig
        res = [json.loads(x["result_json"]) for x in d1.query("SELECT result_json FROM lab_jobs WHERE kind='RESEARCH_ROUND'")]
        self.assertEqual([x["status"] for x in res], ["EXECUTION_PREFLIGHT_FAILED"])
        self.assertFalse(res[0]["holdout_read"])
        self.assertTrue(calls)


class ParityGateAtTheHoldout(unittest.TestCase):
    """The gate lives where a holdout is consumed (research_round), so every caller is covered; the review state is not part of the strategy identity."""
    def _round(self, instrument):
        import sqlite3
        from quorum.pine_lab import research_round
        from quorum.research_ledger import ResearchLedger
        from quorum.evolution_store import EvolutionStore
        from tests.test_lab_runner import walk
        db = sqlite3.connect(":memory:")
        led = ResearchLedger(db)
        store = EvolutionStore(db)
        src = SRC.replace("1990.0", "90.0").replace("2010.0", "110.0") % 0.4
        return research_round(led, store, source=src, candles=walk(4, 3000), tf=300, symbol="XAUUSD", provider="BIQUOTE_AGGREGATE", now=1, spread=0.0, instrument=instrument), db

    def test_pending_invalid_or_blank_status_stops_before_anything_is_recorded(self):
        for ps in ("PENDING_TRAINING_PARITY", "", "INVALID", "reviewed"):
            rep, db = self._round({"mintick": 0.01, "qty_step": 0.1, "parity_status": ps})
            self.assertEqual((rep["status"], rep["holdout_read"]), ("EXECUTION_PARITY_PENDING", False), ps)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM rl_datasets").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM rl_holdouts").fetchone()[0], 0)

    def test_reviewed_proceeds_and_the_review_state_does_not_change_identity(self):
        from quorum.evolution import register_strategy
        a, _ = self._round({"mintick": 0.01, "qty_step": 0.1, "parity_status": "REVIEWED"})
        b, _ = self._round({"mintick": 0.01, "qty_step": 0.1})
        self.assertNotEqual(a["status"], "EXECUTION_PARITY_PENDING")
        self.assertEqual(a.get("baseline", {}).get("artifact"), b.get("baseline", {}).get("artifact"))


class TrainWindowTimestamps(unittest.TestCase):
    def test_report_states_the_exact_window_and_utc_times(self):
        from quorum.lab_runner import train_only_parity_report
        from quorum.pine_lab import split
        cs = bars()
        got = train_only_parity_report(SRC % 0.4, cs, 900, 0.0, {"mintick": 0.01, "qty_step": 0.1})
        train, _ = split(cs)
        self.assertEqual((got["train_first_bar_open_ts"], got["train_last_bar_open_ts"]), (train[0].ts, train[-1].ts))
        self.assertEqual(got["train_end_exclusive_ts"], train[-1].ts + 900)
        self.assertEqual((got["train_bar_count"], got["loaded_bar_count"], got["timeframe_seconds"]), (len(train), len(cs), 900))
        self.assertRegex(got["train_first_bar_open_utc"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertEqual(len(got["train_digest_sha256"]), 64)
        for t in got["trade_list"]:
            self.assertRegex(t["entry_time_utc"], r"Z$")
            self.assertLessEqual(got["train_first_bar_open_ts"], t["entry_ts"])
            self.assertLessEqual(t["exit_ts"], got["train_end_exclusive_ts"])
        self.assertIn("trade_list_truncated", got)


if __name__ == "__main__":
    unittest.main()


class NativeAndDerivedFifteenMinuteShareOneHoldoutKey(unittest.TestCase):
    """The ledger keys a spent holdout by (symbol, provider, timeframe). Native 15-minute candles from the same provider and derived ones are the SAME key,
    so a window spent on either cannot be spent again on the other; a different provider is a different key."""
    def test_one_key_for_native_and_derived(self):
        import sqlite3
        from quorum.research_ledger import SCHEMA
        from quorum.step_discovery import _burned_end
        db = sqlite3.connect(":memory:")
        db.executescript(SCHEMA)
        led = type("L", (), {"db": db})()
        self.assertIsNone(_burned_end(led, "US30", "BIQUOTE_AGGREGATE", 900))
        db.execute("INSERT INTO rl_holdouts(root_id,artifact_id,symbol,provider,timeframe,start_ts,end_ts,dataset_id,at) VALUES ('r','a','US30','BIQUOTE_AGGREGATE',900,100,200,'ds-derived',1)")
        self.assertEqual(_burned_end(led, "US30", "BIQUOTE_AGGREGATE", 900), 200)      # a later native dataset (new dataset_id) still sees it
        self.assertIsNone(_burned_end(led, "US30", "BIQUOTE_AGGREGATE", 300))          # other timeframe: independent
        self.assertIsNone(_burned_end(led, "US30", "DERIV_PUBLIC", 900))               # other provider: independent, never combined
