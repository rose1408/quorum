"""Prospective evidence must occur strictly after the frozen candidate exists."""
from bisect import bisect_right


def prospective_start(candles, original_bars, created):
    """First new candle whose opening timestamp is strictly after candidate creation.

    Imported historical backfill can never become prospective observations.
    Candles must be chronological (the upstream data-quality check enforces this).
    """
    if not isinstance(created,int) or not isinstance(original_bars,int) or original_bars<0:
        raise ValueError("invalid candidate provenance")
    return max(original_bars,bisect_right([c.ts for c in candles],created))
