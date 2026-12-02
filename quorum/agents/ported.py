"""Two TradingView strategies ported into Quorum so they can be tested the same strict way as everything else.

* `StepQ`: "Step Index Q v2" (M5, continuation entries on a Hull trend, structure stop, 25% off at 1R and a
  trailing runner).
* `XauFusion`: "XAUUSD Premium Fusion v1.05" (M15 with an H1 trend check, UT bot entries plus an optional
  volatility breakout, 75% off at TP1 and a trailing runner).

Both only ever look at the candles they are handed, through indicators that are built candle by candle
(see indicators.py), so they cannot peek at the future. How the port differs from TradingView, in plain words,
is in each class's `caveats()`.
"""
from __future__ import annotations

from typing import Optional

from ..types import Proposal, Side
from .indicators import (DMI, EMA, HMA, NAN, RMA, RSI, SMA, TINY, Bundle, Pivots, Resampler, Window, get_bundle,
                         is_nan, series_base, true_range)
from .strategy_analyst import Strategy


# ─────────────────────────────── Step Index Q v2 ───────────────────────────────

class StepBundle(Bundle):
    """Everything Step Index Q reads, per candle. All of it is locked in the original, so there are no settings."""

    UT_KEY = 1.0
    REGIME_SLOPE = 0.08

    def __init__(self):
        super().__init__()
        self.atr_rma, self.ema7, self.ema18, self.rsi7 = RMA(14), EMA(7), EMA(18), RSI(7)
        self.hma_fast, self.hma_slow = HMA(21), HMA(55)
        self.dmi = DMI(14)
        self.win10, self.win5 = Window(10), Window(5)
        self.m15, self.pivots = Resampler(900), Pivots(3, 3)
        self.prev = None
        self.prev_ha, self.ut = NAN, NAN
        self.atr, self.hull_fast, self.hull_slow = [], [], []
        self.fast_slope, self.slow_slope, self.regime_slope = [], [], []
        self.pressure, self.ut_bull, self.ut_bear = [], [], []
        self.pull_range, self.room_res, self.room_sup = [], [], []
        self.adx, self.span10, self.struct_lo, self.struct_hi = [], [], [], []

    def _step(self, c):
        prev = self.prev
        tr = true_range(c, prev)
        atr_raw = self.atr_rma.update(tr)
        atr = NAN if is_nan(atr_raw) else max(atr_raw, TINY)
        # UT trailing stop on the Heikin-Ashi close
        ha = (c.open + c.high + c.low + c.close) / 4.0
        prev_ut = 0.0 if is_nan(self.ut) else self.ut
        loss = self.UT_KEY * tr
        if ha > prev_ut and self.prev_ha > prev_ut:
            self.ut = max(prev_ut, ha - loss)
        elif ha < prev_ut and self.prev_ha < prev_ut:
            self.ut = min(prev_ut, ha + loss)
        else:
            self.ut = ha - loss if ha > prev_ut else ha + loss
        self.prev_ha = ha
        hf, hs = self.hma_fast.update(c.close), self.hma_slow.update(c.close)
        self.hull_fast.append(hf)
        self.hull_slow.append(hs)
        k = len(self.hull_fast) - 1

        def back(series, n):
            return series[k - n] if k - n >= 0 else NAN

        self.atr.append(atr)
        self.fast_slope.append((hf - back(self.hull_fast, 1)) / atr)
        self.slow_slope.append((hs - back(self.hull_slow, 2)) / atr)
        self.regime_slope.append((hs - back(self.hull_slow, 8)) / max(atr * 8, TINY))
        e7, e18, r7 = self.ema7.update(c.close), self.ema18.update(c.close), self.rsi7.update(c.close)
        self.pressure.append(max(-100.0, min(100.0, 55.0 * (e7 - e18) / atr + 1.15 * (r7 - 50.0))))
        self.ut_bull.append(ha > self.ut)
        self.ut_bear.append(ha < self.ut)
        # M15 support and resistance from the last finished M15 bar
        done = self.m15.push(c)
        if done is not None:
            self.pivots.push(done)
        res, sup = self.pivots.resistance, self.pivots.support
        self.room_res.append(999.0 if is_nan(res) or res <= c.close else (res - c.close) / max(1.5 * atr, TINY))
        self.room_sup.append(999.0 if is_nan(sup) or sup >= c.close else (c.close - sup) / max(1.5 * atr, TINY))
        self.dmi.update(c, tr)
        self.adx.append(self.dmi.adx)
        hi10, lo10 = self.win10.update(c.high, c.low)
        self.span10.append((hi10 - lo10) / atr)
        prior_hi, prior_lo = (max(self.win5.hi), min(self.win5.lo)) if len(self.win5.hi) == 5 else (NAN, NAN)
        self.pull_range.append((prior_hi - prior_lo) / atr)
        hi5, lo5 = self.win5.update(c.high, c.low)
        self.struct_hi.append(hi5)
        self.struct_lo.append(lo5)
        self.prev = c


