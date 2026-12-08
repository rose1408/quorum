# Premium Fusion v1.05: interpreter gap analysis (2026-12-08)

Source: owner upload `b3804623-attachment.txt` (34,845 bytes, 552 lines), SHA-256
`7c33930f3979a724318ea0b58be2db55e72b860d4495b2cd5e461adba540fe93`. Pine `//@version=6`, `strategy("XAUUSD Premium Fusion v1.05 | Exness
Pro Research", ...)`, designed for XAUUSD M15 with H1 confirmation, `process_orders_on_close=false`, slippage 10 ticks, commission 0. The
original is preserved unmodified; nothing below edits it.

Result of running Quorum's interpreter on it (production-equivalent code, `quorum.pine.parse`): rejected immediately with
`PineUnsupported: only //@version=5 is supported`. This is the intended fail-closed behaviour. It is a roadmap defect only in the sense
that the owner's real strategy cannot be researched until support exists.

Probe of what follows version acceptance (the version line replaced locally to see the next failure; no result from it is a baseline):
the parser stops at line 33 on an unsupported token. The constructs below are present in the source and each needs an explicit decision.

## Constructs that affect trading decisions (must be implemented faithfully or the strategy stays unsupported)
| Construct | Where | Note |
|---|---|---|
| Pine v6 semantics | whole file | v6 changes bool/na handling, integer division and short-circuit evaluation; each difference used must be tested |
| Tuple destructuring `[diPlus, diMinus, adx] = ta.dmi(14, 14)` | line 88 | `ta.dmi` not implemented |
| `request.security(syminfo.tickerid, htf, close[1], lookahead=barmerge.lookahead_on)` and `ta.ema(close, n)[1]` inside it | lines 89-90 | the interpreter supports `request.security` in v5 subset; the `[1]` offset plus lookahead_on must reproduce TradingView's confirmed-HTF behaviour exactly |
| `ta.highest/lowest(...)[1]`, `ta.sma(atr, n)`, `ta.crossover/crossunder`, `ta.atr/rsi/ema` | several | mostly present; indexing a call result needs checking |
| `var` series with `:=`, `nz`, `na`, `bar_index`, `barstate.isfirst/isconfirmed` | several | check each |
| `input.time`, `timestamp(...)` with a timezone offset, `hour(t, "Etc/UTC")` | date filter, line 300 | not implemented |
| `timeframe.in_seconds`, `timeframe.period`, `input.timeframe`, `syminfo.tickerid/mintick/pointvalue` | lines 79, 275 | not implemented |
| `strategy.entry` with `comment`/`alert_message`, `strategy.exit` with `qty_percent`, `stop`, `limit`, two exits per entry, `strategy.close_all` | lines 369-420 | partial-exit order semantics must match TradingView's fill model, a major parity risk |
| `strategy.position_size`, `strategy.position_avg_price`, `strategy.opentrades` | many | present in part |

## Constructs that do not constrain trading (display or attribution) but must still be handled explicitly
- 92 `table.*` calls (diagnostics dashboard) and one `line.*` call. These can be accepted only through a strict, declared display-only
  allowlist that is reported in the baseline record; they are never silently skipped, and any other `table`/`line` use fails.
- `alertcondition` (2 lines): display/alert only.
- `strategy.closedtrades.*` accessors (`exit_id`, `entry_comment`, `profit`, `commission`, `entry_time`, `size`) at lines 220-310 feed
  attribution counters and a `pendingExtraCost` accumulator ("stress" cost accounting). The source says these buckets do not constrain trading, but this must be
  verified line by line before treating them as display-only; if any value feeds an order or a condition, they must be implemented.
- `runtime.error` guards, `str.tostring` formatting.

## Required before any baseline
1. A decision for each item above, implemented with unit tests against known TradingView behaviour (not fixtures generated from the interpreter alone).
2. The matching TradingView "List of trades" export and chart candles (owner action). Without them nothing may be called parity or baseline.
3. The chart feed, timezone and slippage/commission assumptions recorded with the dataset.
4. Fill-model differences (two exits per entry, 10-tick slippage, `process_orders_on_close=false`) documented as parity risks.

