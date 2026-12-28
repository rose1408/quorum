"""Owner-supplied Deriv cTrader Step Index specification, kept as append-only evidence with explicit provenance.

Source: the owner's screenshots of the Deriv cTrader application, stated by the owner on 2026-12-09. The screenshots themselves are
not stored in the repository; the values below are the owner's transcription. Nothing here was read from a broker API.

Every field carries a status:
  OWNER_SCREENSHOT      shown directly in the owner's screenshots
  DERIVED_CONSISTENT    computed here from screenshot fields and equal to what the screenshots show
  CONSISTENCY_FLAG      computed here and NOT consistent with common sense or another field; needs the owner to verify
  PROVISIONAL_BASELINE  used for research only, from a single observation
  UNVERIFIED            required before supervised demo eligibility and not yet established
  VERIFIED              only ever written after an account-specific check; never written by this module (step_index_terminal writes the two it can scope)

Quorum treats the instrument's execution assumptions as PROVISIONAL until every item in REQUIRED_VERIFICATIONS has a VERIFIED row.
Provisional execution assumptions allow exploratory research and paper testing; they never allow a discovery or demo-eligibility alert.
The FIX symbol id (270) is recorded as a FIX id only; it is not assumed to be the cTrader Open API symbol id.
"""
from __future__ import annotations
import hashlib, json

SYMBOL = "STEP_INDEX"
SOURCE = "owner-supplied Deriv cTrader screenshots, 2026-12-09"
OBSERVED_ON = "2026-12-09"
PIP = 0.1                      # price units per pip (pip position 1)
BASELINE_SPREAD_PIPS = 1
STRESS_SPREAD_PIPS = (2, 3, 5)             # HYPOTHETICAL scenarios, not observations
SLIPPAGE_PIPS_PER_SIDE = (0.5, 1.0)        # HYPOTHETICAL adverse slippage scenarios
MIN_STOP_PIPS = 8
MIN_STOP_PRICE = round(MIN_STOP_PIPS * PIP, 10)   # 0.8 price units
REQUIRED_VERIFICATIONS = ("account_specifications", "volume_step", "swap_convention_and_timezone", "spread_distribution", "feed_identity")
# Any other instrument needs at least these verified before a discovery or demo-eligibility notice may be sent. No such rows exist yet for
# XAUUSD, US30 or BTCUSD, so their notices stay blocked (fail closed) until the owner records verified evidence.
GENERIC_REQUIRED_VERIFICATIONS = ("account_specifications", "volume_step", "spread_distribution", "feed_identity")


def required_for(symbol):
    return REQUIRED_VERIFICATIONS if symbol == SYMBOL else GENERIC_REQUIRED_VERIFICATIONS

OBSERVED = {
    "broker": "Deriv", "execution_platform": "cTrader", "standard_symbol_name": "Step Index", "base_asset": "stpRNG", "quote_asset": "USD",
    "fix_symbol_id": 270, "minimum_price_change": 0.1, "pip_position": 1, "lot_size_index_units": 10, "minimum_quantity_lots": 0.1,
    "maximum_quantity_lots": 100, "minimum_stop_loss_pips": 8, "minimum_take_profit_pips": 8, "commission_per_million_usd": 0.0,
    "swap_long_percent": -1, "swap_short_percent": -1, "weekend_swaps": "disabled", "swap_time": "05:59", "swap_period_hours": 24, "grace_periods": 0,
    "ticket_bid": 7310.0, "ticket_ask": 7310.1, "ticket_spread_pips": 1, "ticket_quantity_lots": 0.1, "ticket_pip_value_usd": 0.10,
    "ticket_indicative_buy_margin_usd": 0.73,
}


