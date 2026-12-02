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
