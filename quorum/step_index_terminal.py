"""Live terminal evidence for Step Index, read by the owner's QuorumStepIndexSpec and QuorumSpreadMonitor on a Deriv cTrader DEMO account, 2026-12-10.

Kept apart from the screenshot and support-reply evidence in step_index_spec. Append-only, idempotent, scoped:
  TERMINAL_OBSERVED_LIVE  a property the running terminal reported (demo account, Account.IsLive=False)
  DERIVED_CONSISTENT      computed here from observed fields and equal to what the terminal reported
  LIVE_SMOKE_TEST         a live observation far too short to describe a distribution
  VERIFIED                written only for the two items the terminal evidence settles (volume_step, account_specifications), with their scope in the note
Pending and NOT settled here: swap_convention_and_timezone, spread_distribution, feed_identity. All five items are still required, so no gate opens.
"""
import hashlib
import json

from . import step_index_spec as spec

SYMBOL = spec.SYMBOL
SOURCE = "owner-run QuorumStepIndexSpec and QuorumSpreadMonitor, Deriv cTrader DEMO account (Account.IsLive=False), 2026-12-10"
OBSERVED_ON = "2026-12-10"

TERMINAL = {
    "broker": "Deriv", "account_is_live": False, "account_precise_leverage": 10000, "account_stop_out_level": 50,
    "pip_size": 0.1, "pip_value_per_unit_usd": 0.1, "tick_size": 0.1, "tick_value_per_unit_usd": 0.1, "lot_size_units": 10,
    "volume_in_units_min": 1, "volume_in_units_max": 1000, "volume_in_units_step": 0.1,
    "derived_min_lots": 0.1, "derived_max_lots": 100, "derived_volume_step_lots": 0.01,
    "commission": 0, "commission_type": "UsdPerMillionUsdVolume", "swap_long": -1, "swap_short": -1, "swap_calculation_type": "Percentage",
    "swap_3_days_rollover": None, "trading_mode": "FullAccess", "terminal_margin_estimate_0_1_lot_usd": 0.73, "owner_calculated_margin_0_1_lot_usd": 0.73021,
}
SPREAD_SMOKE = {"duration_seconds": 78, "samples": 80, "min_pips": 1, "median_pips": 1, "mean_pips": 1, "p95_pips": 1, "p99_pips": 1, "max_pips": 1, "histogram": {"1": 80}}


