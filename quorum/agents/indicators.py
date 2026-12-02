"""Indicators computed one candle at a time, each value using only candles up to and including its own.

The ported TradingView strategies (Step Index Q and the XAUUSD Premium Fusion) read many indicators on
every candle. Recomputing them from scratch at every step would be far too slow, so they are computed once,
in order, and kept. That is safe because each value is built only from earlier candles: asking for the value
at candle k gives the same answer whether the data stops at k or runs on for years. A test checks exactly
that against a slow reference, and the no-future-leak eval covers both strategies.

The formulas follow TradingView's: Wilder smoothing (RMA) seeded with a simple average, EMAs seeded with the
first value, the Hull average built from weighted averages, and pivots confirmed after their right side.
They were checked against slow reference code, not against TradingView's own numbers.
"""
from __future__ import annotations

import math
from collections import deque

NAN = float("nan")
TINY = 1e-9


def is_nan(x: float) -> bool:
    return x != x


class RMA:
    """Wilder smoothing, like ta.rma: nothing until `n` values, then their average, then a running update."""

    __slots__ = ("n", "alpha", "count", "total", "value")

    def __init__(self, n: int):
        self.n, self.alpha, self.count, self.total, self.value = n, 1.0 / n, 0, 0.0, NAN

    def update(self, x: float) -> float:
        if is_nan(x):
            return self.value
        if self.count < self.n:
            self.count += 1
            self.total += x
            if self.count == self.n:
                self.value = self.total / self.n
            return self.value
        self.value = self.alpha * x + (1.0 - self.alpha) * self.value
        return self.value


class EMA:
    """Like ta.ema: starts from the first value."""

    __slots__ = ("alpha", "value")

    def __init__(self, n: int):
        self.alpha, self.value = 2.0 / (n + 1), NAN

    def update(self, x: float) -> float:
        self.value = x if is_nan(self.value) else self.alpha * x + (1.0 - self.alpha) * self.value
        return self.value


class SMA:
    __slots__ = ("n", "buf", "total")

    def __init__(self, n: int):
        self.n, self.buf, self.total = n, deque(), 0.0

    def update(self, x: float) -> float:
        self.buf.append(x)
        self.total += x
        if len(self.buf) > self.n:
            self.total -= self.buf.popleft()
        return self.total / self.n if len(self.buf) == self.n else NAN


class WMA:
    """Linearly weighted average, newest value weighted most. Updated in constant time."""

    __slots__ = ("n", "buf", "total", "num", "den")

    def __init__(self, n: int):
        self.n, self.buf, self.total, self.num = n, deque(), 0.0, 0.0
        self.den = n * (n + 1) / 2.0

    def update(self, x: float) -> float:
        if is_nan(x):
            return NAN
        if len(self.buf) < self.n:
            self.buf.append(x)
            self.total += x
            self.num += x * len(self.buf)
            return self.num / self.den if len(self.buf) == self.n else NAN
        old = self.buf.popleft()
        self.buf.append(x)
        self.num += self.n * x - self.total
        self.total += x - old
        return self.num / self.den


class HMA:
    """Hull moving average, like ta.hma."""

    __slots__ = ("half", "full", "smooth")

    def __init__(self, n: int):
        self.half, self.full = WMA(max(1, int(n / 2))), WMA(n)
        self.smooth = WMA(max(1, int(round(math.sqrt(n)))))

    def update(self, x: float) -> float:
        a, b = self.half.update(x), self.full.update(x)
        return self.smooth.update(NAN if is_nan(a) or is_nan(b) else 2.0 * a - b)


class RSI:
    __slots__ = ("up", "down", "prev")

    def __init__(self, n: int):
        self.up, self.down, self.prev = RMA(n), RMA(n), NAN

    def update(self, x: float) -> float:
        if is_nan(self.prev):
            self.prev = x
            return NAN
        change = x - self.prev
        self.prev = x
        u, d = self.up.update(max(change, 0.0)), self.down.update(max(-change, 0.0))
        if is_nan(u) or is_nan(d):
            return NAN
        if d == 0:
            return 100.0
        if u == 0:
            return 0.0
        return 100.0 - 100.0 / (1.0 + u / d)


class DMI:
    """Directional movement and ADX, like ta.dmi(n, n). Feed it candles, read plus, minus, adx."""

    def __init__(self, n: int = 14):
        self.tr, self.plus, self.minus, self.adx_rma = RMA(n), RMA(n), RMA(n), RMA(n)
        self.prev = None
        self.di_plus = self.di_minus = self.adx = NAN

    def update(self, c, tr: float) -> None:
        if self.prev is None:      # like ta.dmi, the first candle has no change and no true range yet
            self.prev = c
            return
        up, down = c.high - self.prev.high, self.prev.low - c.low
        self.prev = c
        plus = up if (up > down and up > 0) else 0.0
        minus = down if (down > up and down > 0) else 0.0
        t = self.tr.update(tr)
        p, m = self.plus.update(plus), self.minus.update(minus)
        if is_nan(t) or is_nan(p) or is_nan(m) or t == 0:
            return
        self.di_plus, self.di_minus = 100.0 * p / t, 100.0 * m / t
        total = self.di_plus + self.di_minus
        self.adx = self.adx_rma.update(100.0 * abs(self.di_plus - self.di_minus) / (total if total != 0 else 1.0))