class _Sequential:
    """Mixin: a per-strategy list of decisions, built once in order and extended as more candles arrive."""

    def _reset_state(self):
        self._data_key = None
        self._done = 0
        self._decisions = []
        self._state = (None, 0, None)   # Step Q: last signal bar, side, price
        self._last_news = None          # Fusion: last breakout setup bar

    def _prepare(self, history, key: tuple):
        base, n = series_base(history)
        if n < 2:
            return None
        bundle = get_bundle(self.BUNDLE, key, base, n)
        if bundle is None:
            return None
        if self._data_key is not bundle:      # first use, or the shared features were rebuilt for other data
            self._reset_state()
            self._data_key = bundle
        self._advance(bundle, n)
        return bundle


class StepQ(_Sequential, Strategy):
    """Step Index Q v2: continuation entries with a Hull trend, pressure and structure stop, scaled exit."""

    name = "step_q"
    BUNDLE = StepBundle
    PARAMS = ("press_min", "adx_min", "tp1_r", "trail_atr")
    ARGS = ("press_min", "pullback_atr", "max_ext_atr", "room_r", "adx_min", "span_atr", "slope_major",
            "min_spacing", "new_swing_atr", "tp1_r", "tp1_share", "trail_atr", "struct_buf", "min_struct_atr",
            "max_struct_atr", "stop_atr_fallback")

    def __init__(self, press_min: float = 15.0, pullback_atr: float = 0.55, max_ext_atr: float = 0.75,
                 room_r: float = 1.25, adx_min: float = 18.0, span_atr: float = 1.8, slope_major: float = 0.025,
                 min_spacing: int = 6, new_swing_atr: float = 0.9, tp1_r: float = 1.0, tp1_share: float = 0.25,
                 trail_atr: float = 1.25, struct_buf: float = 0.15, min_struct_atr: float = 0.5,
                 max_struct_atr: float = 3.0, stop_atr_fallback: float = 1.5):
        for k, v in list(locals().items()):
            if k != "self" and not k.startswith("__"):
                setattr(self, k, v)
        self._reset_state()

    def compatible(self, timeframe_s: Optional[int]) -> Optional[str]:
        if timeframe_s and timeframe_s >= 900:
            return "builds its support and resistance from 15-minute candles, so it needs shorter candles than that"
        return None

    def caveats(self) -> tuple:
        return ("ported from the TradingView script Step Index Q v2, built for 5-minute Step Index candles",
                "enters at the close of the signal candle, TradingView fills at the next open",
                "the trailing distance is fixed at the ATR when the trade opens, TradingView re-reads the ATR each candle",
                "assumes the position is big enough to split 25/75, which the script's default sizing may not allow",
                "support and resistance use 15-minute pivots confirmed three bars later, ties count as pivots")

    def _advance(self, b: StepBundle, n: int) -> None:
        if n <= self._done:
            return                      # already known; the answer for an earlier candle never changes
        d = self._decisions
        last_bar, last_side, last_price = self._state
        for k in range(self._done, n):
            side = self._raw(b, k, last_bar, last_side, last_price)
            d.append(side)
            if side:
                last_bar, last_side, last_price = k, side, b.candles[k].close
        self._state = (last_bar, last_side, last_price)
        self._done = n

    def _raw(self, b: StepBundle, k: int, last_bar, last_side, last_price) -> int:
        if k < 1:
            return 0
        c, prev = b.candles[k], b.candles[k - 1]
        atr, src = b.atr[k], c.close
        if is_nan(atr):
            return 0
        hull, hull_prev = b.hull_fast[k], b.hull_fast[k - 1]
        major_bull, major_bear = b.slow_slope[k] > self.slope_major, b.slow_slope[k] < -self.slope_major
        strong_bull, strong_bear = b.regime_slope[k] > b.REGIME_SLOPE, b.regime_slope[k] < -b.REGIME_SLOPE
        range_ok = b.adx[k] >= self.adx_min and b.span10[k] >= self.span_atr
        ext_ok = abs(src - hull) / atr <= self.max_ext_atr
        spaced = last_bar is None or k - last_bar >= self.min_spacing
        far = last_price is None or abs(src - last_price) >= self.new_swing_atr * atr
        new_buy, new_sell = last_side != 1 or far, last_side != -1 or far
        pull_ok = b.pull_range[k] >= self.pullback_atr
        cand_buy = (major_bull and b.fast_slope[k] > 0 and src > prev.high and src > hull and prev.low <= hull_prev
                    and pull_ok and b.pressure[k] > self.press_min and b.ut_bull[k])
        cand_sell = (major_bear and b.fast_slope[k] < 0 and src < prev.low and src < hull and prev.high >= hull_prev
                     and pull_ok and b.pressure[k] < -self.press_min and b.ut_bear[k])
        buy = (range_ok and cand_buy and ext_ok and b.room_res[k] >= self.room_r and spaced and new_buy
               and not strong_bear)
        if buy:
            return 1
        sell = (range_ok and cand_sell and ext_ok and b.room_sup[k] >= self.room_r and spaced and new_sell
                and not strong_bull)
        return -1 if sell else 0

    def signal(self, symbol: str, history, observer) -> Optional[Proposal]:
        b = self._prepare(history, ())
        if b is None:
            return None
        _, n = series_base(history)
        k = n - 1
        side = self._decisions[k]
        if not side:
            return None
        c, atr = b.candles[k], b.atr[k]
        entry = c.close
        edge = b.struct_lo[k] - self.struct_buf * atr if side > 0 else b.struct_hi[k] + self.struct_buf * atr
        dist = side * (entry - edge)
        if not (self.min_struct_atr * atr <= dist <= self.max_struct_atr * atr):
            dist = max(self.stop_atr_fallback * atr, TINY)
        long = side > 0
        return Proposal(symbol, Side.LONG if long else Side.SHORT, entry, entry - side * dist, None,
                        "Step Q continuation " + ("buy" if long else "sell") + " with the Hull trend",
                        ts=c.ts + b.step_s, tp1=entry + side * self.tp1_r * dist, tp1_share=self.tp1_share,
                        trail=self.trail_atr * atr, trail_after_tp1=True, trail_on_close=True,
                        breakeven_after_tp1=True)


