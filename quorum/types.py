from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Optional


@dataclass(frozen=True)
class Candle:
    ts: int  # unix seconds
    open: float
    high: float
    low: float
    close: float


class Regime(str, Enum):
    TRENDING_UP = "trending_up"
    TRENDING_DOWN = "trending_down"
    RANGING = "ranging"
    UNKNOWN = "unknown"


class Side(str, Enum):
    LONG = "long"
    SHORT = "short"


class Vote(str, Enum):
    APPROVE = "approve"
    REJECT = "reject"


@dataclass(frozen=True)
class MarketSnapshot:
    symbol: str
    last_close: float
    regime: Regime
    volatility: float  # stdev of recent returns
    atr: float  # average true range
    data_ok: bool
    notes: tuple = ()
    vol_state: str = "normal"  # low, normal, or high vs the longer-run average
    fast_ma: float = 0.0
    slow_ma: float = 0.0
    channel_high: float = 0.0  # highest high of the previous channel_period candles
    channel_low: float = 0.0
    stretch: float = 0.0       # (close - slow MA) / ATR


@dataclass(frozen=True)
class Proposal:
    symbol: str
    side: Side
    entry: float
    stop: float
    target: Optional[float]  # None means no take-profit; the trade ends at the stop or the time exit
    rationale: str
    exit_ts: Optional[int] = None  # close the trade at the first candle that starts at or after this time
    ts: Optional[int] = None       # when the idea was formed (end of the signal candle), for time-aware costs
    # Optional scale-out: close `tp1_share` of the position at `tp1`, then trail the rest `trail` price units
    # behind the best price. With these set, `target` stays None. R is always measured on the whole position.
    tp1: Optional[float] = None
    tp1_share: float = 0.0
    trail: float = 0.0               # trailing distance in price units; 0 means no trailing
    trail_after_tp1: bool = False    # start trailing only once the first target has filled
    trail_atr_len: int = 0           # if set, the trail is `trail_mult` times a live ATR of this length, re-read each candle
    trail_atr_seed: float = 0.0      # that ATR at the signal candle; the walk continues it candle by candle
    trail_mult: float = 0.0
    trail_on_close: bool = False     # trail from the best close (True) or the best high or low (False)
    breakeven_after_tp1: bool = False  # after the first target fills, the rest never stops worse than entry


@dataclass(frozen=True)
class NewsEvent:
    ts: int            # release time, unix seconds
    name: str = ""
    impact: int = 3    # 1 low, 2 medium, 3 high


@dataclass(frozen=True)
class Verdict:
    agent: str
    vote: Vote
    reason: str
    size: Optional[float] = None
    metrics: Optional[dict] = None


@dataclass(frozen=True)
class Decision:
    proposal: Optional[Proposal]
    approved: bool
    verdicts: tuple
    size: float
    reason: str
    warnings: tuple = ()
