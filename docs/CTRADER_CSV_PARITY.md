# cTrader parity testing without broker history (Dec 9, 2026)

## Owner-confirmed status (Dec 9, 19:44 Manila)
- All five generated cBots (`QuorumParity_*`) COMPILED in the owner's Deriv cTrader desktop: OWNER-CONFIRMED. `ExecuteOrders=False` confirmed. The new `QuorumBarDump` cBot is not yet compiled.
- Signal parity: PENDING. Broker-feed identity (Deriv public API candles vs the owner's cTrader feed): UNVERIFIED.
- Step Index M5 server backtests failed (Dec 1-8, Dec 7-9): "Cached data not available or corrupted", "Failed to get symbol Step Index quotes". These are broker-history problems, not strategy or code defects.

## What cTrader supports (from help.ctrader.com backtest pages; not tested in the owner's build)
- Data sources: tick data from server, M1 bars from server, M1 bars in CSV file, H1 bars from server.
- CSV is M1 only: `Date,Time,Open,High,Low,Close,Volume`, comma separated, no header, dotted date, HH:mm. No tick or M5 CSV import.
- Symbol and timezone semantics of CSV import are undocumented. A plugin `Backtesting.DataSources.Add` API exists but is heavier and not used.

## Route taken: carrier encoding
One M1-format row per genuine Quorum M5 candle, at its open minute, O/H/L/C unchanged, volume 0. The other four minutes are absent, not invented. This is NOT genuine M1 data and is labelled so in the package.
It is valid only if the M5 bars cTrader builds equal the input. Step 1 of the package README (`QuorumBarDump` + `compare_bars.py`) must pass before any signal comparison. If bars differ, signal parity is NOT tested and the route is abandoned.

## Data
Quorum D1 `quorum_candles`, STEP_INDEX / DERIV_PUBLIC / 300s, 2026-12-06T00:00Z to 2026-12-09T10:40Z, 993 contiguous bars, 0 interpolated, 0 fabricated. Transcription verified against D1 aggregates (count and sums of open/high/low/close all exact). Provenance is in `data/PROVENANCE.json` inside the ZIP. The data window is not committed to the repo.

## Claims kept separate
1. Signal parity: same candles in, same signals out (Python reference vs cBot). PENDING.
2. Broker-feed identity: Deriv public candles equal the owner's cTrader feed. UNVERIFIED; the carrier route cannot establish it.
