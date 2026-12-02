from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

from ..backtest import NO_COSTS, CostModel, cost_r
from ..types import Proposal, Side, Verdict, Vote


@dataclass(frozen=True)
class ExistingExposure:
    symbol: str
    side: Side
    modeled_loss: float  # in account currency, supplied by the account owner


@dataclass
class AccountState:
    equity: float
    daily_pnl: float = 0.0
    open_positions: int = 0
    kill_switch: bool = False
    peak_equity: Optional[float] = None
    consecutive_losses: int = 0
    existing_risk: Optional[float] = None  # monetary loss reserved for existing positions
    exposures: tuple = ()  # ExistingExposure records; no inference from count alone

    def reconciled_risk(self) -> Optional[float]:
        if not isinstance(self.open_positions, int) or self.open_positions < 0:
            return None
        if self.open_positions != len(self.exposures):
            return None
        if any(not isinstance(x, ExistingExposure) or not x.symbol or not isinstance(x.side, Side)
               or not math.isfinite(x.modeled_loss) or x.modeled_loss < 0 for x in self.exposures):
            return None
        total = sum(x.modeled_loss for x in self.exposures)
        if self.existing_risk is not None:
            if not math.isfinite(self.existing_risk) or not math.isclose(total, self.existing_risk, abs_tol=1e-8):
                return None
        return total


@dataclass(frozen=True)
class RiskLimits:
    risk_per_trade: float = 0.01   # fraction of equity risked per trade
    max_daily_loss: float = 0.03   # fraction of equity
    max_drawdown: float = 0.10     # fraction below peak equity
    max_consecutive_losses: int = 4
    max_open_positions: int = 1
    min_reward_risk: float = 1.5
    max_cost_r: float = 0.25       # costs may not eat more than this share of the risk
    max_notional_multiple: Optional[float] = None  # cap on size * entry vs equity, off by default
    min_size: Optional[float] = None   # smallest tradable size on the broker, in units of the instrument
    gap_buffer: float = 0.0  # extra adverse price movement budget, not a guaranteed stop
    size_step: Optional[float] = None  # sizes come in multiples of this; rounded down so risk is never exceeded


class RiskManager:
    """Owns position size and the hard limits. Hard-coded rules, never AI-decided. Can always say no."""

    name = "risk_manager"

    def __init__(self, limits: RiskLimits = RiskLimits()):
        self.limits = limits

    def review(self, p: Proposal, account: AccountState, costs: CostModel = NO_COSTS) -> Verdict:
        L = self.limits
        no = lambda why: Verdict(self.name, Vote.REJECT, why)
        values = (account.equity, account.daily_pnl, L.risk_per_trade, L.max_daily_loss,
                  L.max_drawdown, L.max_cost_r, L.gap_buffer, p.entry, p.stop,
                  costs.spread, costs.slippage, costs.fee, costs.overnight_pct, costs.news_multiplier)
        if not all(math.isfinite(v) for v in values):
            return no("non-finite risk inputs")
        if not (0 < L.risk_per_trade <= 1 and 0 < L.max_daily_loss <= 1
                and 0 < L.max_drawdown <= 1 and L.max_cost_r >= 0 and L.gap_buffer >= 0
                and p.entry > 0 and p.stop > 0 and min(costs.spread, costs.slippage, costs.fee,
                costs.overnight_pct) >= 0 and costs.news_multiplier >= 1):
            return no("invalid risk inputs")
        for v in (L.min_size, L.size_step, L.max_notional_multiple, account.peak_equity):
            if v is not None and (not math.isfinite(v) or v <= 0):
                return no("invalid size or equity limit")
        if p.target is not None and (not math.isfinite(p.target) or p.target <= 0):
            return no("invalid target")
        if account.open_positions < 0 or account.consecutive_losses < 0:
            return no("invalid account counts")
        if account.existing_risk is not None and (not math.isfinite(account.existing_risk) or account.existing_risk < 0):
            return no("invalid existing risk")
        reserved = account.reconciled_risk()
        if reserved is None:
            return no("existing position risk is unknown or unreconciled")
        if account.kill_switch:
            return no("kill switch is on")
        if account.equity <= 0:
            return no("no equity")
        if account.daily_pnl <= -L.max_daily_loss * account.equity:
            return no("daily loss limit reached")
        if account.peak_equity is not None and account.equity <= account.peak_equity * (1 - L.max_drawdown):
            return no(f"drawdown limit of {L.max_drawdown:.0%} reached")
        if account.consecutive_losses >= L.max_consecutive_losses:
            return no(f"{account.consecutive_losses} losses in a row, cooling off")
        if account.open_positions >= L.max_open_positions:
            return no("max open positions reached")
        risk = p.entry - p.stop if p.side == Side.LONG else p.stop - p.entry
        if risk <= 0:
            return no("stop on the wrong side of entry")
        if p.target is not None:  # trades that exit on a clock or a stop have no target to check
            reward = p.target - p.entry if p.side == Side.LONG else p.entry - p.target
            if reward <= 0:
                return no("target on the wrong side of entry")
            if reward / risk < L.min_reward_risk:
                return no(f"reward/risk {reward / risk:.2f} below {L.min_reward_risk}")
        c = cost_r(p, costs)
        if c > L.max_cost_r:
            return no(f"costs take {c:.0%} of the risk, limit is {L.max_cost_r:.0%}")
        # Reserve costs, scheduled financing and a configurable gap buffer.
        # Unscheduled gaps can still exceed this modeled loss.
        horizon = max(0, p.exit_ts - p.ts) if p.exit_ts is not None and p.ts is not None else 0
        if costs.overnight_pct and (p.exit_ts is None or p.ts is None):
            return no("financing horizon unknown")
        round_trip = costs.round_trip(p.ts)
        if costs.news_times and p.ts is not None and p.exit_ts is not None and any(
                p.ts - costs.news_window_s <= t <= p.exit_ts + costs.news_window_s for t in costs.news_times):
            round_trip = max(round_trip, (costs.spread + 2 * costs.slippage) * costs.news_multiplier + costs.fee)
        loss_per_unit = risk + round_trip + costs.holding_cost(p.entry, horizon) + L.gap_buffer
        if (loss_per_unit - risk - L.gap_buffer) / risk > L.max_cost_r:
            return no("stressed costs exceed risk cost limit")
        remaining = L.max_daily_loss * account.equity + min(0.0, account.daily_pnl) - reserved
        budget = min(account.equity * L.risk_per_trade, remaining)
        if budget <= 0:
            return no("no remaining daily risk budget")
        size = budget / loss_per_unit
        note = "size includes modeled costs and gap buffer"
        if L.max_notional_multiple is not None:
            cap = account.equity * L.max_notional_multiple / p.entry
            if size > cap:
                size, note = cap, note + ", size capped by exposure limit"
        if L.size_step:
            size = math.floor(size / L.size_step) * L.size_step
        if L.min_size is not None and size < L.min_size:
            return no(f"the right size for this stop is below the smallest tradable size of {L.min_size:g}; "
                      "the account is too small for this stop distance at this risk per trade")
        if size <= 0 or not math.isfinite(size):
            return no("no positive tradable size")
        return Verdict(self.name, Vote.APPROVE, note, size,
                       {"modeled_loss": size * loss_per_unit, "loss_per_unit": loss_per_unit})
