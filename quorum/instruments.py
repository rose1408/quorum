"""Account-currency loss estimates for research/paper lots, never order authorization."""
from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import Decimal, ROUND_FLOOR


@dataclass(frozen=True)
class Instrument:
    symbol: str
    source: str
    currency: str
    observed_at: int
    tick_size: float
    tick_loss: float  # conservative account-currency loss per tick per lot
    contract_size: float
    min_lot: float
    max_lot: float
    lot_step: float
    terminal_calculation_confirmed: bool = False

    def validate(self, now, max_age=300):
        if (not self.symbol or not self.currency or self.source != "mt5_demo"
                or not self.terminal_calculation_confirmed or not 0 <= now-self.observed_at <= max_age):
            raise ValueError("instrument evidence missing, stale or not terminal-confirmed")
        if not all(math.isfinite(v) and v > 0 for v in
                   (self.tick_size,self.tick_loss,self.contract_size,self.min_lot,self.max_lot,self.lot_step)):
            raise ValueError("invalid instrument values")
        if self.min_lot > self.max_lot:
            raise ValueError("invalid volume limits")


def model_lots(instrument, *, symbol, currency, now, equity, risk_fraction, entry, stop,
               adverse_price_buffer, fees_per_lot, remaining_budget):
    """Budget stop distance plus adverse price/cost allowance; not a guaranteed maximum loss.
    Fees must include estimated round-trip commission and financing in account currency.
    """
    instrument.validate(now)
    if instrument.symbol != symbol or instrument.currency != currency:
        raise ValueError("instrument or currency mismatch")
    vals = (equity,risk_fraction,entry,stop,adverse_price_buffer,fees_per_lot,remaining_budget)
    if not all(math.isfinite(v) for v in vals) or not (equity>0 and 0<risk_fraction<=1 and
            entry>0 and stop>0 and entry!=stop and adverse_price_buffer>=0 and fees_per_lot>=0 and remaining_budget>0):
        raise ValueError("invalid monetary risk inputs")
    distance = abs(entry-stop)+adverse_price_buffer
    loss_per_lot = distance / instrument.tick_size * instrument.tick_loss + fees_per_lot
    budget = min(equity*risk_fraction,remaining_budget)
    step = Decimal(str(instrument.lot_step))
    raw = Decimal(str(min(budget/loss_per_lot,instrument.max_lot)))
    lots = float((raw/step).to_integral_value(rounding=ROUND_FLOOR)*step)
    if lots < instrument.min_lot or lots * loss_per_lot > budget:
        return {"lots":0.0,"modeled_loss":0.0,"status":"blocked","orders_enabled":False}
    return {"lots":lots,"modeled_loss":lots*loss_per_lot,"currency":currency,
            "status":"paper_estimate_only","orders_enabled":False}