def reconcile():
    """Cross-check the terminal fields against each other and against the Quorum execution model. Returns [(field, value, status, note)]."""
    t = TERMINAL
    out = []
    lots = lambda u: round(u / t["lot_size_units"], 10)
    out.append(("min_lots_from_units", lots(t["volume_in_units_min"]), "DERIVED_CONSISTENT" if lots(t["volume_in_units_min"]) == t["derived_min_lots"] else "CONSISTENCY_FLAG", "min units / lot size; also equals the 2026-12-09 screenshot minimum quantity"))
    out.append(("max_lots_from_units", lots(t["volume_in_units_max"]), "DERIVED_CONSISTENT" if lots(t["volume_in_units_max"]) == t["derived_max_lots"] else "CONSISTENCY_FLAG", "max units / lot size; also equals the screenshot maximum quantity"))
    out.append(("volume_step_lots_from_units", lots(t["volume_in_units_step"]), "DERIVED_CONSISTENT" if lots(t["volume_in_units_step"]) == t["derived_volume_step_lots"] else "CONSISTENCY_FLAG", "step units / lot size"))
    pv_lot = round(t["pip_value_per_unit_usd"] * t["lot_size_units"], 10)
    out.append(("pip_value_per_lot_usd", pv_lot, "DERIVED_CONSISTENT" if abs(pv_lot * 0.1 - spec.OBSERVED["ticket_pip_value_usd"]) < 1e-9 else "CONSISTENCY_FLAG", "pip value per unit x lot size; 0.1 lot equals the screenshot ticket's pip value"))
    out.append(("pip_size_equals_execution_model_pip", t["pip_size"], "DERIVED_CONSISTENT" if t["pip_size"] == spec.PIP == t["tick_size"] else "CONSISTENCY_FLAG", "terminal pip size and tick size equal step_index_spec.PIP, the unit of every Quorum cost and stop"))
    out.append(("baseline_spread_cost_per_0_1_lot_usd", round(spec.BASELINE_SPREAD_PIPS * t["pip_value_per_unit_usd"] * t["lot_size_units"] * 0.1, 10), "DERIVED_CONSISTENT",
                "1 pip x pip value x 0.1 lot; Quorum charges the spread in price units (1 pip = 0.1), independent of lot size, so volume step does not change the research cost model"))
    out.append(("min_stop_price_from_8_pips", spec.MIN_STOP_PRICE, "DERIVED_CONSISTENT", "8 pips x 0.1 = 0.8 price units: the floor the Quorum candidates use; the minimum stop itself was not re-read from the terminal in this run"))
    implied_ask = round(t["owner_calculated_margin_0_1_lot_usd"] * t["account_precise_leverage"] / (0.1 * t["lot_size_units"]), 2)
    out.append(("implied_ask_from_owner_margin_calc", implied_ask, "DERIVED_NOT_VERIFIED", "0.73021 x 10000 / 1 unit; the ask price used is implied, not logged"))
    out.append(("margin_terminal_vs_formula_agree_at_2dp", round(t["owner_calculated_margin_0_1_lot_usd"], 2) == t["terminal_margin_estimate_0_1_lot_usd"], "DERIVED_CONSISTENT",
                "formula margin (units x ask / account leverage) rounds to the terminal estimate 0.73; this shows the terminal margin follows the account leverage figure for this instrument at this volume"))
    out.append(("swap_calculation_type_vs_support", t["swap_calculation_type"], "DERIVED_NOT_VERIFIED", "Percentage is compatible with the support-documented formula (rate/100); the formula, day-count and rollover time zone remain pending"))
    return out


def records():
    rows = [(k, v, "TERMINAL_OBSERVED_LIVE", "") for k, v in TERMINAL.items()]
    rows += reconcile()
    rows.append(("leverage_scope", "account-level only", "DERIVED_NOT_VERIFIED",
                 "Account.PreciseLeverage is the ACCOUNT figure on a DEMO account. Instrument-specific or dynamic leverage was not reported (Symbol.DynamicLeverage absent from the owner's summary), and a live account may differ. No instrument-specific leverage is assumed."))
    rows.append(("spread_live_smoke_test", SPREAD_SMOKE, "LIVE_SMOKE_TEST", "78 s, 80 samples, all 1 pip: a live smoke test, NOT a distribution; the 1-pip spread is still not confirmed as fixed"))
    for item, note in (("spread_distribution", "pending: needs at least 24 hours (ideally a week) of live observation"),
                       ("swap_convention_and_timezone", "pending: the formula, day-count and rollover time zone are support-reported only; no swap was measured"),
                       ("feed_identity", "pending: native cTrader feed export compared with Deriv public API candles")):
        rows.append((item + "_status", None, "UNVERIFIED", note))
    return rows


PUBLIC_DOCS_SOURCE = "Deriv public pages read by Quorum, 2026-12-10: deriv.com/trading-calculators/swap-calculator; blog.deriv.com/blog/weekend-swap-free-trading-synthetic-indices (and deriv.be mirror, 2025-11-21); deriv.com/trading-specifications (no Step Index row visible)"