# ───────────────────────── XAUUSD Premium Fusion v1.05 ─────────────────────────

class FusionBundle(Bundle):
    """Per-candle features for the Fusion strategy. The indicator settings are the key, the rest is applied later."""

    def __init__(self, atr_period: int = 10, fast_len: int = 21, slow_len: int = 55, ut_key: float = 1.5,
                 rsi_len: int = 14, htf_s: int = 3600, htf_len: int = 50, news_atr_len: int = 50,
                 breakout_len: int = 12, regime_len: int = 50):
        super().__init__()
        self.ut_key, self.breakout_len = ut_key, breakout_len
        self.atr_rma, self.fast, self.slow, self.rsi = RMA(atr_period), EMA(fast_len), EMA(slow_len), RSI(rsi_len)
        self.dmi = DMI(14)
        self.htf, self.htf_ema = Resampler(htf_s), EMA(htf_len)
        self.htf_close = NAN
        self.news_base, self.regime_base = SMA(news_atr_len), SMA(regime_len)
        self.highs, self.lows = [], []
        self.prev, self.ut = None, NAN
        self.atr, self.fast_v, self.slow_v, self.rsi_v = [], [], [], []
        self.di_plus, self.di_minus, self.adx = [], [], []
        self.htf_close_v, self.htf_ema_v = [], []
        self.ut_buy, self.ut_sell = [], []
        self.news_base_v, self.regime_base_v = [], []
        self.prev_high, self.prev_low = [], []

    def _step(self, c):
        prev = self.prev
        tr = true_range(c, prev)
        atr = self.atr_rma.update(tr)
        # UT stop on the close: recursion, then crossover and crossunder against the stop
        prior = c.close if is_nan(self.ut) else self.ut
        old_close = prev.close if prev else NAN
        loss = self.ut_key * atr
        if is_nan(loss):
            new_ut = NAN                      # no ATR yet, so no stop yet
        elif c.close > prior and old_close > prior:
            new_ut = max(prior, c.close - loss)
        elif c.close < prior and old_close < prior:
            new_ut = min(prior, c.close + loss)
        else:
            new_ut = c.close - loss if c.close > prior else c.close + loss
        old_ut = self.ut
        self.ut = new_ut
        self.ut_buy.append(bool(not is_nan(old_ut) and not is_nan(new_ut) and c.close > new_ut and old_close <= old_ut))
        self.ut_sell.append(bool(not is_nan(old_ut) and not is_nan(new_ut) and c.close < new_ut and old_close >= old_ut))
        self.atr.append(atr)
        self.fast_v.append(self.fast.update(c.close))
        self.slow_v.append(self.slow.update(c.close))
        self.rsi_v.append(self.rsi.update(c.close))
        self.dmi.update(c, tr)
        self.di_plus.append(self.dmi.di_plus)
        self.di_minus.append(self.dmi.di_minus)
        self.adx.append(self.dmi.adx)
        done = self.htf.push(c)                 # the last FINISHED higher-timeframe bar, never the forming one
        if done is not None:
            self.htf_close = done[3]
            self.htf_ema.update(done[3])
        self.htf_close_v.append(self.htf_close)
        self.htf_ema_v.append(self.htf_ema.value)
        self.news_base_v.append(self.news_base.update(atr) if not is_nan(atr) else NAN)
        self.regime_base_v.append(self.regime_base.update(atr) if not is_nan(atr) else NAN)
        n = self.breakout_len
        self.prev_high.append(max(self.highs[-n:]) if len(self.highs) >= n else NAN)   # the n candles BEFORE this one
        self.prev_low.append(min(self.lows[-n:]) if len(self.lows) >= n else NAN)
        self.highs.append(c.high)
        self.lows.append(c.low)
        if len(self.highs) > 4 * n:
            del self.highs[:2 * n], self.lows[:2 * n]
        self.prev = c


