"""Autonomous research runner for GitHub Actions (stdlib only; D1 is the single source of truth).

Design rules
- Priority: candle collection and monitoring live in the collectors; this runner only does background research, and
  stops (cleanly) when its D1 daily row budget is reached.
- No busy polling: when no job is runnable it sleeps IDLE_SLEEP seconds; scheduling ticks enqueue at most a handful
  of idempotent jobs per hour bucket.
- Every job write is fenced (see lab_jobs.FencedConnection): an expired/superseded worker cannot overwrite newer results.
- Jobs carry parameters only. Uploaded strategy text is data, parsed by quorum.pine (never executed).
- Real trading and order execution do not exist in this code path.
"""
from __future__ import annotations
import json
import time
from types import SimpleNamespace

from .d1 import D1Connection, D1Error, D1QuotaError
from .data_qualification import assess, qualified_candles, EVIDENCE_SCHEMA
from .runner_profile import RunnerProfile, CACHE_STATS, SCHEMA as PROFILE_SCHEMA
from .lab_jobs import JobQueue, FencedConnection, StaleFence, LEASE_SECONDS

MAX_CANDLES = 60000          # bounded read per job (~7 months of M5)
JOB_TIME_LIMIT = 600         # seconds a single job may run before it is abandoned (lease then expires)
IDLE_SLEEP = 120
MIN_IDLE, MAX_IDLE = 30, 600           # RUNNER_IDLE_SECONDS is clamped; 600 keeps the 900-second heartbeat health rule satisfied
BACKOFF_QUOTA = (600, 1200, 2400, 3600)     # seconds; capped, and shortened to land just after the UTC-midnight quota reset
BACKOFF_ERROR = (30, 60, 120, 300, 900)      # transient D1/API failures; capped
HEARTBEAT_EVERY = 300                        # a heartbeat write is skipped unless the status changed or this many seconds passed
TARGETS = (("XAUUSD", "BIQUOTE_AGGREGATE", 300), ("US30", "BIQUOTE_AGGREGATE", 300), ("BTCUSD", "BIQUOTE_AGGREGATE", 300),
           ("XAUUSD", "BIQUOTE_AGGREGATE", 900), ("US30", "BIQUOTE_AGGREGATE", 900), ("BTCUSD", "BIQUOTE_AGGREGATE", 900),
           ("STEP_INDEX", "DERIV_PUBLIC", 300), ("STEP_INDEX", "DERIV_PUBLIC", 900),
           ("STEP_INDEX", "DERIV_CTRADER_DEMO", 300))      # live native cTrader stream: assessed on its own key, never merged with DERIV_PUBLIC
# Derived (no provider-native bars stored): re-assessed every 6 hours (US30 and BTCUSD M15: every 12) instead of hourly (bounded D1 reads). US30 and BTCUSD M15 are built only from complete
# stored M5 bars (nothing interpolated), so their clean history can never be longer than the M5 chart's; they are assessed so that readiness is known and
# reassessed as bars arrive, and become provider-native streams automatically if a 15-minute collector is ever enabled for them.
SLOW_TARGETS = {("STEP_INDEX", "DERIV_PUBLIC", 900): 6, ("US30", "BIQUOTE_AGGREGATE", 900): 12, ("BTCUSD", "BIQUOTE_AGGREGATE", 900): 12}      # hours between assessments
DERIVED_DEFER = {("US30", "BIQUOTE_AGGREGATE", 900), ("BTCUSD", "BIQUOTE_AGGREGATE", 900)}    # derived-only 15-minute charts that may skip a full assessment (see _derived_m15_deferral)
GAP_CLASSES = {"UNEXPLAINED_MISSING", "PROVIDER_HAS_NO_DATA"}      # the only unresolved defect kinds the deferral argument covers
DEFER_MAX_SECONDS = 7 * 86400                                      # a full assessment is never postponed longer than this
M5_FRESH_SECONDS = 3 * 3600                                         # the 5-minute report a deferral relies on must be at most this old
BASELINE_MARKETS = ("XAUUSD", "US30", "BTCUSD", "STEP_INDEX")
BASE_TF = 300

STRATEGY_SCHEMA = [
    """CREATE TABLE IF NOT EXISTS lab_strategies(
        artifact_id TEXT PRIMARY KEY, root_id TEXT NOT NULL, parent_id TEXT, filename TEXT NOT NULL, language TEXT NOT NULL,
        source_sha256 TEXT NOT NULL, source_text TEXT NOT NULL, symbol TEXT NOT NULL, provider TEXT NOT NULL,
        timeframe_seconds INTEGER NOT NULL, uploaded_at INTEGER NOT NULL, uploaded_by TEXT NOT NULL)""",
    "CREATE TRIGGER IF NOT EXISTS lab_strategies_no_update BEFORE UPDATE ON lab_strategies BEGIN SELECT RAISE(ABORT,'uploaded strategies are immutable'); END",
    "CREATE TRIGGER IF NOT EXISTS lab_strategies_no_delete BEFORE DELETE ON lab_strategies BEGIN SELECT RAISE(ABORT,'uploaded strategies are immutable'); END",
    """CREATE TABLE IF NOT EXISTS lab_quality_reports(
        dataset_key TEXT NOT NULL, bucket INTEGER NOT NULL, report_json TEXT NOT NULL, created_at INTEGER NOT NULL,
        PRIMARY KEY(dataset_key, bucket))""",
]


def shared_schema():
    """Tables shared with the Worker live in cloud/lab-schema.sql (one definition, applied by both)."""
    from pathlib import Path
    from .d1 import split_script
    text = (Path(__file__).resolve().parent.parent / "cloud" / "lab-schema.sql").read_text(encoding="utf-8")
    return split_script("\n".join(l for l in text.splitlines() if not l.lstrip().startswith("--")))


# Assumed round-trip costs in price units (documented assumptions, not broker quotes): gold USD/oz, US30 points, BTC USD.
NATIVE_PROVIDER = "CTRADER_DERIV_DEMO_NATIVE"      # owner-imported native cTrader bars: a separate provider, never mixed with DERIV_PUBLIC
DISCOVERY_MARKETS = (("XAUUSD", "BIQUOTE_AGGREGATE"), ("US30", "BIQUOTE_AGGREGATE"), ("BTCUSD", "BIQUOTE_AGGREGATE"), ("STEP_INDEX", "DERIV_PUBLIC"))   # the four active markets
SPREAD = {"XAUUSD": 0.40, "US30": 3.0, "BTCUSD": 25.0}
# Step Index is a synthetic Deriv instrument whose real execution cost has not been verified. No value is guessed: research and
# paper testing for it wait (EXECUTION_COST_UNVERIFIED) until a verified round-trip cost is recorded in lab_control as 'cost:STEP_INDEX'.
COST_REQUIRED = {"STEP_INDEX"}


def alerts_allowed(backend, symbol, artifact_id=None):
    """Discovery and demo-eligibility alerts need verified execution assumptions. A COST_REQUIRED market stays silent while any
    account-specific verification is outstanding (see quorum/step_index_spec.py); it still appears in the daily report."""
    if symbol not in COST_REQUIRED:
        return True
    from .step_index_spec import execution_status_for
    return bool(artifact_id) and execution_status_for(backend, artifact_id)["verified"]      # no candidate, no provider/account scope: closed


def spread_for(backend, symbol):
    """(spread, verified). Known markets use the documented assumptions above; a COST_REQUIRED market needs a recorded owner value."""
    if symbol in SPREAD:
        return SPREAD[symbol], True
    if symbol in COST_REQUIRED:
        try:
            r = backend.query("SELECT v FROM lab_control WHERE k=?", ["cost:" + symbol])
            v = float(r[0]["v"]) if r else None
        except Exception:
            v = None
        return (v, True) if v is not None and v > 0 else (None, False)
    return 0.0, True
