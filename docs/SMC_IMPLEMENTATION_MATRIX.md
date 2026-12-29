# Candlestick / SMC: documented vs executable vs validated (Batch 5, 2026-12-28)

Classes: K = documented knowledge only; E = deterministic executable definition in code; H = research hypothesis; T = historically evaluated by the owner
(figures are not stored here); V = independently validated by Quorum's gates; P = prospectively observed.
Causality: "verified" = `cloud/no-lookahead.test.mjs` (prefix equals full series, random future does not change earlier signals, one-at-a-time equals batch).

| Concept (playbook section) | Class | Where executable | Causality | Note |
|---|---|---|---|---|
| Engulfing (2) | E, H | `vta.mjs` `fvgStep` (body engulfs previous body, bullish/bearish) | verified | used only inside the FVG test |
| H1 FVG, 3-bar gap (4) | E, H, T, P (exploratory) | `fvgStep` (zone from 3 closed H1 bars, life 49 h) | verified | hour completeness not enforced by default (register item 1) |
| CHoCH as close beyond the last 6 M5 highs/lows (4) | E, H | `fvgStep` | verified | a simplified, window-based CHoCH, NOT a swing-structure CHoCH |
| BOS as break of the last 5 candles (4) | E, H | `hypershotSignals` | verified | simplified window break, not swing-based BOS |
| Swing points (4) | E | `hypershotSignals` (10 bars each side; confirmed only after 10 later bars) | verified (causal by construction `j=i-sr`) | used as key levels |
| Key levels: previous-day and Asia high/low (4) | E, H | `hypershotSignals` | verified | session boundaries in UTC |
| H1 EMA 50/200 trend filter (5) | E | `h1Trend`, `trendAt` | verified: last CLOSED H1 bar only | |
| Momentum stall / exhaustion candle (4) | E, H | `stallSignals` | verified | |
| Asia range breakout | E, H | `asiaSignals` | verified | |
| Market structure HH/HL, liquidity sweep, inducement, order block, mitigation, breaker, premium/discount/OTE, CRT, power of 3 | K only | none | n/a | NOT implemented; no claim of coverage is made. Add only for an owner-approved hypothesis with a testable definition |
| Single-candle patterns (1), chart patterns (3) | K only | none | n/a | not executable |

Validation status: no pattern here is V. The only P entries are the six exploratory paper tests, which are not candidate validations and never grant demo
eligibility. The FVG test is explicitly unproven (weak placebo discrimination, owner-local).
Negative results (placebo near-equal, second feed flat, US30 lost) are kept as text in the playbook and must not be deleted.