def consistency(spec=OBSERVED):
    """Re-derive the owner's derived values from the observed ones. Returns {field: (value, status, note)}."""
    out = {}
    pip = 10 ** -spec["pip_position"]
    out["derived_pip_size"] = (round(pip, 10), "DERIVED_CONSISTENT" if abs(pip - spec["minimum_price_change"]) < 1e-12 else "CONSISTENCY_FLAG", "10^-pip_position vs minimum price change")
    per_lot = spec["lot_size_index_units"] * pip
    out["pip_value_per_1_lot_usd"] = (round(per_lot, 10), "DERIVED_CONSISTENT" if abs(per_lot * spec["ticket_quantity_lots"] - spec["ticket_pip_value_usd"]) < 1e-9 else "CONSISTENCY_FLAG",
                                      "lot size x pip size; times ticket quantity equals the ticket's pip value")
    out["tick_value_per_0_1_lot_usd"] = (round(per_lot * 0.1, 10), "DERIVED_CONSISTENT", "equal to the ticket pip value because pip size equals the minimum price change")
    out["price_point_value_per_1_lot_usd"] = (spec["lot_size_index_units"] * 1.0, "DERIVED_CONSISTENT", "lot size x 1.0 price unit")
    spread = round(spec["ticket_ask"] - spec["ticket_bid"], 10)
    out["observed_spread_price_units"] = (spread, "DERIVED_CONSISTENT" if abs(spread - spec["ticket_spread_pips"] * pip) < 1e-9 else "CONSISTENCY_FLAG", "ask - bid vs stated pips")
    out["observed_spread_cost_per_0_1_lot_usd"] = (round(spec["ticket_spread_pips"] * spec["ticket_pip_value_usd"], 10), "DERIVED_CONSISTENT", "spread pips x ticket pip value")
    notional = spec["ticket_quantity_lots"] * spec["lot_size_index_units"] * spec["ticket_ask"]
    lev = notional / spec["ticket_indicative_buy_margin_usd"]
    out["implied_margin_leverage"] = (round(lev), "CONSISTENCY_FLAG",
                                      f"notional {notional:.1f} USD over indicative margin {spec['ticket_indicative_buy_margin_usd']} USD implies about 1:{round(lev)}; unusually high, owner to verify the margin figure and the account's leverage")
    return out


def records():
    """All evidence rows (field, value, status, note) for the owner's specification, plus the explicit unverified items."""
    rows = [(k, v, "OWNER_SCREENSHOT", "") for k, v in OBSERVED.items()]
    rows += [(k, v, s, n) for k, (v, s, n) in consistency().items()]
    rows.append(("spread_baseline_price_units", round(BASELINE_SPREAD_PIPS * PIP, 10), "PROVISIONAL_BASELINE",
                 "one-pip spread from a single order-ticket observation (time not stated); research baseline only"))
    for pips in STRESS_SPREAD_PIPS:
        rows.append((f"stress_spread_{pips}_pips", round(pips * PIP, 10), "HYPOTHETICAL_SCENARIO", "not an observation"))
    for pips in SLIPPAGE_PIPS_PER_SIDE:
        rows.append((f"adverse_slippage_{pips}_pips_per_side", round(pips * PIP, 10), "HYPOTHETICAL_SCENARIO", "not an observation"))
    for item, note in (("account_specifications", "account-specific leverage, currency, spreads and conditions not yet checked"),
                       ("volume_step", "minimum and maximum quantity are known; the quantity increment was not supplied"),
                       ("swap_convention_and_timezone", "-1% long/short with swap time 05:59: basis (per day or per year, notional or margin) and the time zone are not stated"),
                       ("spread_distribution", "one observation only; spread can vary with time and volatility"),
                       ("feed_identity", "the Deriv public stpRNG candles are consistent with the cTrader price level and tick, but identity with the cTrader quote stream is not proven; "
                                         "FIX symbol id 270 is not assumed to be the cTrader Open API symbol id")):
        rows.append((item, None, "UNVERIFIED", note))
    return rows


