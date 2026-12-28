# MTF Scalper research playbook for Quorum

Source: every lesson of the Vanguard / Top Gun Trading Academy classroom (Beginner 22, Intermediate 12, Advanced 18,
Masterclass 24), read from slides, storyboard frames and caption tracks (Dec 2026), and tested in the owner's MTF Scalper
research on Exness XAUUSDm 2023-2026 (0.01 lot, cost at least 0.25 USD per ounce, shorts filled on the ask).
Advisory research and paper trading only. Times are UTC unless marked PH (Manila, UTC+8).

## What is running as paper tests
| Test | Rule | 2023-2026 result |
|---|---|---|
| Asia breakout, $9 stop limit (M15) | First close outside the 00-07 UTC range, 07-11 UTC, H1 EMA 50/200 direction, stop at range middle capped at $9, 1.5R, flat 16:00 | +19.4R / 333, PF 1.10, DD 21R (2023-24 +1.6R) |
| Momentum stall (M5) | 3 strong candles, 1-3 small, reversal close beyond them, against the leg, H1 trend, 3R, 8 h | +42.7R / 139, PF 1.46, DD 9.8R |
| HYP3RSHOT (M5) | EMA 5x20 cross with EMA 200, H1 trend, key level, break of last 5 candles, 3R, 4 h | +28.4R / 345, PF 1.13, DD 22R (borderline) |

Code: `cloud/vta.mjs`, `cloud/vta-runner.mjs`. Judge them only after 15-30 closed paper trades each.

## Rejected after testing (do not re-run without a new idea)
Bollinger/RSI/Stochastic reversal (A), SNRC1 (B), Fibonacci golden zone (D), 14:14 PH gold box (G), US30 NY open (H),
Hyper Striker look-alike (S), Wyckoff spring of the Asia range (K), partial-profit/breakeven exits on the Asia breakout
(fixed target better), news and range-width filters, inducement sweep + structure shift (P: no edge even without costs),
S/R + candle + EMA 9/21 cross checklist (Q: +0.06R raw edge, removed by costs at every stop width tested).

## The analysis steps (how a VTA trader reads gold)
1. **Bias, top-down.** Structure on the higher timeframe first (H1/H4 for M5/M15 entries): HH/HL up, LL/LH down, otherwise
   range. Price vs EMA 200 sets the side (above: buys only, below: sells only); EMA 50 the trend; EMA 20/21 the pullback
   line; EMA 9 above 20 = bullish bias. A reversal needs a broken swing (CHoCH), not one candle. Top-down exists to avoid
   small-timeframe fakeouts and to trade where institutions are positioned.
2. **Levels.** The four golden rules of S/R: rejection (price bounced there), significant move (the level started one),
   S/R flip (broken support becomes resistance), proximity (use levels near price). Plus: previous-day high/low, the Asia
   range, swing highs/lows, supply/demand and order blocks (last opposite candle before an impulse), fair value gaps
   (three-candle imbalance), VWAP and the previous session's value area, Fibonacci 61.8-78.6% and extensions, trendlines.
3. **Time.** Asia (PH 08:00-15:00) accumulates and builds the range; London (from 15:00 PH) is the expansion; New York
   (20:00-05:00 PH) continues or reverses London. Trade the kill zones (session opens and the London-NY overlap,
   20:00-00:00 PH); outside them there is no edge. No new trades around FOMC, NFP, CPI, GDP, unemployment, Powell.
4. **Liquidity.** Buy stops rest above swing highs, sell stops below swing lows, at equal highs/lows and along obvious
   trendlines. An obvious breakout or first touch is often the inducement: ask what liquidity rests around it before
   treating a break as confirmation.