def instrument_for(backend, symbol, provider=None, artifact_id=None):
    """Owner-supplied instrument metadata, scoped to provider + instrument + account profile (never global).
    The strategy is bound to a profile by lab_control key 'strategy_profile:<artifact_id>' (the profile id string); the metadata lives at
    'instrument:<SYMBOL>:<PROVIDER>:<PROFILE>' as JSON {"mintick": x, "provenance": ..., "verification_status": ...}. The legacy global key 'instrument:<SYMBOL>'
    is deliberately ignored: one symbol's tick size is never assumed for another provider or account. None when anything is absent or invalid."""
    try:
        if not provider or not artifact_id:
            return None
        pr = backend.query("SELECT v FROM lab_control WHERE k=?", ["strategy_profile:" + artifact_id])
        profile = pr[0]["v"].strip() if pr else ""
        if not profile or ":" in profile:
            return None
        r = backend.query("SELECT v FROM lab_control WHERE k=?", [f"instrument:{symbol}:{provider}:{profile}"])
        d = json.loads(r[0]["v"]) if r else None
    except Exception:
        return None
    if not isinstance(d, dict) or not isinstance(d.get("mintick"), (int, float)) or isinstance(d.get("mintick"), bool) or not d["mintick"] > 0:
        return None
    qs = d.get("qty_step")
    qty = float(qs) if isinstance(qs, (int, float)) and not isinstance(qs, bool) and qs > 0 else None
    dq, invalid = d.get("default_qty"), []
    if "default_qty" in d:
        # an explicitly supplied order size that is not a positive finite number must never fall back to the script's own default: the record is reported invalid
        if isinstance(dq, (int, float)) and not isinstance(dq, bool) and 0 < dq < float("inf"):
            dq = float(dq)
        else:
            dq, invalid = None, ["default_qty"]
    else:
        dq = None
    ps = (str(d["parity_status"])[:40] if isinstance(d["parity_status"], str) and d["parity_status"] else "INVALID") if "parity_status" in d else None
    return {"mintick": float(d["mintick"]), "qty_step": qty, "default_qty": dq, "invalid": invalid, "parity_status": ps, "provider": provider, "instrument": symbol, "account_profile": profile,
            "provenance": str(d.get("provenance", "owner-supplied, provenance not stated"))[:200], "verification_status": str(d.get("verification_status", "UNVERIFIED"))[:40]}


# Labelled research SENSITIVITY scenarios for a strategy whose tick size is not yet verified. They are assumptions chosen by the owner, never broker specifications,
# and they are evaluated on the TRAIN window only: no holdout is read, so the holdout cannot be used to pick the more favourable cost assumption.
# the strategy's partial exits also need a quantity step. 0.01 is the volume step observed on the Exness Standard XAUUSDm account; it is used here for BOTH scenarios as a labelled assumption
QTY_STEP_ASSUMPTION = 0.01
SENSITIVITY = {"XAUUSD": ({"label": "SCENARIO_A", "mintick": 0.001, "matches_verified_profile": "XAUUSDm@Exness-MT5Real28/Standard (owner-observed tick size 0.001); NOT assigned to this strategy, to Exness Pro, BIQUOTE or Deriv"},
                         {"label": "SCENARIO_B", "mintick": 0.01, "matches_verified_profile": None},
                         # owner-supplied TradingView DERIV:XAUUSD M15 Properties (2026-12-22 Pine diagnostic): tick 0.01, minimum contract 0.1, default order size 0.4.
                         # Not an Exness profile: Exness lots are never substituted for TradingView quantity. TradingView's rounding rule is still unverified, so this stays a train-only scenario.
                         {"label": "SCENARIO_C_TV_RESEARCH_Q04", "mintick": 0.01, "default_qty": 0.4, "qty_step": 0.1, "matches_verified_profile": None,
                          "account_profile": "TradingView-DERIV/research (owner-reported); NOT the Exness Standard profile",
                          "provenance": "owner TradingView Pine diagnostic 2026-12-22: mintick 0.01, mincontract 0.1, default order size 0.4; quantity rounding rule not yet verified"})}


def sensitivity_train_only(parsed, candles, tf, spread, symbol, provider):
    from .pine import Interpreter
    from .pine_lab import split, jsonable, metrics
    train, _hold_never_read = split(candles)
    out = []
    for sc in SENSITIVITY.get(symbol, ()):
        step = sc.get("qty_step", QTY_STEP_ASSUMPTION)
        row = {"scenario": sc["label"], "mintick": sc["mintick"], "qty_step_assumption": step, **({"default_qty_override": sc["default_qty"]} if "default_qty" in sc else {}), "matches_verified_profile": sc.get("matches_verified_profile"), "provider": provider, "instrument": symbol,
               "account_profile": sc.get("account_profile", "unspecified: the strategy is named 'Exness Pro Research'; the observed Exness XAUUSDm Standard profile is NOT assumed to be it"),
               "provenance": sc.get("provenance", "owner-directed sensitivity scenario, 2026-12-11"), "verification_status": "UNVERIFIED_ASSUMPTION", "execution_eligible": False,
               "window": "TRAIN_ONLY", "train_bars": len(train)}
        try:
            it = Interpreter(parsed[0], parsed[1], train, tf, spread=spread, instrument={"mintick": sc["mintick"], "qty_step": step, **({"default_qty": sc["default_qty"]} if "default_qty" in sc else {})})
            res = it.run()
            row["slippage_price_units"] = getattr(it, "slip", None)
            row["metrics"] = jsonable(metrics(res.trades))
            row["interpreter_diagnostics"] = dict(it.diag, bars=res.bars)   # entry calls vs fills: separates 'conditions never true' from 'orders not filled'
        except Exception as exc:       # a scenario that cannot run is reported, never skipped silently
            row["error"] = f"{type(exc).__name__}: {str(exc)[:160]}"
        out.append(row)
    return out


def quantity_preflight(source, candles, tf, spread, instrument):
    """Train-window check that the supplied order size and quantity step let the strategy open and close positions. A position that can open but never
    close (partial-exit fragments round to zero) or an order size that rounds to zero would make every candidate look dead and spend its holdout on a
    configuration error. Returns None when fine, else a reason dict. Reads no holdout. FAIL CLOSED: if the check itself cannot run, that is a block, never a pass.
    The one exception is a script that does not parse: research_round reports that as UNSUPPORTED before it registers anything or touches a holdout."""
    if not instrument:
        return None
    from .pine import Interpreter, parse as _parse, PineError as _PineError
    from .pine_lab import split
    try:
        parsed = _parse(source)
    except _PineError:
        return None
    try:
        train, _never_read = split(candles)
        it = Interpreter(parsed[0], parsed[1], train, tf, spread=spread, instrument=instrument)
        it.run()
    except Exception as exc:
        return {"status": "EXECUTION_PREFLIGHT_FAILED", "reason": f"the quantity check could not run ({type(exc).__name__}: {str(exc)[:120]}); the round is not started and no holdout is read",
                "diagnostics": {}, "instrument_used": {k: instrument.get(k) for k in ("mintick", "qty_step", "default_qty")}}
    d = it.diag
    if d.get("zero_qty_entries", 0) or d.get("zero_qty_exit_bars", 0):
        return {"reason": "the order size or quantity step makes this strategy's entries or partial exits round to zero, so it cannot trade as written",
                "diagnostics": {k: d.get(k, 0) for k in ("entry_calls", "entry_fills", "zero_qty_entries", "zero_qty_exit_bars")},
                "instrument_used": {k: instrument.get(k) for k in ("mintick", "qty_step", "default_qty")}}
    return None


PARITY_FRAGMENT_CAP = 100