# ---- cTrader parity evidence (owner-reported, Dec 10 2026). It is evidence about SIGNAL logic on one dataset, kept apart from the execution items above:
# it uses its own status (never 'VERIFIED') and its own fields, so it can never satisfy REQUIRED_VERIFICATIONS or open an execution gate.
PARITY_SOURCE = "owner-reported cTrader logs reviewed with compare_bars.py / compare_signals.py, 2026-12-10"
PARITY_STATUS = "PARITY_VERIFIED_SCOPED"
PARITY_SCOPE = {"symbol": SYMBOL, "provider": "DERIV_PUBLIC", "timeframe_seconds": 300, "first_bar_open_utc": "2026-12-06T00:00:00Z",
                "last_scope_bar_open_utc": "2026-12-09T10:40:00Z", "scope_bars": 993, "run_out_bars": 159, "sha256_of_scope_ohlc_rows":
                "f391bbf1881846ab0c3c13973cd6c38137720de5ba1fcf5e517601497a60d042", "warmup_bars_excluded": 200, "offset_minutes": 0}
PARITY_CANDLES = {"scope_matched": 993, "scope_total": 993, "run_out_matched": 159, "run_out_total": 159, "total_matched": 1152, "total_total": 1152}
PARITY_RESULTS = {"ema_cross": ((8, 21), 49), "rsi_revert": ((25, 75), 16), "donchian_break": ((20,), 103), "band_revert": ((1.5,), 220), "momentum": ((6,), 471)}
PARITY_NOT_COVERED = (("ctrader_sl_tp_numeric_parity", "stop-loss and take-profit distances were not compared; only signal timestamps and directions"),
                      ("ctrader_execution_parity", "no order was placed (ExecuteOrders=False); fills, spread, slippage, volume and swap were not tested"),
                      ("ctrader_profitability", "parity says nothing about profitability"))


def parity_records():
    """(field, value, status, note). Scoped to the dataset and parameter sets above; never reused for another dataset or parameter set."""
    rows = [("ctrader_candle_reconstruction", {**PARITY_CANDLES, "scope": PARITY_SCOPE}, PARITY_STATUS,
             "exact OHLC reconstruction of the carrier CSV at offset 0; scope = the original 993 candles plus 159 genuine run-out candles"),
            ("ctrader_cbot_compile", {"cbots": sorted(PARITY_RESULTS), "execute_orders": False}, PARITY_STATUS, "owner-confirmed builds; ExecuteOrders=False throughout")]
    for tpl, (params, n) in PARITY_RESULTS.items():
        rows.append((f"ctrader_signal_parity:{tpl}", {"params": list(params), "matched": n, "total": n, "mismatch_fraction": 0.0, "scope": PARITY_SCOPE}, PARITY_STATUS,
                     "signal timestamps and directions after the 200-bar warm-up on the native cTrader indicators; not feed identity, SL/TP, execution or profitability"))
    rows += [(f, None, "UNVERIFIED", note) for f, note in PARITY_NOT_COVERED]
    return rows


def parity_for(candidate):
    """Does scoped signal-parity evidence apply to this exact template AND parameter set? It never applies to anything else."""
    hit = PARITY_RESULTS.get(getattr(candidate, "template", None))
    ok = bool(hit) and tuple(hit[0]) == tuple(candidate.params)
    return {"scoped_signal_parity": PARITY_STATUS if ok else "NOT_VERIFIED_FOR_THESE_PARAMETERS",
            "scope": PARITY_SCOPE if ok else None,
            "not_covered": ["broker feed identity", "SL/TP numerical parity", "execution parity", "profitability", "supervised-demo eligibility"]}


# ---- Deriv support reply (relayed by the owner, Dec 10 2026). Support statements are NOT terminal measurements and never become VERIFIED here:
# they use their own statuses and cannot satisfy REQUIRED_VERIFICATIONS. The earlier append-only rows (including the implied-leverage flag) are left as they are.
SUPPORT_SOURCE = "Deriv support reply relayed by the owner, 2026-12-10 (refs: deriv.com/trading-specifications; developers.deriv.com/llms/active-symbols.md; developers.deriv.com/llms/ticks-history.md)"
SUPPORT_ON = "2026-12-10"
SUPPORT_REFERENCES = ("https://deriv.com/trading-specifications", "https://developers.deriv.com/llms/active-symbols.md", "https://developers.deriv.com/llms/ticks-history.md")