class XauFusion(_Sequential, Strategy):
    """XAUUSD Premium Fusion: UT bot with a trend, momentum and higher-timeframe check, plus volatility breakouts."""

    name = "xau_fusion"
    BUNDLE = FusionBundle
    PARAMS = ("stop_mult", "tp1_mult", "runner_atr", "min_adx")
    ARGS = ("atr_period", "ut_key", "fast_len", "slow_len", "htf_s", "htf_len", "use_adx", "min_adx", "use_rsi",
            "rsi_len", "stop_mult", "tp1_mult", "tp1_percent", "trail_immediately", "runner_atr", "move_be",
            "min_atr", "max_atr", "news_mode", "news_atr_len", "news_atr_ratio", "news_bar_ratio",
            "news_max_bar_ratio", "breakout_len", "news_min_body", "news_cooldown", "news_stop_mult",
            "use_strong_adx", "strong_adx", "use_ema_gap", "ema_gap_atr", "use_vol_regime", "regime_len",
            "regime_min", "regime_max")

    def __init__(self, atr_period: int = 10, ut_key: float = 1.5, fast_len: int = 21, slow_len: int = 55,
                 htf_s: int = 3600, htf_len: int = 50, use_adx: bool = True, min_adx: float = 18.0,
                 use_rsi: bool = True, rsi_len: int = 14, stop_mult: float = 1.5, tp1_mult: float = 1.3,
                 tp1_percent: int = 75, trail_immediately: bool = True, runner_atr: float = 3.5,
                 move_be: bool = True, min_atr: float = 0.0, max_atr: float = 0.0, news_mode: bool = True,
                 news_atr_len: int = 50, news_atr_ratio: float = 1.8, news_bar_ratio: float = 1.5,
                 news_max_bar_ratio: float = 3.5, breakout_len: int = 12, news_min_body: float = 0.55,
                 news_cooldown: int = 8, news_stop_mult: float = 2.0, use_strong_adx: bool = False,
                 strong_adx: float = 25.0, use_ema_gap: bool = False, ema_gap_atr: float = 0.30,
                 use_vol_regime: bool = False, regime_len: int = 50, regime_min: float = 0.75,
                 regime_max: float = 2.25):
        for k, v in list(locals().items()):
            if k != "self" and not k.startswith("__"):
                setattr(self, k, v)
        self._reset_state()

    def _key(self) -> tuple:
        return (self.atr_period, self.fast_len, self.slow_len, self.ut_key, self.rsi_len, self.htf_s, self.htf_len,
                self.news_atr_len, self.breakout_len, self.regime_len)

    def compatible(self, timeframe_s: Optional[int]) -> Optional[str]:
        if timeframe_s and timeframe_s >= self.htf_s:
            return "needs candles shorter than its higher-timeframe trend check"
        return None

    def caveats(self) -> tuple:
        return ("ported from the TradingView script XAUUSD Premium Fusion v1.05, built for 15-minute candles with an hourly trend check",
                "enters at the close of the signal candle, TradingView fills at the next open",
                "the runner's trailing distance is fixed at the ATR when the trade opens, TradingView re-reads it each candle",
                "the breakout cooldown counts from the last breakout setup, TradingView counts from the last breakout trade it actually took",
                "hourly candles are cut on UTC hour boundaries")

    def _advance(self, b: FusionBundle, n: int) -> None:
        if n <= self._done:
            return
        d = self._decisions
        last_news = self._last_news
        for k in range(self._done, n):
            out, last_news = self._decide(b, k, last_news)
            d.append(out)
        self._last_news = last_news
        self._done = n

    def _decide(self, b: FusionBundle, k: int, last_news):
        c = b.candles[k]
        atr = b.atr[k]
        if is_nan(atr) or atr <= 0:
            return None, last_news
        close = c.close
        vol_ok = (self.min_atr == 0 or atr >= self.min_atr) and (self.max_atr == 0 or atr <= self.max_atr)
        gap = abs(b.fast_v[k] - b.slow_v[k]) / atr
        ratio = atr / b.regime_base_v[k] if not is_nan(b.regime_base_v[k]) and b.regime_base_v[k] > 0 else NAN
        regime_ok = ((not self.use_strong_adx or b.adx[k] >= self.strong_adx)
                     and (not self.use_ema_gap or gap >= self.ema_gap_atr)
                     and (not self.use_vol_regime or (self.regime_min <= self.regime_max
                                                      and self.regime_min <= ratio <= self.regime_max)))
        long_trend = b.fast_v[k] > b.slow_v[k] and close > b.fast_v[k] and b.htf_close_v[k] > b.htf_ema_v[k]
        short_trend = b.fast_v[k] < b.slow_v[k] and close < b.fast_v[k] and b.htf_close_v[k] < b.htf_ema_v[k]
        long_mom = ((not self.use_adx or (b.adx[k] >= self.min_adx and b.di_plus[k] > b.di_minus[k]))
                    and (not self.use_rsi or b.rsi_v[k] > 50))
        short_mom = ((not self.use_adx or (b.adx[k] >= self.min_adx and b.di_minus[k] > b.di_plus[k]))
                     and (not self.use_rsi or b.rsi_v[k] < 50))
        normal_long = b.ut_buy[k] and long_trend and long_mom and vol_ok and regime_ok
        normal_short = b.ut_sell[k] and short_trend and short_mom and vol_ok and regime_ok
        news_long = news_short = False
        base = b.news_base_v[k]
        if self.news_mode and not is_nan(base) and base > 0:
            span = c.high - c.low
            body = abs(close - c.open) / span if span > 0 else 0.0
            expansion = (atr >= base * self.news_atr_ratio and span >= base * self.news_bar_ratio
                         and span <= base * self.news_max_bar_ratio and body >= self.news_min_body)
            ready = last_news is None or k - last_news > self.news_cooldown
            news_long = bool(expansion and ready and close > c.open and close > b.prev_high[k]
                             and long_trend and long_mom and vol_ok and regime_ok)
            news_short = bool(expansion and ready and close < c.open and close < b.prev_low[k]
                              and short_trend and short_mom and vol_ok and regime_ok)
        if normal_long or news_long:
            source = "BOTH" if normal_long and news_long else "TREND" if normal_long else "BREAKOUT"
            if news_long and not normal_long:
                last_news = k
            return (1, source, self.news_stop_mult if news_long and not normal_long else self.stop_mult), last_news
        if normal_short or news_short:
            source = "BOTH" if normal_short and news_short else "TREND" if normal_short else "BREAKOUT"
            if news_short and not normal_short:
                last_news = k
            return (-1, source, self.news_stop_mult if news_short and not normal_short else self.stop_mult), last_news
        return None, last_news

    def signal(self, symbol: str, history, observer) -> Optional[Proposal]:
        b = self._prepare(history, self._key())
        if b is None:
            return None
        _, n = series_base(history)
        k = n - 1
        out = self._decisions[k]
        if out is None:
            return None
        side, source, mult = out
        c, atr = b.candles[k], b.atr[k]
        entry, long = c.close, side > 0
        return Proposal(symbol, Side.LONG if long else Side.SHORT, entry, entry - side * atr * mult, None,
                        f"Fusion {source.lower()} {'buy' if long else 'sell'}", ts=c.ts + b.step_s,
                        tp1=entry + side * atr * self.tp1_mult, tp1_share=self.tp1_percent / 100.0,
                        trail=self.runner_atr * atr, trail_after_tp1=not self.trail_immediately,
                        trail_on_close=False, breakeven_after_tp1=self.move_be)
