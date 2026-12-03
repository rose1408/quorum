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

## Gold news reaction (study_news.py, results_news.json)
Events: NFP 2018-2026 (first Friday 08:30 ET, rule-based, holiday shifts not corrected) and FOMC statements 2021-2026 (federalreserve.gov).
CPI not included (release dates not sourced); no consensus/surprise data, so this tests reaction only. Gold file confirmed true UTC
(volatility spike at 12:30 summer / 13:30 winter). Entry at open of the bar after the release bar, continue or fade its direction,
1 ATR stop, exit after 4 or 8 bars, 1 oz, 0.40 USD base / 1.50 stress cost.
Result: no profitable, consistent variant. Continuing NFP is significantly negative in DEV and VAL (t -2.8 to -3.6 at 4 bars), fading is
about flat to negative, FOMC samples are tiny (8 / 16 / 23 events) and flip sign by period. Verdict: no tradable edge without surprise data.

## Gold scalping, M5 and M15 (study_scalp.py, results_scalp.json)
9 pre-registered variants (12-bar breakout, trend-filtered breakout, EMA20 pullback, RSI(2) revert with and without trend filter,
impulse-bar continue and fade, London and NY opening-range breakout), 1 oz, stops 1 to 1.5 ATR, targets 0.8 to 1.5 ATR, 6 to 12 bar time exit.
M5 file 2024-02..2026-11, M15 2018-06..2026-11. Costs are assumed (0.30 base, 0.60 stress) because the spread column in the exports is a constant.
Result: gross (zero-cost) means are about zero on both timeframes (best pooled t 2.5, RSI(2) with trend on M5, one of 18 tests);
after 0.30 per trade every variant is negative in every split. No candidate met the rule (positive in all splits and pooled t > 2.5 net).
Scalps trade thousands of times, so the per-trade cost dominates a tiny gross edge. News surprise data is still missing for a news scalp.

## Market profiles and two follow-ups (profile.py, market_profiles.json, study_horizon.py, study_us30_rules.py)
Profiles: hourly/weekday/yearly behaviour, variance ratios (overlapping estimator inside session chains; a first non-overlapping version was biased and discarded),
volatility clustering. Gold 12h variance ratio above 1 in 8 of 9 years, US30 below 1 in 7 of 9, Step Index a pure random walk.
study_horizon.py (8 variants, continue/fade over 6 hours): gross averages about zero, reversed controls mirror them, nothing survives costs.
study_us30_rules.py: owner's Monday dip +0.36% per trade net (n=154, t 2.6, permutation p 0.015, flat in 2022-23); all-day-long no edge.

## Second gold study (2026-12-03): seasonality and slow trend
study_gold2.py (9 pre-registered variants, selection on 2018-21 only) and study_gold2b.py (one extra block variant, declared before running, but after the single hours had been seen). Results in results_gold2.json and results_gold2b.json. Weekday, daily momentum (5 and 20 days) and session variants: nothing. Hours 23:00 and 01:00 UTC drift up gross in all three periods; as a 23:00-02:00 UTC Monday-Thursday trade it is net positive only from 2023 (2025 +2.08, 2026 +4.27 per trade at 0.40 USD/oz), negative 2018-2022. Status WATCH: needs a forward demo test; confounded by gold's 2025-26 rally and by wider spreads at the reopening.

## New-market test (2026-12-03): owner's EA rules on USTEC, DE30, XAGUSD, BTCUSD (+ gold Zone Break)
`study_newmarkets.py` -> `results_newmarkets.json`. Rules and assumed costs fixed before running (see script header); M15 exports capped at 200k bars (USTEC from 2017-11, DE30 2018-02, XAG 2018-06, BTC 2021-02). Fixed UTC clock, no DST shift.
Result (base cost, % return per trade): USTEC and DE30 Monday->Wednesday long are positive in DEV/VAL/HOLD but the MA-dip filter does not clearly beat the unfiltered version, and VAL is weak for USTEC; DE30 AllLong ~0; USTEC AllLong negative; XAUUSD Zone Break ~0 and negative under stress cost; XAGUSD with gold's rule is strongly negative (needs its own parameters); BTCUSD Zone Break inconsistent (VAL negative). 9 hypotheses tested, so single t-stats near 3 are not conclusive.
