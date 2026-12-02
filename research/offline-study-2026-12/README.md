# Offline study: 10 simple ideas per market on the owner's MT5 M15 history (2018 to Nov 2026)

Research only; no orders. Reproduce: put the two MT5 M15 CSVs in `data/` (not committed), then `python3 study.py`.
Entry is at the open after the signal bar, stops are checked on high/low with the stop first, one position at a time.
Splits: DEV 2018-2021, VAL 2022-2023, HOLD 2024-2026. Variants were fixed before any result was seen (20 in total, plus a
stress run at double cost). Assumed round-trip cost: XAUUSD 0.40 USD, US30 3.0 points (not broker verified).

Result: no variant is profitable after costs in both DEV and VAL. Nothing passes a correction for 20 tests.
- Trend (Donchian 48/96), RSI(2) pullback, NY-open continuation/fade, previous-day continuation/reversal, best-hour drift.
- RSI(2) pullback is significantly negative after costs on both markets (t about -4 to -6 on gold).
- Only candidate worth a second look: XAUUSD long during the New York rollover hour (about 17:00 to 18:00 New York time).
  Gross mean +2 to +5 bps, positive every year 2018 to 2026. Very likely a bid-price artifact: spreads widen at rollover, the
  bid dips and recovers, which a buyer paying the ask would not capture. Needs bid/ask tick data before it can be believed.
- Gold gained 41%, 13% and 77% over the three periods; long-only results there are inflated by that drift.

## Gold at the 0.01 minimum lot (1 ounce), net of 0.40 USD per trade
Sizing does not change the verdict; it only changes the dollars. Over 2018 to 2023 every gold variant averages between
-0.9 and +0.35 USD per trade, mostly negative. Positive totals appear only in the 2024-2026 holdout, when gold rose 77%
(trend and prior-day-continue ideas make +1000 to +1700 USD there on 0.01 lot, with drawdowns of 450 to 820 USD, and they were
flat or negative before). One ounce is a large position for a small account: an ordinary 2 ATR stop on M15 is about 10 USD.

## Step Index (Deriv synthetic, M5, 24/7; study_step.py, results_step.json)
Splits DEV 2022-12..2024-06, VAL 2024-07..2025-06, HOLD 2025-07..2026-12. Cost 0.15 points per round trip (average MT5 spread
in the export), 0.30 stress. NY-session ideas do not apply, so they became a one-hour momentum continue/fade.
Result: no variant is profitable after costs in any period with a meaningful t-statistic. Even with zero costs the averages are
about zero (|t| mostly below 2), which is what a driftless random walk gives. RSI(2) pullback and the 1-hour momentum rules
lose significantly after costs (t about -3 to -6). Only gross hit: the 1-hour fade in VAL (t 2.5), which does not repeat in DEV or HOLD.