def _utc(ts):
    import datetime
    return None if ts is None else datetime.datetime.fromtimestamp(int(ts), datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def train_only_parity_report(source, candles, tf, spread, instrument):
    """Training-window execution record for comparison with a TradingView trade list. Reads no holdout. pnl_account_currency is the interpreter's
    per-unit pnl times the entry quantity, which equals price move x quantity x point value of 1 (USD for XAUUSD at point value 1)."""
    from .pine import Interpreter, parse as _parse
    from .pine_lab import split, jsonable, metrics
    train, _never_read = split(candles)
    try:
        parsed = _parse(source)
        it = Interpreter(parsed[0], parsed[1], train, tf, spread=spread, instrument=instrument)
        res = it.run()
    except Exception as exc:
        return {"window": "TRAIN_ONLY", "error": f"{type(exc).__name__}: {str(exc)[:160]}"}
    import hashlib
    first, last = (train[0].ts, train[-1].ts) if train else (None, None)
    win = {"train_first_bar_open_ts": first, "train_last_bar_open_ts": last, "train_end_exclusive_ts": (last + tf) if last is not None else None,
           "train_first_bar_open_utc": _utc(first), "train_last_bar_open_utc": _utc(last), "timeframe_seconds": tf,
           "loaded_window_first_ts": candles[0].ts if candles else None, "loaded_window_last_ts": candles[-1].ts if candles else None,
           "train_bar_count": len(train), "loaded_bar_count": len(candles),
           "train_digest_sha256": hashlib.sha256("|".join(f"{c.ts},{c.open},{c.high},{c.low},{c.close}" for c in train).encode()).hexdigest()}
    frags = [{"entry_ts": t["entry_ts"], "side": t["side"], "entry_price": t["entry_price"], "exit_ts": t["exit_ts"], "exit_price": t["exit_price"],
              "entry_time_utc": _utc(t["entry_ts"]), "exit_time_utc": _utc(t["exit_ts"]), "exit_id": t.get("exit_id"), "reason": t["reason"], "qty": round(t["qty"], 6), "entry_qty": round(t["entry_qty"], 6),
              "pnl_account_currency": round(t["pnl"] * t["entry_qty"], 4)} for t in res.trades[:PARITY_FRAGMENT_CAP]]
    return {"window": "TRAIN_ONLY", **win, "train_bars": len(train), "trade_list_truncated": len(res.trades) > len(frags), "metrics": jsonable(metrics(res.trades)), "interpreter_diagnostics": dict(it.diag, bars=res.bars),
            "fragments": len(res.trades), "fragments_listed": len(frags), "trade_list": frags, "open_position_at_end": bool(res.open_position),
            "execution_assumptions": {"slippage_price_units": getattr(it, "slip", None), "fills": "market orders at the next bar open, adverse slippage; limits fill at their price; stops slip adversely",
                                      "quantity_step": instrument.get("qty_step"), "default_qty": instrument.get("default_qty"), "step_status": "documented training-only research assumption; TradingView rounding rule not verified"}}


SESSION_MARKETS = {"XAUUSD": "NY17-v1", "US30": "NY17-v1"}   # BTCUSD trades 24/7
PAPER_STEP_SECONDS = 4 * 3600   # re-evaluation cadence per watch (each step reads the watch's candle window)
PAPER_WINDOW_BARS = 30000


CANDLE_FULL_RELOAD_SECONDS = 6 * 3600
CANDLE_TAIL_OVERLAP = 24     # an incremental cache is always rebuilt from scratch at least this often


def _read_candles(d1, sql, args):
    return [SimpleNamespace(ts=r["epoch"], open=r["open"], high=r["high"], low=r["low"], close=r["close"]) for r in d1.query(sql, args)]


def load_candles(d1, symbol, provider, tf, limit=MAX_CANDLES, clock=time.time):
    """Latest `limit` stored bars of a stream, oldest first.

    Stored bars are immutable (INSERT OR IGNORE; nothing updates or deletes them), so once a process has loaded a stream it only needs the bars
    newer than the last one it holds. The cache lives on the backend object (one runner process), is rebuilt in full every
    CANDLE_FULL_RELOAD_SECONDS (so a later historical repair is picked up within that bound; until then a repaired gap simply still
    shows as a gap, never as clean data) and is never shared between backends. The result is identical to a full read at the same moment
    unless a historical bar was inserted after the cache was built."""
    cache = d1.__dict__.setdefault("_candle_cache", {})
    key, now = (symbol, provider, tf, limit), clock()
    hit = cache.get(key)
    if hit and hit["rows"] and now - hit["built"] < CANDLE_FULL_RELOAD_SECONDS:
        CACHE_STATS["hits"] += 1
        # Re-read a small overlap at the tail so a late-arriving or revised recent bar replaces the cached copy (by timestamp, no duplicates).
        keep = hit["rows"][:-CANDLE_TAIL_OVERLAP] if len(hit["rows"]) > CANDLE_TAIL_OVERLAP else []
        since = hit["rows"][len(keep)].ts
        new = _read_candles(d1, "SELECT epoch,open,high,low,close FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=? AND epoch>=? "
                                "ORDER BY epoch LIMIT ?", [symbol, provider, tf, since, limit])
        merged = {c.ts: c for c in keep}
        merged.update({c.ts: c for c in new})
        hit["rows"] = [merged[t] for t in sorted(merged)][-limit:]
        return list(hit["rows"])
    CACHE_STATS["misses"] += 1
    rows = _read_candles(
        d1, "SELECT epoch,open,high,low,close FROM (SELECT epoch,open,high,low,close FROM quorum_candles "
            "WHERE symbol=? AND provider=? AND timeframe_seconds=? ORDER BY epoch DESC LIMIT ?) ORDER BY epoch", [symbol, provider, tf, limit])
    cache[key] = {"rows": rows, "built": now}
    return list(rows)


def _quality_context(backend, symbol, provider, tf, now):
    """Evidence, repair attempts and collection errors for a stream. Missing tables mean 'no evidence', never 'assume fine'."""
    def rows(sql, args):
        try:
            return backend.query(sql, args)
        except Exception:
            return []
    evidence = rows("SELECT * FROM lab_calendar_evidence WHERE symbol=? AND provider=?", [symbol, provider])
    repairs = rows("SELECT from_epoch,end_epoch,status FROM quorum_v12_repairs WHERE symbol=? AND provider=? AND timeframe_seconds=?",
                   [symbol, provider, tf])
    events = rows("SELECT event_type,component,created_at FROM quorum_system_events WHERE event_type='COLLECTION_ERROR' "
                  "AND component LIKE ? AND created_at>?", [symbol + ":%", now - 45 * 86400])
    return evidence, repairs, events


def is_fixture(symbol):
    """Fixture data (uploaded test files) is labelled FIXTURE_* end to end and never reaches the genuine discovery channel."""
    return str(symbol).startswith("FIXTURE_")


def load_fixture_candles(backend, symbol, provider, tf):
    from .data_import import DatasetStore
    store = DatasetStore(backend)          # creates the tables when no dataset has ever been imported
    row = backend.query("SELECT dataset_id FROM lab_datasets WHERE symbol=? AND provider=? AND timeframe_seconds=? ORDER BY imported_at DESC LIMIT 1",
                        [symbol, provider, tf])
    return store.load(row[0]["dataset_id"])[0] if row else []


def load_genuine_dataset(backend, symbol, provider, tf, limit=MAX_CANDLES, errors=None):
    """Latest complete imported dataset (owner CSV or tick import) for a stream that has no collector candles.

    This only supplies candles. It grants nothing: the result still goes through assess() with the provider's calendar
    assignment, evidence and repairs, so an unregistered provider with gaps stays NOT_QUALIFIED/TAIL_ONLY. Datasets are
    immutable and integrity-checked on load; a missing table or failed check means no data (fail closed). When `errors` (a list)
    is given, the reason a dataset could not be loaded is appended to it, so a failed load is never silent."""
    try:
        row = backend.query("SELECT dataset_id FROM lab_datasets WHERE symbol=? AND provider=? AND timeframe_seconds=? "
                            "ORDER BY imported_at DESC LIMIT 1", [symbol, provider, tf])
        if not row:
            return [], None
        from .data_import import DatasetStore
        candles, _meta = DatasetStore(backend).load(row[0]["dataset_id"])
    except Exception as exc:
        if errors is not None:
            errors.append(f"{type(exc).__name__}: {str(exc)[:160]}")
        return [], None
    return candles[-limit:], row[0]["dataset_id"]


def qualify(backend, symbol, provider, tf, now, limit=MAX_CANDLES):
    """Load a stream and classify it. Returns (all candles, report). Strategy work must use qualified_candles(candles, report)."""
    if is_fixture(symbol):
        candles = load_fixture_candles(backend, symbol, provider, tf)
        return candles, assess(candles, symbol, provider, tf, now)
    candles = load_candles(backend, symbol, provider, tf, limit=limit)
    dataset_id, derived, load_errors = None, None, []
    if not candles and tf > BASE_TF and tf % BASE_TF == 0:
        # no provider candles at this timeframe: derive from the stored M5 bars (all constituents required, nothing interpolated)
        from .aggregate import aggregate
        base = load_candles(backend, symbol, provider, BASE_TF, limit=limit * (tf // BASE_TF))
        candles, derived = aggregate(base, BASE_TF, tf)
        candles = candles[-limit:]
    if not candles and derived is None:
        load_errors = []
        candles, dataset_id = load_genuine_dataset(backend, symbol, provider, tf, limit, load_errors)
    evidence, repairs, events = _quality_context(backend, symbol, provider, tf, now)
    report = assess(candles, symbol, provider, tf, now, evidence, repairs, events)
    if not candles and load_errors:
        report["dataset_load_error"] = load_errors[0]
    if dataset_id:
        report["dataset_id"] = dataset_id      # traceability: which immutable import was assessed
    if derived is not None:
        report["derived_from"] = {k: derived[k] for k in ("method", "source_bars", "incomplete_buckets", "digest", "interpolated")}
    return candles, report


class Runner:
    def __init__(self, backend, owner, clock=time.time, sleep=time.sleep, handlers=None):
        self.backend, self.owner, self.clock, self.sleep = backend, owner, (lambda: int(clock())), sleep
        self.queue = JobQueue(backend)
        self.profile = RunnerProfile()
        from .step_index_spec import SCHEMA as SPEC_SCHEMA
        for sql in STRATEGY_SCHEMA + shared_schema() + EVIDENCE_SCHEMA + SPEC_SCHEMA + [
                "CREATE TABLE IF NOT EXISTS lab_watch_window(artifact_id TEXT PRIMARY KEY, window_start INTEGER NOT NULL)"]:
            backend.query(sql)
        try:
            backend.query(PROFILE_SCHEMA)       # optional diagnostics table; a refusal never stops the runner
        except D1QuotaError:
            raise
        except Exception:
            pass
        from .research_ledger import ResearchLedger
        from .pine_paper import SCHEMA as PAPER_SCHEMA
        conn = D1Connection(backend)
        ResearchLedger(conn)               # idempotent: creates rl_* tables and their append-only triggers
        conn.executescript(PAPER_SCHEMA)   # pp_watch / pp_trades
        self.handlers = handlers or {"DATA_QUALITY": self.h_quality, "RESEARCH_ROUND": self.h_round, "VALIDATE_UPLOAD": self.h_validate,
                                     "ALERT_CHECK": self.h_alerts, "PAPER_STEP": self.h_paper, "AGGREGATION_CHECK": self.h_aggcheck, "DISCOVERY_ROUND": self.h_discovery,
                                     "IMPORT_FILE": self.h_import_file}

    # ---- scheduling: idempotent, bucketed, bounded -------------------------------------------------
    def tick(self):
        now = self.clock()
        hour = now // 3600
        n = 0
        for sym, prov, tf in TARGETS:
            if (sym, prov, tf) in SLOW_TARGETS and hour % SLOW_TARGETS[(sym, prov, tf)]:
                continue
            self.queue.enqueue("DATA_QUALITY", f"{sym}:{prov}:{tf}:{hour}", {"symbol": sym, "provider": prov, "tf": tf, "bucket": hour}, now)
            n += 1
        for sym, prov, tf in TARGETS:                  # provider-native bars above M5: cross-check them once a day against M5-derived bars
            if tf > BASE_TF:
                self.queue.enqueue("AGGREGATION_CHECK", f"{sym}:{prov}:{tf}:{now // 86400}", {"symbol": sym, "provider": prov, "tf": tf, "day": now // 86400}, now)
                n += 1
        for r in self.backend.query("SELECT upload_id FROM lab_uploads WHERE status='PENDING_VALIDATION' ORDER BY uploaded_at LIMIT 20"):
            self.queue.enqueue("VALIDATE_UPLOAD", r["upload_id"], {"upload_id": r["upload_id"]}, now)
            n += 1
        try:
            for r in self.backend.query("SELECT file_id FROM lab_files WHERE status='PENDING_VALIDATION' ORDER BY created_at LIMIT 10"):
                self.queue.enqueue("IMPORT_FILE", r["file_id"], {"file_id": r["file_id"]}, now)
                n += 1
        except Exception:
            pass        # table not applied yet
        try:
            from .lab_files import sweep_stale
            sweep_stale(self.backend, None, now)
        except Exception:
            pass        # table not applied yet
        self.queue.enqueue("ALERT_CHECK", f"alerts:{hour}", {}, now)
        n += 1
        try:
            from .step_index_spec import seed
            seed(self.backend, now)         # idempotent owner evidence; sets the provisional cost only when none is recorded
        except D1QuotaError:
            raise
        except Exception:
            pass                            # evidence seeding must never stop scheduling
        try:
            from .exness_spec import seed as exness_seed
            exness_seed(self.backend, now)  # idempotent, append-only; separate profile key, touches no gate
        except D1QuotaError:
            raise
        except Exception:
            pass
        if not self.paused():
            for sym, prov in DISCOVERY_MARKETS:
                self.queue.enqueue("DISCOVERY_ROUND", f"{sym}:{prov}:300:{now // 86400}", {"symbol": sym, "provider": prov, "tf": 300, "day": now // 86400}, now)
                n += 1
            for sym, prov in DISCOVERY_MARKETS:       # separate SMC / S-R family (owner-supplied strategy ideas) on the three owner-selected pairs only
                from .smc_discovery import SYMBOLS as _SMC_SYMBOLS, FAMILY as _SMC_FAMILY
                if sym in _SMC_SYMBOLS:
                    self.queue.enqueue("DISCOVERY_ROUND", f"smc:{sym}:{prov}:300:{now // 86400}", {"symbol": sym, "provider": prov, "tf": 300, "day": now // 86400, "family": _SMC_FAMILY}, now)
                    n += 1
            for sym, prov in DISCOVERY_MARKETS:       # separate Step Index regime family (new logic, own ledger family); never reopens step-discovery-v1
                from .step_regime_discovery import SYMBOLS as _SR_SYMBOLS, FAMILY as _SR_FAMILY
                if sym in _SR_SYMBOLS:
                    self.queue.enqueue("DISCOVERY_ROUND", f"sr:{sym}:{prov}:300:{now // 86400}", {"symbol": sym, "provider": prov, "tf": 300, "day": now // 86400, "family": _SR_FAMILY}, now)
                    n += 1
            # a static owner-imported native snapshot is evaluated ONCE per dataset id (never daily): it cannot supply fresh validation bars
            try:
                for ds in self.backend.query("SELECT dataset_id, symbol, provider, timeframe_seconds FROM lab_datasets WHERE provider=?", [NATIVE_PROVIDER]):
                    self.queue.enqueue("DISCOVERY_ROUND", "native:" + ds["dataset_id"] + ":r3", {"symbol": ds["symbol"], "provider": ds["provider"], "tf": ds["timeframe_seconds"],
                                                                                          "day": now // 86400, "dataset_id": ds["dataset_id"], "static_snapshot": True}, now)
                    n += 1
            except D1QuotaError:
                raise
            except Exception:
                pass        # no imported datasets yet
            # research: one round per strategy per UTC day (the same experiment is never repeated within the day)
            day = now // 86400
            for r in self.backend.query("SELECT artifact_id,symbol,provider,timeframe_seconds FROM lab_strategies WHERE parent_id IS NULL ORDER BY uploaded_at LIMIT 20"):
                self.queue.enqueue("RESEARCH_ROUND", f"{r['artifact_id']}:{day}",
                                   {"artifact_id": r["artifact_id"], "symbol": r["symbol"], "provider": r["provider"], "tf": r["timeframe_seconds"], "day": day}, now)
                n += 1
            # prospective paper testing: start for candidates that passed the gates, step active watches on a slow cadence
            for aid in self._paper_targets():
                self.queue.enqueue("PAPER_STEP", f"{aid}:{now // PAPER_STEP_SECONDS}", {"artifact_id": aid}, now)
                n += 1
        return n

    def paused(self):
        try:
            r = self.backend.query("SELECT v FROM lab_control WHERE k='research_paused'")
        except Exception:
            return False
        return bool(r) and r[0]["v"] == "1"

    def _paper_targets(self):
        out = []
        try:
            out += [r["artifact_id"] for r in self.backend.query("SELECT artifact_id FROM pp_watch WHERE state IN ('ACTIVE','REVIEW_ELIGIBLE')")]
        except Exception:
            pass
        try:
            out += [r["artifact_id"] for r in self.backend.query(
                "SELECT artifact_id FROM (SELECT artifact_id,state,MAX(seq) FROM rl_states GROUP BY artifact_id) WHERE state='STRESS_TESTED' "
                "AND artifact_id NOT IN (SELECT artifact_id FROM pp_watch)")]
        except Exception:
            pass
        return out[:10]

    # ---- handlers -----------------------------------------------------------------------------------
    def _derived_m15_deferral(self, p):
        """None = assess now. Otherwise the reason this derived 15-minute assessment cannot change anything yet, decided from stored evidence only (two single-row reads).

        A derived bar exists only where every 5-minute constituent exists, and derived bars carry none of the 5-minute repair evidence, so every unresolved gap that
        ends the 5-minute clean stretch also ends the 15-minute one, at the same time or later. Hence derived clean bars <= 5-minute clean bars / 3, and the 15-minute chart
        cannot reach MIN_QUALIFIED_BARS before the 5-minute chart holds 3 x MIN_QUALIFIED_BARS clean bars (once at least 5 clean 5-minute bars follow the last defect; see below). The shortcut applies only when the 5-minute report lists nothing but
        gap classes (that argument does not cover other defect kinds), and never for longer than DEFER_MAX_SECONDS since the last full assessment, so a wrong assumption
        is bounded. It changes no gate and no stored report."""
        key = (p["symbol"], p["provider"], p["tf"])
        if key not in DERIVED_DEFER:
            return None
        from .data_qualification import MIN_QUALIFIED_BARS, ACCEPTED
        now = self.clock()
        try:
            # Deferral is only valid while the 15-minute chart really is derived: any stored native 15-minute candle, an ENABLED market row for it, or any collector row for it
            # means it may be assessed on its own bars, so the 5-minute argument does not apply. A failed read cannot establish absence, so it never defers.
            q = [key[0], key[1], key[2]]
            if (self.backend.query("SELECT 1 FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=? LIMIT 1", q)
                    or self.backend.query("SELECT 1 FROM quorum_markets WHERE symbol=? AND provider=? AND timeframe_seconds=? AND enabled=1 LIMIT 1", q)
                    or self.backend.query("SELECT 1 FROM quorum_collectors WHERE symbol=? AND provider=? AND timeframe_seconds=? LIMIT 1", q)):
                return None
        except Exception:
            return None
        m5 = self.backend.query("SELECT report_json,created_at FROM lab_quality_reports WHERE dataset_key=? ORDER BY bucket DESC LIMIT 1", [f"{key[0]}:{key[1]}:{BASE_TF}"])
        if not m5:
            return None
        ca = m5[0]["created_at"]
        if not isinstance(ca, int) or isinstance(ca, bool) or not 0 <= now - ca <= M5_FRESH_SECONDS:      # a stale or future-dated 5-minute report is no evidence about today's data
            return None
        try:
            r5 = json.loads(m5[0]["report_json"])
            q5 = r5["qualified_bars"]
            unresolved_kinds = {k for k in (r5.get("classes") or {}) if k not in ACCEPTED}
        except Exception:
            return None
        per = key[2] // BASE_TF
        # q5 must be large enough for a complete derived bucket to exist after the last 5-minute defect (up to per-1 bars to reach the bucket boundary, then per bars). With fewer, the
        # defect sits in the still-incomplete newest bucket, the derived series simply ends before it, and the 15-minute chart can briefly look cleaner than the 5-minute one.
        if not isinstance(q5, int) or isinstance(q5, bool) or q5 < 2 * per - 1 or not unresolved_kinds <= GAP_CLASSES:
            return None
        need = per * MIN_QUALIFIED_BARS
        if q5 >= need:
            return None
        own = self.backend.query("SELECT created_at FROM lab_quality_reports WHERE dataset_key=? ORDER BY bucket DESC LIMIT 1", [f"{key[0]}:{key[1]}:{key[2]}"])
        if not own or not isinstance(own[0]["created_at"], int) or now - own[0]["created_at"] >= DEFER_MAX_SECONDS:
            return None
        return {"status": "DEFERRED_M5_CLEAN_TAIL_TOO_SHORT", "m5_clean_bars": q5, "m5_clean_bars_needed": need, "last_full_assessment": own[0]["created_at"],
                "next_full_assessment_by": own[0]["created_at"] + DEFER_MAX_SECONDS}

    def h_quality(self, job, conn):
        p = job["params"]
        d = self._derived_m15_deferral(p)
        if d is not None:
            return d
        _candles, rep = qualify(self.backend, p["symbol"], p["provider"], p["tf"], self.clock())
        conn.execute("INSERT OR REPLACE INTO lab_quality_reports VALUES (?,?,?,?)",
                     (f"{p['symbol']}:{p['provider']}:{p['tf']}", p["bucket"], json.dumps(rep, sort_keys=True), self.clock()))
        conn.commit()
        return {"verdict": rep["verdict"], "reason": rep["reason"], "bars": rep["bars"], "unresolved": rep["unresolved_total"]}

    def h_aggcheck(self, job, conn):
        """Evidence that M5-derived bars equal the provider's native bars at the same timeframe. Stored, never used to repair anything."""
        from .aggregate import aggregate, crosscheck
        p = job["params"]
        native = load_candles(self.backend, p["symbol"], p["provider"], p["tf"])
        if not native:
            return {"status": "NO_NATIVE_BARS"}      # derived-only stream: nothing to compare against
        base = load_candles(self.backend, p["symbol"], p["provider"], BASE_TF, limit=MAX_CANDLES)
        derived, rep = aggregate([c for c in base if c.ts >= native[0].ts], BASE_TF, p["tf"])
        cc = crosscheck(derived, native)
        out = {"derived_digest": rep["digest"], "incomplete_buckets": rep["incomplete_buckets"], "incomplete": rep["incomplete"], **cc}
        conn.execute("INSERT OR REPLACE INTO lab_quality_reports VALUES (?,?,?,?)",
                     (f"{p['symbol']}:{p['provider']}:{p['tf']}:M5_AGG_CHECK", p["day"], json.dumps(out, sort_keys=True), self.clock()))
        conn.commit()
        return {"status": "MATCH" if cc["compared"] and not cc["mismatched"] else ("MISMATCH" if cc["mismatched"] else "NOTHING_COMPARED"), "compared": cc["compared"], "mismatched": cc["mismatched"]}

    def _attributed(self, job, res):
        """Every discovery/research result names its market, provider, timeframe, dataset and round, so no result has to be inferred from the job key."""
        p = job["params"]
        a = {"instrument": p.get("symbol"), "provider": p.get("provider"), "timeframe_seconds": p.get("tf"), "research_round_day": p.get("day"),
             "dataset": f"{p.get('symbol')}:{p.get('provider')}:{p.get('tf')}", "job_kind": job.get("kind")}
        if p.get("artifact_id"):
            a["artifact_id"] = p["artifact_id"]
        return {**a, **{k: v for k, v in res.items() if k not in a}}

    def h_discovery(self, job, conn):
        return self._attributed(job, self._discovery_core(job, conn))

    def _discovery_core(self, job, conn):
        """Bounded original discovery on qualified Step Index data (quorum/step_discovery.py). Exploratory; never raises alerts while execution is provisional."""
        from .research_ledger import ResearchLedger
        from .evolution_store import EvolutionStore
        from .step_discovery import discovery_round
        from . import step_index_spec
        p = job["params"]
        if self.paused():
            return {"status": "PAUSED_BY_OWNER"}
        fam = None
        if p.get("family") == "smc-sr-v1":
            from . import smc_discovery as fam
            if p["symbol"] not in fam.SYMBOLS:
                return {"status": "FAMILY_NOT_APPLICABLE", "symbol": p["symbol"]}
        if p.get("family") == "step-regime-v1":
            from . import step_regime_discovery as fam
            if p["symbol"] not in fam.SYMBOLS:
                return {"status": "FAMILY_NOT_APPLICABLE", "symbol": p["symbol"]}
        if p["symbol"] == "STEP_INDEX" and p.get("family") != "smc-sr-v1":
            # Intentional status-precedence change: a family whose every candidate is already REJECTED in the ledger is reported as exhausted
            # before candles are loaded or qualified, because nothing is owed to it whatever the data looks like. Any other ledger answer
            # (incomplete, interrupted, unavailable) continues into the unchanged, fully gated path below.
            from .step_discovery import exhaustion_status
            ex = exhaustion_status(ResearchLedger(conn), symbol=p["symbol"], provider=p["provider"], tf=p["tf"], floor=step_index_spec.MIN_STOP_PRICE, fam=fam)
            if ex["status"] == "EXHAUSTED":
                return {"status": "FAMILY_EXHAUSTED", "total_candidates": ex["total"], "exhaustion_check": "EARLY", "orders_enabled": False}
        all_candles, quality = qualify(self.backend, p["symbol"], p["provider"], p["tf"], self.clock())
        candles = qualified_candles(all_candles, quality)
        if not candles:
            out = {"status": "DATA_NOT_QUALIFIED", "reason": quality["reason"], "qualified_bars": quality["qualified_bars"]}
            if quality.get("dataset_load_error"):
                out["dataset_load_error"] = quality["dataset_load_error"]
            return out
        if len(candles) < 1000:
            return {"status": "INSUFFICIENT_DATA", "bars": len(candles)}
        spread, ok = spread_for(self.backend, p["symbol"])
        if not ok:
            return {"status": "EXECUTION_COST_UNVERIFIED", "symbol": p["symbol"]}
        rep = discovery_round(ResearchLedger(conn), EvolutionStore(conn, baseline_markets=BASELINE_MARKETS), candles=candles, tf=p["tf"], symbol=p["symbol"],
                              provider=p["provider"], now=self.clock(), spread=spread, source_label="cloud-runner-discovery",
                              floor=step_index_spec.MIN_STOP_PRICE if p["symbol"] == "STEP_INDEX" else 0.0,
                              unit=step_index_spec.PIP if p["symbol"] == "STEP_INDEX" else spread,
                              execution_verified=bool(p["symbol"] == "STEP_INDEX" and step_index_spec.execution_status(self.backend, p["symbol"], p["provider"])["verified"]), fam=fam)
        conn.commit()
        keep = ("status", "reason", "candidates_tested", "rejected_on_training", "screened", "neighbours_positive", "random_entry_p", "alpha_adjusted", "holdout_looks", "classification", "execution", "random_entry_stop_aware_p", "fresh_bars", "needed", "last_spent_holdout_end")
        return {k: rep[k] for k in keep if k in rep}

    def h_round(self, job, conn):
        return self._attributed(job, self._round_core(job, conn))

    def _round_core(self, job, conn):
        from .research_ledger import ResearchLedger
        from .evolution_store import EvolutionStore
        from .pine_lab import research_round
        p = job["params"]
        row = self.backend.query("SELECT source_text FROM lab_strategies WHERE artifact_id=?", [p["artifact_id"]])
        if not row:
            return {"status": "NO_SUCH_STRATEGY"}
        all_candles, quality = qualify(self.backend, p["symbol"], p["provider"], p["tf"], self.clock())
        candles = qualified_candles(all_candles, quality)
        if not candles:
            return {"status": "DATA_NOT_QUALIFIED", "reason": quality["reason"], "bars": len(all_candles),
                    "unresolved": quality["unresolved_total"], "qualified_bars": quality["qualified_bars"]}
        if len(candles) < 1000:
            return {"status": "INSUFFICIENT_DATA", "bars": len(candles)}
        spread, cost_ok = spread_for(self.backend, p["symbol"])
        if not cost_ok:
            return {"status": "EXECUTION_COST_UNVERIFIED", "symbol": p["symbol"], "qualified_bars": len(candles)}
        ledger = ResearchLedger(conn)
        store = EvolutionStore(conn, baseline_markets=BASELINE_MARKETS + ((p["symbol"],) if is_fixture(p["symbol"]) else ()))
        if self.paused():
            return {"status": "PAUSED_BY_OWNER"}
        meta = instrument_for(self.backend, p["symbol"], p["provider"], p["artifact_id"])
        if meta and meta.get("invalid"):
            return {"status": "INSTRUMENT_METADATA_INVALID", "symbol": p["symbol"], "provider": p["provider"], "timeframe": p["tf"], "artifact_id": p["artifact_id"],
                    "invalid_fields": meta["invalid"], "holdout_read": False, "qualified_bars": len(candles),
                    "next": "correct the instrument record (default_qty must be a positive finite number); the script's own order size is never used in its place"}
        instrument = ({"mintick": meta["mintick"], **({"qty_step": meta["qty_step"]} if meta["qty_step"] else {}),
                       **({"default_qty": meta["default_qty"]} if meta.get("default_qty") else {}),
                       **({"parity_status": meta["parity_status"]} if meta.get("parity_status") is not None else {})}) if meta else None
        try:        # cheap probe on 60 bars: a strategy that needs instrument metadata must be reported as blocked, not retried to DEAD
            from .pine import parse as _parse, PineError as _PineError, PineUnsupported as _Unsupported
            from .pine_lab import evaluate as _evaluate
            _evaluate(_parse(row[0]["source_text"]), candles[:60], p["tf"], spread=spread if spread is not None else 0.0, instrument=instrument)
        except _Unsupported as exc:
            if "instrument metadata" in str(exc):
                sens = []
                try:
                    sens = sensitivity_train_only(_parse(row[0]["source_text"]), candles, p["tf"], spread if spread is not None else 0.0, p["symbol"], p["provider"])
                except Exception as e2:
                    sens = [{"error": f"{type(e2).__name__}: {str(e2)[:160]}"}]
                return {"status": "INSTRUMENT_METADATA_REQUIRED", "reason": str(exc)[:200], "symbol": p["symbol"], "provider": p["provider"], "timeframe": p["tf"],
                        "artifact_id": p["artifact_id"], "qualified_bars": len(candles), "sensitivity": sens, "sensitivity_note": "train window only; assumptions, not broker specifications; no holdout read; execution not eligible",
                        "next": "the owner binds this strategy to an account profile (lab_control strategy_profile:" + p["artifact_id"] + ") and records that profile's tick size at instrument:" + p["symbol"] + ":" + p["provider"] + ":<profile> as JSON {\"mintick\": <value>, \"provenance\": ..., \"verification_status\": ...}; nothing is guessed, inferred from data, or taken from another provider or account"}
        except _PineError:
            pass            # ordinary parse problems are reported by research_round itself
        if meta and meta.get("parity_status") not in (None, "REVIEWED"):
            # Binding a profile must never open the one-look holdout by itself: until the owner/reviewer marks execution parity REVIEWED the round is train-only.
            return {"status": "EXECUTION_PARITY_PENDING", "symbol": p["symbol"], "provider": p["provider"], "timeframe": p["tf"], "artifact_id": p["artifact_id"],
                    "qualified_bars": len(candles), "parity_status": meta["parity_status"], "holdout_read": False,
                    "train_only": train_only_parity_report(row[0]["source_text"], candles, p["tf"], spread if spread is not None else 0.0, instrument),
                    "next": "compare this training-window trade list with the owner's TradingView list for the same period; research proceeds only after the instrument record's parity_status is set to REVIEWED"}
        blocked = quantity_preflight(row[0]["source_text"], candles, p["tf"], spread if spread is not None else 0.0, instrument)
        if blocked:       # decided on the TRAIN window only, before the research round can touch (and spend) a holdout
            return {"symbol": p["symbol"], "provider": p["provider"], "timeframe": p["tf"], "artifact_id": p["artifact_id"],
                    "qualified_bars": len(candles), "holdout_read": False, **{"status": "EXECUTION_QUANTITY_UNFILLABLE", **blocked},
                    "next": "the owner supplies the order size and quantity step of the strategy's account profile (instrument record keys default_qty and qty_step); no holdout was read"}
        rep = research_round(ledger, store, source=row[0]["source_text"], candles=candles, tf=p["tf"], symbol=p["symbol"],
                             provider=p["provider"], now=self.clock(), spread=spread if spread is not None else 0.0,
                             calendar_version=SESSION_MARKETS.get(p["symbol"]), source_label="cloud-runner", instrument=instrument)
        if rep.get("status") == "PASSED_RESEARCH_GATES" and rep.get("candidate") and rep.get("exportable_source"):
            # The challenger that passed is stored as its own immutable, versioned artifact (parent and root recorded), so its exact rules are available to
            # the strategy history, export and the manual demo package. It is never itself researched again (the scheduler only walks originals).
            import hashlib
            txt = rep["exportable_source"]
            conn.execute("INSERT OR IGNORE INTO lab_strategies VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                         (rep["candidate"], ledger._root(p["artifact_id"]), p["artifact_id"], "challenger-" + rep["candidate"][:12] + ".pine", "pine",
                          hashlib.sha256(txt.encode()).hexdigest(), txt, p["symbol"], p["provider"], p["tf"], self.clock(), "quorum-challenger"))
        from .research_alerts import from_round
        if not is_fixture(p["symbol"]) and alerts_allowed(self.backend, p["symbol"], rep.get("candidate") or p["artifact_id"]):
            from_round(conn, rep, now=self.clock())      # fixtures never raise notifications; provisional execution assumptions stay silent
        conn.commit()
        return {"status": rep.get("status"), "reason": rep.get("reason"), "spread_assumed": spread,
                **({"fixture": True} if is_fixture(p["symbol"]) else {})}

    def h_validate(self, job, conn):
        from .pine import parse, PineError
        from .evolution import register_strategy
        uid = job["params"]["upload_id"]
        row = self.backend.query("SELECT * FROM lab_uploads WHERE upload_id=?", [uid])
        if not row or row[0]["status"] != "PENDING_VALIDATION":
            return {"status": "NOTHING_TO_DO"}
        u = row[0]
        if u["language"] != "pine":
            conn.execute("UPDATE lab_uploads SET status='STORED_NOT_INTERPRETED',reason=? WHERE upload_id=?",
                         ("only Pine is interpreted; the original is preserved and never executed", uid))
            conn.commit()
            return {"status": "STORED_NOT_INTERPRETED"}
        try:
            parse(u["source_text"])
            art = register_strategy(source=u["source_text"], language="pine", symbol=u["symbol"], provider=u["provider"],
                                    timeframe=u["timeframe_seconds"], settings={})
        except (PineError, ValueError) as e:
            conn.execute("UPDATE lab_uploads SET status='REJECTED',reason=? WHERE upload_id=?", (str(e)[:300], uid))
            conn.commit()
            return {"status": "REJECTED", "reason": str(e)[:200]}
        import hashlib
        conn.execute("INSERT OR IGNORE INTO lab_strategies VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                     (art.artifact_id, art.artifact_id, None, u["filename"], "pine", hashlib.sha256(u["source_text"].encode()).hexdigest(),
                      u["source_text"], u["symbol"], u["provider"], u["timeframe_seconds"], u["uploaded_at"], u["uploaded_by"]))
        conn.execute("UPDATE lab_uploads SET status='ACCEPTED',artifact_id=? WHERE upload_id=?", (art.artifact_id, uid))
        conn.commit()
        return {"status": "ACCEPTED", "artifact_id": art.artifact_id}

    def h_import_file(self, job, conn):
        from .lab_files import import_file
        row = self.backend.query("SELECT * FROM lab_files WHERE file_id=?", [job["params"]["file_id"]])
        if not row or row[0]["status"] != "PENDING_VALIDATION":
            return {"status": "NOTHING_TO_DO"}
        return import_file(self.backend, conn, row[0], self.clock())

    def h_alerts(self, job, conn):
        from .lab_outbox import collect_alerts, AlertPathError
        alert_error = None
        try:
            res = collect_alerts(self.backend, self.clock())
        except AlertPathError as e:
            res, alert_error = {"alerts_error": str(e)}, e      # still send the daily report and deliver pending mail, then fail the job visibly
        import os
        from .notify_email import deliver
        try:
            from .daily_report import enqueue_if_due
            res["daily_report"] = enqueue_if_due(self.backend, self.clock())   # once per date; DUPLICATE afterwards
        except D1QuotaError:
            raise
        except Exception as e:
            res["daily_report"] = f"ERROR_{type(e).__name__}"                  # a report failure never blocks alerts or delivery
        res["email"] = deliver(self.backend, self.clock(), os.environ)   # disabled (rows stay PENDING) until the owner sets the secrets
        if alert_error is not None:
            raise alert_error
        return res

    def h_paper(self, job, conn):
        from .research_ledger import ResearchLedger
        from .evolution_store import EvolutionStore
        from .pine_paper import PaperWatch
        from .research_alerts import from_watch
        if self.paused():
            return {"status": "PAUSED_BY_OWNER"}
        aid = job["params"]["artifact_id"]
        sym0 = self.backend.query("SELECT symbol FROM lab_strategies WHERE artifact_id=?", [aid])
        fx = (sym0[0]["symbol"],) if sym0 and is_fixture(sym0[0]["symbol"]) else ()
        store = EvolutionStore(conn, baseline_markets=BASELINE_MARKETS + fx)
        ledger = ResearchLedger(conn)
        manifest = json.loads(store.load(aid).manifest_json)
        sym, prov, tf = manifest["symbol"], manifest["provider"], manifest["timeframe"]
        if not spread_for(self.backend, sym)[1]:
            return {"status": "EXECUTION_COST_UNVERIFIED", "symbol": sym}
        w = self.backend.query("SELECT window_start FROM lab_watch_window WHERE artifact_id=?", [aid])
        if w:
            start = w[0]["window_start"]
        else:
            all_latest, quality = qualify(self.backend, sym, prov, tf, self.clock(), limit=PAPER_WINDOW_BARS)
            latest = qualified_candles(all_latest, quality)
            if not latest:
                return {"status": "DATA_NOT_QUALIFIED" if all_latest else "NO_DATA", "reason": quality["reason"]}
            start = latest[0].ts
            conn.execute("INSERT OR IGNORE INTO lab_watch_window VALUES (?,?)", (aid, start))
            conn.commit()
        if is_fixture(sym):
            candles = [c for c in load_fixture_candles(self.backend, sym, prov, tf) if c.ts >= start][:MAX_CANDLES]
        else:
            rows = self.backend.query("SELECT epoch,open,high,low,close FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=? "
                                      "AND epoch>=? ORDER BY epoch LIMIT ?", [sym, prov, tf, start, MAX_CANDLES])
            candles = [SimpleNamespace(ts=r["epoch"], open=r["open"], high=r["high"], low=r["low"], close=r["close"]) for r in rows]
        watch = PaperWatch(conn, ledger, store)
        now = self.clock()
        if watch.status(aid) is None:
            watch.start(aid, candles, now=now, spread=spread_for(self.backend, sym)[0] or 0.0, calendar_version=SESSION_MARKETS.get(sym),
                        session_market=sym in SESSION_MARKETS)
        result = watch.step(aid, candles, now=now)
        if not is_fixture(sym) and (result != "REVIEW_ELIGIBLE" or alerts_allowed(self.backend, sym, aid)):
            from_watch(conn, aid, result, watch.status(aid), now=now)
        conn.commit()
        return {"status": result}

    # ---- execution ----------------------------------------------------------------------------------
    def run_one(self):
        """Claim and execute one job. Returns the job status string, or None if nothing was runnable."""
        job = self.queue.claim(self.owner, self.clock())
        if job is None:
            return None
        started = self.clock()
        try:
            before = self.profile.snapshot(self.backend)
        except Exception:
            before = None            # diagnostics must never stop a claimed job from running
        out = "FAILED"
        try:
            out = self._execute(job)
            return out
        finally:       # diagnostics only: counts and time per job category, never anything about the job's content
            try:
                if before is None:
                    raise ValueError("no initial snapshot")
                now = self.clock()
                self.profile.record_job(self._day(started), job["kind"], before, self.profile.snapshot(self.backend), started, now, out == "DONE", now)
            except Exception:
                pass

    def _cost(self, before, t0):
        """Bounded per-job cost from counters the runner already keeps: no extra query and no extra write. The figures cover the handler only, so
        the job's own final result write is not in them. The runner executes one job at a time, which is what makes the counter difference this
        job's own; if a counter is missing or went backwards the measurement is reported as unavailable instead of guessed."""
        try:
            if before is None:
                return {"available": False, "why": "NO_SNAPSHOT"}
            after = self.profile.snapshot(self.backend)
            if not all(hasattr(self.backend, a) for a in ("reads", "writes", "calls")):
                return {"available": False, "why": "NO_COUNTERS"}
            d = [a - b for a, b in zip(after, before)]
            if any(x < 0 for x in d):
                return {"available": False, "why": "COUNTER_RESET"}
            return {"available": True, "rows_read": d[0], "rows_written": d[1], "db_calls": d[2], "cache_hits": d[3], "cache_misses": d[4],
                    "ms": max(0, int(round((self.clock() - t0) * 1000))), "scope": "HANDLER_ONLY"}
        except Exception:
            return {"available": False, "why": "ERROR"}

    def _execute(self, job):
        started = self.clock()
        try:
            before = self.profile.snapshot(self.backend)
        except Exception:
            before = None            # a diagnostic failure never changes how the job runs, completes or fails
        conn = FencedConnection(self.backend, job, self.clock)
        try:
            fn = self.handlers[job["kind"]]
            result = fn(job, conn)
            if self.clock() - started > JOB_TIME_LIMIT:
                raise TimeoutError("JOB_TIME_LIMIT")
            try:
                if isinstance(result, dict) and "cost_diag" not in result:     # rides on the result write that happens anyway
                    result = dict(result, cost_diag=self._cost(before, started))
            except Exception:
                pass
            self.queue.complete(job, result, self.clock())
            return "DONE"
        except StaleFence:
            return "STALE"  # a newer worker owns this job; write nothing (so no measurement is stored)
        except D1QuotaError:
            raise
        except Exception as e:  # bounded retry, then dead-letter
            conn.rollback()
            # Scope of a failed job's figure: everything from the handler start to this point, including a result write that itself failed.
            # conn.rollback() only clears statements not yet sent, so it makes no database call and adds nothing to the figure.
            try:
                c = self._cost(before, started)
                tag = f"|cost r={c['rows_read']} w={c['rows_written']} q={c['db_calls']} ms={c['ms']}" if c.get("available") else "|cost n/a"
            except Exception:
                tag = "|cost n/a"
            self.queue.fail(job, f"{type(e).__name__}: {e}"[:150] + tag, self.clock())
            return "FAILED"

    SOURCE = "github-lab-runner"

    def _day(self, now):
        import datetime
        return datetime.datetime.fromtimestamp(now, datetime.timezone.utc).strftime("%Y-%m-%d")

    def load_baseline(self, now):
        """Rows this runner has already used today (other runs). The budget is per UTC day, not per process."""
        try:
            r = self.backend.query("SELECT rows_read+rows_written AS n FROM quorum_read_budget WHERE day=? AND source=?", [self._day(now), self.SOURCE])
        except Exception:
            r = []
        self.queue.baseline = r[0]["n"] if r else 0
        self._flushed = (self.backend.reads, self.backend.writes)
        self._day_loaded = self._day(now)

    def flush_usage(self, now):
        dr, dw = self.backend.reads - self._flushed[0], self.backend.writes - self._flushed[1]
        if not (dr or dw):
            return
        try:
            self.backend.query(
                "INSERT INTO quorum_read_budget(day,source,rows_read,rows_written,updated_at) VALUES (?,?,?,?,?) "
                "ON CONFLICT(day,source) DO UPDATE SET rows_read=rows_read+excluded.rows_read,rows_written=rows_written+excluded.rows_written,updated_at=excluded.updated_at",
                [self._day(now), self.SOURCE, dr, dw, now])
            self.queue.baseline += dr + dw
            self._flushed = (self.backend.reads, self.backend.writes)
        except Exception:
            pass
        try:
            self.profile.flush(self.backend, self._day(now), now)
        except D1QuotaError:
            pass
        except Exception:
            pass

    def loop(self, max_seconds, drain=False, idle=None, max_jobs=None, on_progress=None):
        """Run until max_seconds elapse or the daily D1 budget is reached. Heartbeats go to quorum_workers.

        drain=True (scheduled mode): do the work that is due, then exit as soon as nothing is runnable or D1 refuses
        (quota). The next scheduled run probes again; nothing idles or polls in between."""
        end = self.clock() + max_seconds
        last_tick = 0
        stats = {"DONE": 0, "FAILED": 0, "STALE": 0}
        quota_fail = err_fail = 0
        stats["stop_reason"] = "MAX_SECONDS"
        self.idle = IDLE_SLEEP if idle is None else max(MIN_IDLE, min(MAX_IDLE, int(idle)))
        self.load_baseline(self.clock())
        last_flush = self.clock()
        last_prog = self.clock()
        while self.clock() < end:
            now = self.clock()
            if on_progress and now - last_prog >= HEARTBEAT_EVERY:
                last_prog = now
                on_progress(stats)                 # renews the run record's heartbeat even while no job has finished
            if self._day(now) != self._day_loaded:
                self.flush_usage(now)
                self.load_baseline(now)
            try:
                self._beat("RUNNING", now)
                if now - last_tick >= 3600:
                    self.tick()
                    last_tick = now
                out = self.run_one()
            except D1QuotaError as e:
                # Quota reached: stay alive and idle (never exit-and-restart in a tight chain). Bounded exponential backoff,
                # shortened so the next probe lands just after the UTC-midnight reset. Optional research simply waits.
                stats["paused"] = str(e)
                self._beat("PAUSED_BUDGET", self.clock())
                if drain:
                    stats["stop_reason"] = "BUDGET_D1"
                    break
                wait = BACKOFF_QUOTA[min(quota_fail, len(BACKOFF_QUOTA) - 1)]
                quota_fail += 1
                to_reset = 86400 - (self.clock() % 86400) + 30
                self.sleep(min(wait if wait < to_reset else to_reset, max(1, end - self.clock())))
                continue
            except D1Error:
                # Transient D1/API failure outside a job (claim, scheduling): back off, never spin.
                stats["d1_errors"] = stats.get("d1_errors", 0) + 1
                if drain and err_fail >= 2:
                    stats["stop_reason"] = "D1_ERRORS"
                    break
                self.sleep(min(BACKOFF_ERROR[min(err_fail, len(BACKOFF_ERROR) - 1)], max(1, end - self.clock())))
                err_fail += 1
                continue
            quota_fail = err_fail = 0
            if out:
                stats[out] += 1
                if out == "FAILED" and self._last_failure_was_governance():
                    stats["governance_unavailable"] = stats.get("governance_unavailable", 0) + 1
                    if drain:
                        stats["stop_reason"] = "GOVERNANCE_UNAVAILABLE"      # protected research cannot proceed; stop instead of burning minutes on failures
                        break
                if on_progress:
                    on_progress(stats)
                if drain and max_jobs is not None and sum(stats[k] for k in ("DONE", "FAILED", "STALE")) >= max_jobs:
                    stats["stop_reason"] = "MAX_JOBS"
                    break
            elif drain:
                stats["stop_reason"] = "IDLE_DRAINED"
                break
            else:
                self.sleep(min(self.idle, max(1, end - self.clock())))
            if self.clock() - last_flush >= 900:
                self.flush_usage(self.clock())
                last_flush = self.clock()
        self.flush_usage(self.clock())
        self._beat("STOPPED", self.clock())
        return stats

    def _last_failure_was_governance(self):
        try:
            r = self.backend.query("SELECT error FROM lab_jobs WHERE lease_owner=? ORDER BY updated_at DESC LIMIT 1", [self.owner])
            return bool(r and r[0]["error"] and "GOVERNANCE_UNAVAILABLE" in str(r[0]["error"]))
        except Exception:
            return False

    def _beat(self, status, now):
        last = getattr(self, "_last_beat", (None, 0))
        if last[0] == status and now - last[1] < HEARTBEAT_EVERY:
            return
        self._last_beat = (status, now)
        try:
            self.backend.query(
                "INSERT INTO quorum_workers(worker_id,worker_type,status,heartbeat_at) VALUES (?,?,?,?) "
                "ON CONFLICT(worker_id) DO UPDATE SET status=excluded.status,heartbeat_at=excluded.heartbeat_at",
                ["lab-runner", "research", status, now])
        except Exception:
            pass  # a heartbeat failure must never stop research or the collectors


def _quiet_excepthook(exc_type, exc, tb):
    """With a private overlay active an uncaught crash must not print a traceback: tracebacks quote source lines, and workflow logs of a public repository are public."""
    import sys
    print("RUNNER_CRASH " + exc_type.__name__ + ": " + str(exc)[:160].replace("\n", " "), file=sys.stderr)


def _record_unstarted_best_effort(reason):
    import os
    from .d1 import RestD1
    from . import runner_runs as rr
    try:
        if not all(os.environ.get(k) for k in ("CF_ACCOUNT_ID", "CF_D1_DATABASE_ID", "CF_API_TOKEN")):
            return
        d1 = RestD1(os.environ["CF_ACCOUNT_ID"], os.environ["CF_D1_DATABASE_ID"], os.environ["CF_API_TOKEN"])
        rr.ensure(d1)
        rr.record_unstarted(d1, os.environ.get("GITHUB_RUN_ID", "local") + "-" + os.environ.get("GITHUB_RUN_ATTEMPT", "1"), time.time(), reason, int(os.environ.get("RUNNER_INTERVAL_SECONDS", "7200")))
    except Exception:
        pass


def main(argv=None):
    import os, sys
    from .d1 import RestD1
    from . import private_runtime
    try:
        overlay = private_runtime.activate()           # QUORUM_PRIVATE_MODE unset/off: no change; required: verify first, fail closed
    except Exception as e:
        print("PRIVATE_MODULES_UNAVAILABLE: " + str(e)[:300], file=sys.stderr)
        _record_unstarted_best_effort("PRIVATE_UNAVAILABLE")      # a visible, honest dashboard state instead of silence
        return 3                                       # no research without the verified overlay; the missing heartbeat is the owner-visible signal
    print(json.dumps({"overlay": overlay["mode"], "modules": len(overlay["loaded"])}))
    if overlay["mode"] == "private":
        sys.excepthook = _quiet_excepthook
    need = ("CF_ACCOUNT_ID", "CF_D1_DATABASE_ID", "CF_API_TOKEN")
    if any(not os.environ.get(k) for k in need):
        print("Missing " + ", ".join(k for k in need if not os.environ.get(k)), file=sys.stderr)
        return 2
    minutes = float(os.environ.get("LOOP_MINUTES", "300"))
    owner = "gha-" + os.environ.get("GITHUB_RUN_ID", "local") + "-" + os.environ.get("GITHUB_RUN_ATTEMPT", "1")
    d1 = RestD1(os.environ["CF_ACCOUNT_ID"], os.environ["CF_D1_DATABASE_ID"], os.environ["CF_API_TOKEN"])
    drain = os.environ.get("RUNNER_MODE", "continuous") == "drain"
    idle = int(os.environ.get("RUNNER_IDLE_SECONDS", IDLE_SLEEP) or IDLE_SLEEP)
    if not drain:
        stats = Runner(d1, owner).loop(int(minutes * 60), drain=False, idle=idle)
        print(json.dumps(stats))
        return 0
    return drain_main(d1, owner, minutes, idle)


def drain_main(d1, owner, minutes, idle, *, clock=None, env=None):
    """Scheduled drain invocation: bounded time and jobs, one durable run record, a self-imposed monthly minute cap, no concurrent duplicate."""
    import os
    from . import runner_runs as rr
    env = os.environ if env is None else env
    clock = clock or time.time
    interval = int(env.get("RUNNER_INTERVAL_SECONDS", "7200"))
    max_jobs = int(env.get("RUNNER_MAX_JOBS", "40"))
    cap = int(env.get("RUNNER_MONTHLY_MINUTES_CAP", "1200"))
    run_id = env.get("GITHUB_RUN_ID", "local") + "-" + env.get("GITHUB_RUN_ATTEMPT", "1")
    now = clock()
    try:
        rr.ensure(d1)
    except Exception:
        print(json.dumps({"stop_reason": "RUN_HISTORY_UNAVAILABLE"}))     # without a durable record health cannot be shown honestly: do not run unobserved research
        return 4
    if rr.other_active_run(d1, run_id, now):
        rr.record_unstarted(d1, run_id, now, "ALREADY_RUNNING", interval)
        print(json.dumps({"stop_reason": "ALREADY_RUNNING"}))
        return 0
    worst = rr.worst_case_minutes(int(minutes * 60))
    try:
        rr.reap_stale(d1, now, worst)
    except Exception:
        pass
    # The cap must hold AFTER this invocation: refuse unless the worst case of THIS run still fits (loop deadline + one more job + overhead), counting unfinished runs at the worst case.
    if rr.month_minutes(d1, now, unfinished_cost=worst) + worst > cap:
        rr.record_unstarted(d1, run_id, now, "MONTHLY_MINUTE_CAP", interval)       # self-limit BEFORE the account allowance is touched; recorded, visible, no spending
        print(json.dumps({"stop_reason": "MONTHLY_MINUTE_CAP"}))
        return 0
    seconds = int(minutes * 60)
    rr.start(d1, run_id, now, interval_s=interval, max_jobs=max_jobs, max_seconds=seconds)
    runner = Runner(d1, owner, clock=clock) if clock is not time.time else Runner(d1, owner)
    started = now
    try:
        stats = runner.loop(seconds, drain=True, idle=idle, max_jobs=max_jobs, on_progress=lambda st: rr.beat(d1, run_id, clock(), st))
    except BaseException:
        rr.finish(d1, run_id, clock(), started, "CRASHED", {}, status="INTERRUPTED")
        raise
    rr.finish(d1, run_id, clock(), started, stats.get("stop_reason", "IDLE_DRAINED"), stats)
    print(json.dumps(stats))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