class Window:
    """Highest high and lowest low of the last `n` candles (the current one included), plain and simple."""

    __slots__ = ("n", "hi", "lo")

    def __init__(self, n: int):
        self.n, self.hi, self.lo = n, deque(maxlen=n), deque(maxlen=n)

    def update(self, high: float, low: float):
        self.hi.append(high)
        self.lo.append(low)
        full = len(self.hi) == self.n
        return (max(self.hi), min(self.lo)) if full else (NAN, NAN)


def true_range(c, prev) -> float:
    if prev is None:
        return c.high - c.low
    return max(c.high - c.low, abs(c.high - prev.close), abs(c.low - prev.close))


def infer_step(candles, n: int) -> int:
    """The candle length in seconds, from the first few candles (their most common gap)."""
    gaps = {}
    for a, b in zip(candles[:min(n, 60)], candles[1:min(n, 60)]):
        g = b.ts - a.ts
        if g > 0:
            gaps[g] = gaps.get(g, 0) + 1
    return max(gaps, key=gaps.get) if gaps else 0


class Resampler:
    """Builds higher-timeframe candles out of the base ones and only hands over a bar once it is finished.

    A bucket counts as finished when the first candle of a later bucket arrives, so at any candle the
    last finished bar is the previous one, never the one still forming. That is the same thing the Pine
    code gets from `[1]` with lookahead on.
    """

    def __init__(self, bucket_s: int):
        self.bucket_s = bucket_s
        self.cur = None   # [bucket, open, high, low, close]

    def push(self, c):
        """Add a candle. Returns the bar that just finished as (open, high, low, close), or None."""
        b = c.ts // self.bucket_s
        done = None
        if self.cur is None or b != self.cur[0]:
            if self.cur is not None:
                done = (self.cur[1], self.cur[2], self.cur[3], self.cur[4])
            self.cur = [b, c.open, c.high, c.low, c.close]
        else:
            self.cur[2] = max(self.cur[2], c.high)
            self.cur[3] = min(self.cur[3], c.low)
            self.cur[4] = c.close
        return done


class Pivots:
    """Support and resistance from confirmed pivot lows and highs on finished higher-timeframe bars.

    A pivot is a low (or high) that is the lowest (or highest) of `left` bars before it and `right` bars
    after it, so it is only known `right` bars later. Ties count as pivots.
    """

    def __init__(self, left: int = 3, right: int = 3):
        self.left, self.right = left, right
        self.highs, self.lows = [], []
        self.support = self.resistance = NAN

    def push(self, bar) -> None:
        self.highs.append(bar[1])
        self.lows.append(bar[2])
        m, w = len(self.highs) - 1, self.left + self.right + 1
        if m + 1 < w:
            return
        centre = m - self.right
        lows, highs = self.lows[m - w + 1:m + 1], self.highs[m - w + 1:m + 1]
        if self.lows[centre] == min(lows):
            self.support = self.lows[centre]
        if self.highs[centre] == max(highs):
            self.resistance = self.highs[centre]
        if len(self.highs) > 4 * w:           # only the recent past is ever needed
            del self.highs[:2 * w], self.lows[:2 * w]


def series_base(history):
    """(the full list behind a history view, how many candles of it this view shows)."""
    if hasattr(history, "_c"):
        return history._c, history._n
    return history, len(history)


class Bundle:
    """Base for a set of per-candle features, extended lazily and only ever from candles it has been shown."""

    def __init__(self):
        self.n = 0
        self.candles = []   # the candles processed so far, to check that a later call is about the same data
        self.step_s = 0

    def extend(self, base, n: int) -> bool:
        """Make sure features exist for the first `n` candles of `base`. Returns False if `base` is other data."""
        if n <= 0:
            return False
        if self.n and (n > self.n and base[self.n - 1] != self.candles[-1]
                       or n <= self.n and base[n - 1] != self.candles[n - 1]
                       or base[0] != self.candles[0]):
            return False
        for i in range(self.n, n):
            c = base[i]
            if i == 0:
                self.step_s = infer_step(base, n)
            self._step(c)
            self.candles.append(c)
            self.n = i + 1
        return True

    def _step(self, c):
        raise NotImplementedError


_CACHE: dict = {}
_MAX_CACHED = 3


def get_bundle(kind, key: tuple, base, n: int):
    """The shared feature set for this data and these indicator settings, extended to cover `n` candles."""
    if n <= 0 or len(base) < n:
        return None
    full_key = (kind.__name__, key, base[0])
    bundle = _CACHE.get(full_key)
    if bundle is None:
        if len(_CACHE) >= _MAX_CACHED:
            _CACHE.pop(next(iter(_CACHE)))
        bundle = _CACHE[full_key] = kind(*key)
    if not bundle.extend(base, n):
        bundle = _CACHE[full_key] = kind(*key)
        bundle.extend(base, n)
    return bundle
