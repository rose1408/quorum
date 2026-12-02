from __future__ import annotations

from dataclasses import dataclass
import math


@dataclass(frozen=True)
class PortfolioLimits:
    max_total_risk: float = 0.02   # fraction of equity at risk across all positions
    max_positions: int = 2
    max_correlation: float = 0.7   # two trades that bet the same way on markets this linked count as one


@dataclass(frozen=True)
class Allocation:
    symbol: str
    side: str
    size: float
    risk_fraction: float  # share of equity at risk on this trade
    note: str


@dataclass(frozen=True)
class PortfolioPlan:
    allocations: tuple
    skipped: tuple        # (symbol, reason)
    total_risk: float
    notes: tuple


class PortfolioRiskManager:
    """Looks across all markets at once. Per-trade limits live in the Risk Manager; this adds the team-wide ones.

    From the ideas that already won approval, it picks the best by validated
    expectancy, one at a time, and skips any that would break the position
    limit, the total-risk cap, or double up the same bet on linked markets.
    """

    name = "portfolio_risk"

    def __init__(self, limits: PortfolioLimits = PortfolioLimits()):
        self.limits = limits

    def allocate(self, analyses, flow, account) -> PortfolioPlan:
        L = self.limits
        approved = [a for a in analyses if a.decision.approved and a.decision.proposal is not None]
        if not approved:
            return PortfolioPlan((), (), 0.0, ("no market produced an approved idea",))

        def expectancy(a) -> float:
            metrics = a.decision.verdicts[0].metrics or {}
            return metrics.get("expectancy_r", 0.0)

        approved.sort(key=expectancy, reverse=True)
        if not math.isfinite(account.equity) or account.equity <= 0:
            return PortfolioPlan((), (), 0.0, ("invalid equity",))
        existing = account.reconciled_risk()
        if existing is None:
            return PortfolioPlan((), tuple((a.symbol, "existing risk unknown or unreconciled") for a in approved), 0.0, ())
        reserved = existing / account.equity
        slots = max(0, L.max_positions - account.open_positions)
        chosen, skipped, total = [], [], reserved

        def risk_fraction(a):
            d, p = a.decision, a.decision.proposal
            metrics = next((v.metrics for v in d.verdicts if v.agent == "risk_manager" and v.metrics), {})
            return metrics.get("modeled_loss", d.size * abs(p.entry - p.stop)) / account.equity
        for a in approved:
            d, p = a.decision, a.decision.proposal
            risk_frac = risk_fraction(a)
            if not math.isfinite(risk_frac) or risk_frac <= 0:
                skipped.append((a.symbol, "invalid risk"))
                continue
            if len(chosen) >= slots:
                skipped.append((a.symbol, f"position limit of {L.max_positions} reached"))
                continue
            clash = None
            unknown = False
            for exposure in account.exposures:
                if exposure.symbol == a.symbol:
                    clash = (exposure.symbol, 1.0)
                    break
                key = tuple(sorted((a.symbol, exposure.symbol)))
                link = flow.correlation.get(key) if flow is not None else None
                if link is None or not math.isfinite(link):
                    unknown = True
                    break
                same = 1 if p.side == exposure.side else -1
                if same * link >= L.max_correlation:
                    clash = (exposure.symbol, link)
                    break
            if unknown:
                skipped.append((a.symbol, "existing position correlation is unknown"))
                continue
            for other in chosen:
                same = 1 if p.side == other.decision.proposal.side else -1
                link = flow.corr(a.symbol, other.symbol) if flow is not None else 0.0
                if same * link >= L.max_correlation:
                    clash = (other.symbol, link)
                    break
            if clash:
                skipped.append((a.symbol, f"same bet as {clash[0]} (correlation {clash[1]:+.2f}), kept the stronger one"))
                continue
            if total + risk_frac > L.max_total_risk + 1e-12:
                skipped.append((a.symbol, f"would take total risk to {total + risk_frac:.1%}, cap is {L.max_total_risk:.1%}"))
                continue
            chosen.append(a)
            total += risk_frac

        allocations = tuple(
            Allocation(a.symbol, a.decision.proposal.side.value, a.decision.size,
                       risk_fraction(a),
                       a.decision.reason)
            for a in chosen)
        return PortfolioPlan(allocations, tuple(skipped), total, ())
