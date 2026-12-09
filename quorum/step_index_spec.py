"""Owner-supplied Deriv cTrader Step Index specification, kept as append-only evidence with explicit provenance.

Source: the owner's screenshots of the Deriv cTrader application, stated by the owner on 2026-12-09. The screenshots themselves are
not stored in the repository; the values below are the owner's transcription. Nothing here was read from a broker API.

Every field carries a status:
  OWNER_SCREENSHOT      shown directly in the owner's screenshots
  DERIVED_CONSISTENT    computed here from screenshot fields and equal to what the screenshots show
  CONSISTENCY_FLAG      computed here and NOT consistent with common sense or another field; needs the owner to verify
  PROVISIONAL_BASELINE  used for research only, from a single observation
  UNVERIFIED            required before supervised demo eligibility and not yet established
  VERIFIED              only ever written after an account-specific check; never written by this module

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
    if not backend.query("SELECT 1 FROM lab_control WHERE k=?", ["cost:" + SYMBOL]):
        backend.query("INSERT INTO lab_control(k,v,updated_at,updated_by) VALUES (?,?,?,?)",
                      ["cost:" + SYMBOL, str(round(BASELINE_SPREAD_PIPS * PIP, 10)), int(now), "owner-evidence:2026-12-09 (provisional)"])
    return added


def execution_status(backend, symbol=SYMBOL):
    """{'provisional': bool, 'verified': bool, 'missing': [...]}. Verified only when every required item has a VERIFIED row."""
    try:
        rows = backend.query("SELECT field FROM lab_instrument_evidence WHERE symbol=? AND status='VERIFIED'", [symbol])
    except Exception:
        rows = []
    have = {r["field"] for r in rows}
    missing = [f for f in REQUIRED_VERIFICATIONS if f not in have]
    return {"verified": not missing, "provisional": bool(missing), "missing": missing}


def record_verification(backend, field, value, source, now, *, recorded_by):
    """Append a VERIFIED row for one required item. Needs a named source and a named recorder; nothing is inferred or auto-verified."""
    if field not in REQUIRED_VERIFICATIONS:
        raise ValueError(f"unknown verification item: {field}")
    if not str(source).strip() or not str(recorded_by).strip():
        raise ValueError("a verification needs a source and a recorder")
    for sql in SCHEMA:
        backend.query(sql)
    eid = hashlib.sha256(f"{SYMBOL}|{field}|{json.dumps(value)}|VERIFIED|{source}|{now}".encode()).hexdigest()[:24]
    backend.query("INSERT INTO lab_instrument_evidence VALUES (?,?,?,?,?,?,?,?,?,?)",
                  [eid, SYMBOL, field, json.dumps(value), "VERIFIED", str(source), None, "owner/operator supplied verification", int(now), str(recorded_by)])
    return eid
