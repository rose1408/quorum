"""Step Index execution model (research only; no orders). Every number comes from quorum.step_index_spec.

Sizing is checked against the owner-supplied min/max volume only. The volume STEP is unverified, so sizes are reported as
PROVISIONAL and never as executable.
"""
from . import step_index_spec as spec

LOT_UNITS = 10
MIN_LOTS, MAX_LOTS, ASSUMED_STEP_LOTS = 0.1, 100.0, 0.1
PIP_VALUE_PER_LOT_USD = LOT_UNITS * spec.PIP          # 1.0, consistent with the owner's ticket (0.10 USD at 0.1 lot)


def check_size(lots, verified_step=None):
    """Return (ok, status, reason). ok means within the owner-supplied range. Status is PROVISIONAL unless a verified step is supplied."""
    if lots < MIN_LOTS or lots > MAX_LOTS:
        return False, "REFUSED", "outside the owner-supplied 0.1..100 lot range"
    step = verified_step or ASSUMED_STEP_LOTS
    n = lots / step
    if abs(n - round(n)) > 1e-9:
        return False, "REFUSED", f"not a multiple of the {'verified' if verified_step else 'assumed'} step {step}"
    return True, ("VERIFIED_STEP" if verified_step else "PROVISIONAL_STEP"), "ok"


def check_stops(entry, stop, target):
    """Enforce the 8-pip minimum SL/TP distance (0.8 price units). Returns the list of violations."""
    out = []
    for name, px in (("stop", stop), ("target", target)):
        if abs(px - entry) < spec.MIN_STOP_PRICE - 1e-9:
            out.append(f"{name} closer than {spec.MIN_STOP_PIPS} pips")
    return out


def trade_cost_usd(lots, spread_pips=spec.BASELINE_SPREAD_PIPS, slippage_pips_per_side=0.0):
    """Round-trip spread plus adverse slippage in USD. Commission is 0.00 per the owner's screenshot."""
    return round(lots * PIP_VALUE_PER_LOT_USD * (spread_pips + 2 * slippage_pips_per_side), 10)


def scenarios(lots):
    """Baseline observation plus HYPOTHETICAL stresses. None is a forecast."""
    out = {"baseline_observed_1_pip": trade_cost_usd(lots)}
    for sp in spec.STRESS_SPREAD_PIPS:
        out[f"spread_{sp}_pips_hypothetical"] = trade_cost_usd(lots, sp)
    for sl in spec.SLIPPAGE_PIPS_PER_SIDE:
        out[f"slippage_{sl}_pips_per_side_hypothetical"] = trade_cost_usd(lots, spec.BASELINE_SPREAD_PIPS, sl)
    return out


def swap_modelled(verified):
    """Overnight positions are modelled only after the swap basis and timezone are VERIFIED."""
    return "swap_convention_and_timezone" in verified