def public_doc_records():
    """What Deriv's own public pages say about swap and rollover. Corroborates the support reply; none of it is a measurement, so nothing here is VERIFIED."""
    return [
        ("public_swap_formula", "Swap = (lots x contract size x rollover price) x (swap rate / 100) / 360 x QTE/USD", "PUBLIC_DOCS_CONSISTENT",
         "matches the support formula; the price is the ROLLOVER price (the last price of the day before the swap is processed), not the ask; QTE/USD is 1 for a USD-quoted index"),
        ("public_rollover_time_gmt", "20:59 or 21:59 GMT (summer or winter)", "PUBLIC_DOCS_CONSISTENT", "matches support: 21:59 UTC now, 20:59 UTC from 2027-03-14"),
        ("public_weekend_swap_free_synthetics", "no swap from Friday 21:59 GMT to Monday 21:59 GMT", "PUBLIC_DOCS_CONSISTENT",
         "stated for all Synthetic Indices on Deriv MT5 and Deriv cTrader; consistent with the screenshot's weekend swaps = disabled; a Step Index-specific statement was not seen"),
        ("public_page_conflict", "one generic swap FAQ says swaps are normally charged at 00:00 GMT", "CONFLICTING_GENERIC_PAGE", "not instrument-specific and contradicted by the calculator, the blog and support; recorded, not relied on"),
        ("trading_specifications_page_step_index_row", None, "NOT_FOUND", "the public specifications page showed no Step Index row (first 10 of 70 rows visible), so no published Step Index swap rate, spread or volume step was found"),
        ("terminal_swap_time_display_zone", "05:59 shown; 21:59 UTC would display as 05:59 only in UTC+8", "UNVERIFIED",
         "the owner's own zone is UTC+8 (Asia/Manila) but the cTrader display time zone setting was not reported; no swap charge has been observed on a position"),
    ]


def verification_rows():
    """The only VERIFIED rows this evidence supports, each scoped in its note."""
    t = TERMINAL
    return [("volume_step", {"step_lots": t["derived_volume_step_lots"], "step_units": t["volume_in_units_step"], "min_lots": t["derived_min_lots"], "max_lots": t["derived_max_lots"]},
             "VERIFIED from the terminal's own symbol properties on a DEMO account; Deriv support did not confirm the 0.01 increment from published specifications"),
            ("account_specifications", {"is_live": False, "leverage_account_level": t["account_precise_leverage"], "stop_out_level": t["account_stop_out_level"], "lot_size_units": t["lot_size_units"],
                                        "commission": t["commission"], "commission_type": t["commission_type"], "swap_percent": [t["swap_long"], t["swap_short"]], "trading_mode": t["trading_mode"]},
             "VERIFIED for this DEMO account only; leverage is the account figure, not instrument-specific or dynamic leverage; live-account conditions not checked")]


def _id(field, value, status, source):
    return hashlib.sha256(f"{SYMBOL}|{field}|{json.dumps(value, sort_keys=True)}|{status}|{source}".encode()).hexdigest()[:24]


def seed(backend, now):
    """Idempotent and append-only; returns the number of rows newly appended."""
    for sql in spec.SCHEMA:
        backend.query(sql)
    items = [(f, v, s, n, "runner-seed") for f, v, s, n in records()] + [(f, v, "VERIFIED", n, "owner-terminal-evidence") for f, v, n in verification_rows()]
    items += [(f, v, s_, n, "runner-seed") for f, v, s_, n in public_doc_records()]
    added = 0
    for field, value, status, note, by in items:
        source = PUBLIC_DOCS_SOURCE if status in ("PUBLIC_DOCS_CONSISTENT", "CONFLICTING_GENERIC_PAGE", "NOT_FOUND") or field == "terminal_swap_time_display_zone" else SOURCE
        eid = _id(field, value, status, source)
        if backend.query("SELECT 1 FROM lab_instrument_evidence WHERE evidence_id=?", [eid]):
            continue
        backend.query("INSERT INTO lab_instrument_evidence VALUES (?,?,?,?,?,?,?,?,?,?)", [eid, SYMBOL, field, json.dumps(value, sort_keys=True), status, source, OBSERVED_ON, note, int(now), by])
        added += 1
    return added