5. **Setup at a level, in the allowed direction** (see the tables above for what survived testing).
6. **Confirmation, never the first touch.** A candle close beyond the level, an engulfing/pin/rejection candle, a lower
   timeframe BOS/MSS, or displacement with volume. Indicators confirm, they never decide: RSI 70/30 reversals only work
   in ranges, RSI near 50 means consolidation (stand aside), volume must confirm a breakout. Inducement checklist: HTF area?
   obvious liquidity taken? displacement? clear MSS/CHoCH? defined invalidation? acceptable reward-to-risk?
7. **Stop, target, size.** Stop beyond structure, never mental. Target at the next opposing liquidity, the measured move
   or a Fibonacci extension; minimum 1.5R (academy asks 2R). Size = risk / (stop distance x value per point); the owner
   trades 0.01 lot, risk cap $9 at $600. Never add size after a loss; never widen a stop.
8. **Review.** Ask "did I follow my rules?", not "did I make money?". Journal setup, timeframe, reason, R and whether the
   plan was followed; review weekly by rule-following and look for the conditions in which each setup fails.

## Mindset and process (from the psychology and onboarding sessions)
Trading is "20% strategy, 80% discipline". Backtest, then forward-test on demo, journal every trade, set performance
goals, execute with rules not emotions, handle losing streaks by the plan, avoid overtrading and FOMO, accept the process.
Use all three analyses together: technical, fundamental (rate expectations drive the dollar) and sentiment (extreme
crowd positioning often reverses).

## Limits of the source
Many live sessions are spoken in Tagalog; their automatic English captions are sparse or looped, so those lessons were
read from slides and storyboard frames. Rules taught only verbally in Tagalog may be missing.

## US30 overnight hold (paper test since 2026-12-23)
Rule: long at the 16:00 New York close, flat at the next weekday's 09:30 New York open; no stop; 3-point cost. Backtest (Exness US30m
2024-2026): +7,783 points over 760 nights, 2024 +2,038 / 2025 -1,061 / 2026 +6,806. Judge only after 30+ nights; one losing year means
the edge may be the 2024-2026 bull market rather than a time-of-day effect.

## US30 stretch fade (paper test since 2026-12-23)
- Source: owner-supplied research on overreaction reversals; tested on the owner's Exness US30m data 2024-2026.
- Rule: if a daily close is 2 standard deviations above its 20-day average, sell; 2 below, buy; exit at the next daily close. No stop, 3-point cost.
- Study: +5,558 points over 139 trades, 51% winners, every year positive; all 15 lookback/threshold variations profitable, each weak alone (t about 0.8-2). The research paper's own definition (abnormal one-day return) did not hold up.
- Judge it after about 30 live trades (2-4 signals a month, so several months).

## H1 FVG pullback -> M5 CHoCH + engulfing (owner's manual method, tested 2026-12-28)
Rule: H1 FVG left by a strong candle; an M5 wick returns into it within 48 h; inside the zone, within 24 M5 bars, an M5 close
beyond the last 6-bar swing (CHoCH) on an engulfing candle; stop beyond the pullback extreme, 1:2, one trade per FVG, 8 h exit.
Script: owner's local research (`pics/fvg_h1_m5.py`, `pics/fvg_robust.py`); data not stored here.
- Exness XAUUSDm M5 2024-2026: +49R / 289 trades, PF 1.35, positive every year; most CHoCH/window variants +42 to +58R.
- But the same entry moments with a **random direction** averaged +21R (best +59R of 30), so the direction rule adds only
  about +28R and does not beat chance clearly.
- Second gold feed (low-spread XAUUSD): about 0R at the same settings (-17R to +19R across variants). US30: -16R (1:2), -35R (1:3).
- Adding the H1 EMA 50/200 trend filter or order-block confluence made it smaller, not better. Engulfing without the CHoCH lost.
Verdict: the CHoCH + engulfing confirmation is the most promising SMC entry tested so far on gold, but not proven: one feed only,
weak against the placebo. A live-only paper test is the honest next step if the owner wants it. Candlestick and SMC reference:
`CANDLESTICK_SMC_PLAYBOOK.md`.