def support_records():
    pip = 0.1
    lots, units, ask, rate, lev = 0.1, 10, 7310.1, -1.0, 10000
    margin = round(lots * units * ask / lev, 5)
    swap_day = round(lots * units * ask * (rate / 100) / 360, 5)
    return [
        ("volume_increment_0_01_lots", 0.01, "SUPPORT_NOT_CONFIRMED", "the 0.01-lot increment the owner observed is not confirmed by published specifications; volume_step stays UNVERIFIED"),
        ("account_leverage", "1:10000", "TERMINAL_OBSERVED_NOT_CONFIRMED", "terminal-observed on the account; not independently confirmed as the instrument-specific leverage"),
        ("margin_formula", "volume x contract size x asset price / leverage", "SUPPORT_REPORTED", "support: observed margin is consistent with this formula"),
        ("margin_formula_check_usd_0_1_lot", margin, "DERIVED_CONSISTENT", f"0.1 lot x 10 units x {ask} / {lev} = {margin}; the ticket showed 0.73 (consistent; relies on the unconfirmed 1:10000)"),
        ("swap_formula", "volume x contract size x asset price x (swap rate / 100) / 360", "SUPPORT_REPORTED", "documented formula (per day, notional-based, 360-day year); rate field is a percent"),
        ("swap_per_day_usd_0_1_lot_at_ticket_ask", swap_day, "DERIVED_NOT_VERIFIED", f"formula with rate {rate}, ask {ask}; one price only, price varies; weekend/triple-day handling not stated; not a terminal measurement"),
        ("rollover_current_utc", "21:59", "SUPPORT_REPORTED", "current rollover; summer change below"),
        ("rollover_summer_utc", "20:59", "SUPPORT_REPORTED", "changes to 20:59 UTC on 2027-03-14"),
        ("rollover_summer_change_date", "2027-03-14", "SUPPORT_REPORTED", ""),
        ("swap_time_0559_vs_rollover_2159_utc", "8h offset", "DERIVED_NOT_VERIFIED", "the owner's screenshot swap time 05:59 equals 21:59 UTC only if the terminal displays UTC+8; the terminal time zone is not stated in the evidence"),
        ("spread_1_pip_fixed", None, "SUPPORT_NOT_CONFIRMED", "the observed 1-pip spread is not confirmed as fixed"),
        ("historical_spread_distribution", None, "SUPPORT_UNAVAILABLE", "not available from the published documentation support reviewed; must be observed live (QuorumSpreadMonitor)"),
        ("public_api_underlying_symbol", None, "UNVERIFIED", "exact Deriv public API underlying_symbol not confirmed by support"),
        ("ctrader_open_api_symbol_identifier", None, "UNVERIFIED", "exact cTrader Open API symbol identifier not confirmed; FIX id 270 is not assumed to be it"),
        ("public_api_ctrader_feed_equivalence", None, "UNVERIFIED", "equivalence of the public API and the cTrader feed remains unverified"),
    ]