Estimated size: a substantial change to the interpreter (version 6 acceptance, `ta.dmi`, time and timeframe built-ins, tuple assignment,
order semantics) and not a small patch. It is the first code item in docs/COMPLETION_LEDGER.md.

## Status update (Stage 18): interpreter coverage

Implemented in `quorum/pine.py` (tests: `tests/test_pine_v6.py`, plus the existing suite, 380+ passing):
- `//@version=6` accepted with strict boolean conditions; tuple assignment; `ta.dmi`; `timeframe.in_seconds`, `timestamp`.
- Multiple partial exits keyed by exit id, quantities reserved in creation order as a percent of entry quantity, OCO per exit id.
- TradingView-style intrabar path (open to the nearer extreme first), gap fills at the open, adverse slippage on stops, tick rounding.
- `strategy.closedtrades.*` bookkeeping and `strategy.position_size`/`opentrades` with history.
- Presentation statements (table/line/label/box) are skipped only after proving no other statement reads what they define; otherwise the program is rejected. Everything else still runs, so runtime guards (array bounds, security rules) still fail closed.
- Unsupported settings (pyramiding > 0, commission, slippage without mintick) fail explicitly.
- HTF `request.security` with `lookahead_on` only in the safe `expr[n]`, n >= 1 form; a test proves changing future bars cannot alter earlier entries.
- The owner's v1.05 source parses and runs unmodified (gated test, via `QUORUM_PREMIUM_FUSION_SRC`/`_CSV`; the proprietary source is not committed).

Not claimed: parity with TradingView. Known risks: `ta.rma/atr/rsi` seeding differs from TradingView's SMA seed, intrabar path is an assumption, quantity rounding to the instrument step is owner-supplied. Parity needs a genuine TradingView trade list and chart candles for the same period (owner action).

## Parity-safety review (PR #15)

- **Indicator seeding fixed.** `ta.ema`, `ta.rma`, `ta.rsi` and `ta.atr` now return na until `n` valid inputs exist, seed from their SMA, then recurse; a na input resets the seed. Previously they seeded from the first value. Tests compare against an independent plain-Python reference (`WarmupSeeding`).
- **Original source smoke test (private).** Input SHA-256 `7c33930f3979a724318ea0b58be2db55e72b860d4495b2cd5e461adba540fe93`. Parses unmodified; on the last 25,000 owner MT5 XAUUSD M15 bars it runs to completion (532 exit fragments, 148 presentation statements skipped). This shows the interpreter executes it, not that it matches TradingView.
- **Explicit failures.** Partial exits without an owner-supplied `qty_step` raise (TradingView rounds quantities and the rounding cannot be guessed; 0.01 lots x 75% = 0.0075 would round differently per feed). Also unsupported: `strategy.cancel`, `strategy.order`, limit/stop entries, pyramiding, commission, slippage without mintick, trailing exits, `profit`/`loss` exits.
- **Reviewed, no discrepancy found against documented behaviour:** exit modification by id keeps its creation order; reversal closes at the same price then reopens and drops the old exits; `closedtrades` indexes one entry per exit fragment in fill order.
- **Unverified (needs real TradingView data):** `exit_id` TradingView reports for `strategy.close_all` (the original only tests `L-TP1`, `S-TP1`, `L-Runner`, `S-Runner`); the intrabar path assumption; the true `qty_step` of the owner's feed.
- No TradingView trade parity is claimed.

## Indicator initialisation and partial-exit accounting review (2026-12-08)

- `ta.ema` is seeded with the **first source value** (Pine reference: `na(sum[1]) ? src : ...`), so it has no warm-up `na`.
- `ta.rma`, and therefore `ta.atr` and `ta.rsi`, are `na` until `length` valid inputs exist and are seeded with their SMA. They are not seeded the same way as `ta.ema`.
- A `na` input yields `na` and the next value is seeded again by the same rule. This is tested on the Pine reference rules only. It has not been compared with a genuine TradingView export.
- A partial exit is a fragment of one position. Fragment results are weighted by `qty / entry_qty`, and metrics, regime reports and paper-testing count whole positions only. Positions still open are excluded. Spread is charged once per position.
