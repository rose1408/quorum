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

## Dec 10 update: owner-observed data sources and harness
- **Owner-observed (preserved, authoritative for this install):** M1 bars from server, M1 bars from CSV, Tick data from server, M5 bars from server, Tick data from CSV. All three server options (tick, M1, M5) failed with the same cached-data / missing-quotes errors. Public documentation lists fewer options; it is not assumed complete.
- **Tick CSV:** no public source Quorum found documents the "Tick data from CSV file" layout (public forum threads describe only M1 CSV, and Spotware has not published the binary tick cache format). Quorum does not guess it. Quorum holds no genuine Step Index ticks or M1 candles, only M5 from the Deriv public API, so nothing tick-level can be produced without fabrication. Next step is owner-side: read the layout cTrader shows for that option and name an authorised source of real ticks.
- **CSV pitfalls from public forum reports (unverified in this build):** quotation marks or a space after commas cause "Invalid date at line"; cTrader logs a "CSV time zone" line for CSV backtests, so a constant time shift is plausible, which `compare_bars.py` is built to detect.
- **Added:** `QuorumSignalHarness.cs` (fallback 8): embeds the genuine candles and computes the five rules in C# without cTrader data or indicators; `compare_signals.py --tag`. It tests C# signal LOGIC only. UNCOMPILED (no .NET toolchain here); output not yet compared.
- **Acceptance rule kept:** the carrier route counts only if `compare_bars.py` shows exact reconstruction of the original M5 candles.
- **Seven verifications kept separate:** compile (five cBots OWNER-CONFIRMED; BarDump and Harness not yet compiled), candle reconstruction PENDING, signal parity PENDING, native runtime compatibility PENDING, feed identity UNVERIFIED, execution accuracy PROVISIONAL, supervised-demo eligibility NOT ELIGIBLE.

## Dec 10: harness parity result
**Dec 10 owner-verified result (owner-reported, tool run by owner; Quorum has not seen the raw logs):** `QuorumSignalHarness` compiled and ran in Deriv cTrader Desktop (Step Index M5 demo instance) on the 993 embedded genuine candles (2026-12-06T00:00Z to 2026-12-09T10:40Z, sha256 of OHLC rows in PROVENANCE.json). `compare_signals.py` after the 200-bar warm-up: EMA Cross 49/49, RSI Reversion 16/16, Donchian Breakout 103/103, Band Reversion 220/220, Momentum 471/471; total 859/859, mismatch fraction 0.0, no missing or extra compared signals. **C# SIGNAL-ONLY LOGIC PARITY: VERIFIED for this dataset and these five candidates.**
**Still NOT verified:** native cTrader indicator parity (the cBots' built-in indicators on cTrader-built bars), candle reconstruction (QuorumBarDump not yet compiled; compare_bars.py pending), broker-feed identity (UNVERIFIED), execution accuracy (PROVISIONAL), profitability (none claimed), supervised-demo eligibility (NOT ELIGIBLE). The harness uses its own Pine-semantics maths, not cTrader's indicators or data, so this result does not transfer to those. Order placement remains disabled.

## Dec 10: terminal candle
**Dec 10 owner result, candle reconstruction (preserved evidence):** QuorumBarDump ran on the carrier CSV in the owner's cTrader (Step Index M5). `compare_bars.py` on the owner's real log versus the original Quorum dataset: Quorum candles 993; cTrader candles 992; exact OHLC matches 992; offset 0 minutes; missing candle 2026-12-09T10:40:00Z (the last bar); verdict PARTIAL. Owner-reported; the raw log was not seen by Quorum. The owner could not extend the backtest end to Dec 10 because cTrader limits the range to the CSV's dates (Dec 6-9). Those 992 exact matches stand as evidence of exact reconstruction for those bars at zero offset (also settles the carrier route's time-zone question: 0 minutes).
**Cause (code-reading, consistent with the result, not observed inside cTrader):** `OnBar` logs `Last(1)`, the bar that just closed, so the last bar of a backtest has no successor and can never be logged. The missing bar is exactly the last one.
**Fix without fabricating anything and without weakening the gate:** (1) the carrier file now continues past 10:40 with 159 GENUINE stored Quorum candles (2026-12-09T10:45Z to 23:55Z), transcribed and checked against D1 count and OHLC sums; they exist only to give cTrader a successor bar. (2) `data/scope.json`, declared before any retest, fixes the scope to the original 993 candles (sha256 of their OHLC rows unchanged: f391bbf1...60d042). Every in-scope candle must still match exactly; a missing or wrong in-scope bar stays PARTIAL/MISMATCH (tested). Run-out bars are reported separately and not required. (3) `QuorumBarDump` additionally prints a `FINAL` line from `OnStop`; it counts only if it equals the supplied candle exactly, is a snapshot not a completeness proof, and whether OnStop can read the bar in cTrader is UNTESTED. Run-out bars are the primary route; FINAL is a secondary check. `OnBar` is unchanged from the build the owner ran.
**Offline check of the tools only (not cTrader evidence):** emulating OnBar over the new file gives IDENTICAL on the scope with 158 run-out bars matching (the last run-out bar is not logged, as expected); emulating the owner's first run reproduces 992/993 PARTIAL with the 10:40 bar named. The retest in cTrader is still required.
**Not verified:** candle reconstruction as a whole (PENDING retest), native indicator parity, feed identity, profitability, eligibility. Harness logic parity (859/859) concerns the original 993 candles and is unaffected (the harness still embeds only those).