SCHEMA = [
    """CREATE TABLE IF NOT EXISTS lab_instrument_evidence(
        evidence_id TEXT PRIMARY KEY, symbol TEXT NOT NULL, field TEXT NOT NULL, value TEXT, status TEXT NOT NULL, source TEXT NOT NULL,
        observed_on TEXT, note TEXT, recorded_at INTEGER NOT NULL, recorded_by TEXT NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS lab_instrument_evidence_sym ON lab_instrument_evidence(symbol, field)",
    "CREATE TRIGGER IF NOT EXISTS lab_instrument_evidence_no_update BEFORE UPDATE ON lab_instrument_evidence BEGIN SELECT RAISE(ABORT,'instrument evidence is append-only'); END",
    "CREATE TRIGGER IF NOT EXISTS lab_instrument_evidence_no_delete BEFORE DELETE ON lab_instrument_evidence BEGIN SELECT RAISE(ABORT,'instrument evidence is append-only'); END",
]


def _id(field, value, status):
    return hashlib.sha256(f"{SYMBOL}|{field}|{json.dumps(value)}|{status}|{SOURCE}".encode()).hexdigest()[:24]


def seed(backend, now):
    """Idempotent: append the owner's evidence once, and set the provisional research cost only if no cost is recorded yet.
    Returns the number of evidence rows newly appended. Never overwrites an existing cost or any evidence."""
    for sql in SCHEMA:
        backend.query(sql)
    added = 0
    for field, value, status, note in records():
        eid = _id(field, value, status)
        if backend.query("SELECT 1 FROM lab_instrument_evidence WHERE evidence_id=?", [eid]):
            continue
        backend.query("INSERT INTO lab_instrument_evidence VALUES (?,?,?,?,?,?,?,?,?,?)",
                      [eid, SYMBOL, field, json.dumps(value), status, SOURCE, OBSERVED_ON, note, int(now), "runner-seed"])
        added += 1
    for field, value, status, note in parity_records():
        eid = hashlib.sha256(f"{SYMBOL}|{field}|{json.dumps(value, sort_keys=True)}|{status}|{PARITY_SOURCE}".encode()).hexdigest()[:24]
        if backend.query("SELECT 1 FROM lab_instrument_evidence WHERE evidence_id=?", [eid]):
            continue
        backend.query("INSERT INTO lab_instrument_evidence VALUES (?,?,?,?,?,?,?,?,?,?)",
                      [eid, SYMBOL, field, json.dumps(value, sort_keys=True), status, PARITY_SOURCE, "2026-12-10", note, int(now), "runner-seed"])
        added += 1
    for field, value, status, note in support_records():
        eid = hashlib.sha256(f"{SYMBOL}|{field}|{json.dumps(value, sort_keys=True)}|{status}|{SUPPORT_SOURCE}".encode()).hexdigest()[:24]
        if backend.query("SELECT 1 FROM lab_instrument_evidence WHERE evidence_id=?", [eid]):
            continue
        backend.query("INSERT INTO lab_instrument_evidence VALUES (?,?,?,?,?,?,?,?,?,?)",
                      [eid, SYMBOL, field, json.dumps(value, sort_keys=True), status, SUPPORT_SOURCE, SUPPORT_ON, note, int(now), "runner-seed"])
        added += 1
    from . import step_index_terminal
    added += step_index_terminal.seed(backend, now)
    if not backend.query("SELECT 1 FROM lab_control WHERE k=?", ["cost:" + SYMBOL]):
        backend.query("INSERT INTO lab_control(k,v,updated_at,updated_by) VALUES (?,?,?,?)",
                      ["cost:" + SYMBOL, str(round(BASELINE_SPREAD_PIPS * PIP, 10)), int(now), "owner-evidence:2026-12-09 (provisional)"])
    return added


def scope_for(backend, artifact_id):
    """(symbol, provider, account_profile) of a candidate, or None when ANY part cannot be established. The profile is the one the owner bound to the
    strategy ('strategy_profile:<artifact_id>', the same binding instrument_for uses). Never inferred, never defaulted."""
    try:
        r = backend.query("SELECT symbol,provider,root_id FROM lab_strategies WHERE artifact_id=?", [artifact_id])
        pr = backend.query("SELECT v FROM lab_control WHERE k=?", ["strategy_profile:" + artifact_id])
        if not pr and r and r[0]["root_id"] and r[0]["root_id"] != artifact_id:      # a challenger inherits the account context of its lineage root
            pr = backend.query("SELECT v FROM lab_control WHERE k=?", ["strategy_profile:" + r[0]["root_id"]])
    except Exception:
        return None
    profile = (pr[0]["v"] or "").strip() if pr else ""
    if not r or not r[0]["symbol"] or not r[0]["provider"] or not profile or ":" in profile:
        return None
    return r[0]["symbol"], r[0]["provider"], profile


def _scoped_fields(backend, symbol, provider, profile):
    """Required items with a VERIFIED row whose recorded scope is exactly this symbol + provider (+ account profile when one is given).
    VERIFIED rows without a recorded scope (written before scoping existed) never apply: applicability cannot be established, so they fail closed."""
    rows = backend.query("SELECT field,note FROM lab_instrument_evidence WHERE symbol=? AND status='VERIFIED'", [symbol])
    have, unscoped = set(), 0
    for r in rows:
        try:
            sc = json.loads(r["note"])["scope"]
            ok = sc["symbol"] == symbol and sc["provider"] == provider and (profile is None or sc["profile"] == profile)
        except Exception:
            unscoped += 1
            continue
        if ok:
            have.add(r["field"])
    return have, unscoped


def execution_status(backend, symbol=SYMBOL, provider=None, profile=None):
    """{'provisional': bool, 'verified': bool, 'missing': [...]}. Verified only when every required item has a VERIFIED row recorded for THIS provider
    (and, when given, THIS account profile). Without a provider the applicability cannot be established and nothing is verified (fail closed)."""
    req = required_for(symbol)
    if not provider:
        return {"verified": False, "provisional": True, "missing": list(req), "reason": "PROVIDER_NOT_ESTABLISHED"}
    try:
        have, unscoped = _scoped_fields(backend, symbol, provider, profile)
    except Exception:
        return {"verified": False, "provisional": True, "missing": list(req), "reason": "EVIDENCE_UNREADABLE"}
    missing = [f for f in req if f not in have]
    out = {"verified": not missing, "provisional": bool(missing), "missing": missing}
    if unscoped:
        out["unscoped_verified_rows_ignored"] = unscoped
    return out


def execution_status_for(backend, artifact_id):
    """Execution status of one candidate: its exact symbol, provider and account profile. Fails closed when any of them is unknown."""
    sc = scope_for(backend, artifact_id)
    if sc is None:
        return {"verified": False, "provisional": True, "missing": [], "reason": "CANDIDATE_SCOPE_NOT_ESTABLISHED"}
    return execution_status(backend, sc[0], sc[1], sc[2])


def record_verification(backend, field, value, source, now, *, recorded_by, provider, profile, symbol=SYMBOL):
    """Append a VERIFIED row for one required item, scoped to a provider and an account profile. Needs a named source, recorder, provider and profile;
    nothing is inferred or auto-verified, and evidence for one provider can never satisfy another."""
    if field not in REQUIRED_VERIFICATIONS:
        raise ValueError(f"unknown verification item: {field}")
    if not str(source).strip() or not str(recorded_by).strip():
        raise ValueError("a verification needs a source and a recorder")
    if not str(provider).strip() or not str(profile).strip() or ":" in str(profile):
        raise ValueError("a verification needs the provider and the account profile it applies to")
    for sql in SCHEMA:
        backend.query(sql)
    scope = {"symbol": symbol, "provider": str(provider).strip(), "profile": str(profile).strip()}
    eid = hashlib.sha256(f"{symbol}|{field}|{json.dumps(value)}|VERIFIED|{source}|{now}|{json.dumps(scope, sort_keys=True)}".encode()).hexdigest()[:24]
    backend.query("INSERT INTO lab_instrument_evidence VALUES (?,?,?,?,?,?,?,?,?,?)",
                  [eid, symbol, field, json.dumps(value), "VERIFIED", str(source), None, json.dumps({"scope": scope, "text": "owner/operator supplied verification"}, sort_keys=True), int(now), str(recorded_by)])
    return eid
