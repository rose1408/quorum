# Premium Fusion v1.05 on M15 (derivation evidence)

Original registration is untouched: artifact `6f5a1eeb...c16b4f`, M5, BIQUOTE_AGGREGATE, source SHA-256 `7c33930f...fe93`
(immutable; the uploaded source is never edited). The strategy's own header says "Use standard candles and XAUUSD M15" and
its confirmation timeframe is H1, so the M5 registration is **not** treated as the intended strategy. The intended artifact
is a separate registration (same bytes, `timeframe=M15`), created by the owner through the dashboard's timeframe selector;
the artifact id includes the timeframe, so history stays distinct.

## Can M5 collector candles be aggregated into M15 deterministically?
Yes, with these rules (`quorum/aggregate.py`, tests in `tests/test_aggregate.py`):
- bar timestamp = open time; target bar opens at `floor(ts/900)*900`
- a bar is produced only when all three constituents (slots 0, 1, 2) exist; otherwise the bucket is listed as incomplete
- O = first open, C = last close, H/L = extremes, volume = sum; no interpolation, carry-forward or borrowing from another source
- same input, same output, same SHA-256 digest

## Evidence on real data (D1, 2026-12-09, XAUUSD / BIQUOTE_AGGREGATE)
| Measure | Result |
|---|---|
| M5 buckets examined | 717 |
| Complete (3 of 3 constituents) | 712 |
| Complete buckets with a provider-native M15 bar | 712 of 712 |
| Open / high / low / close identical (tolerance 0.0005) | 712 / 712 / 712 / 712 |
| Complete buckets whose first constituent was not on the bucket boundary | 0 |
| Incomplete buckets (not built) | 5 |

The five incomplete buckets: 2026-11-27 09:45 (M5 history starts mid-bucket), 2026-12-01 20:00 and 20:15 (M5 bars missing
although native M15 exists; derivation correctly refuses to fill them), 2026-12-04 21:45 (Friday close: last M5 bar is 21:50),
and 2026-12-09 07:00 (bucket still in progress). Timestamp alignment and constituent completeness are therefore verified for
this provider; the 5-minute collector history and the provider's own M15 history agree wherever both exist.

## How the runner uses it
- Provider-native M15 bars are used when they exist (they are the provider's own data) and are qualified independently
  (`XAUUSD:BIQUOTE_AGGREGATE:900` quality reports).
- When no native bars exist at a timeframe, `qualify()` derives them from M5 and `assess()` classifies the result on its own;
  an incomplete bucket is a gap that needs calendar or evidence cover, so derivation can never launder bad data.
- `AGGREGATION_CHECK` (daily) stores the derived-versus-native comparison; it is evidence only and repairs nothing.

## Not established (not guessed)
- Session boundaries: BIQUOTE data follows the NY17 calendar (OBSERVED grade). The Exness MT5 session table in the owner's
  screenshots (XAUUSD Friday quotes end 20:58, Sunday open 22:01, server-time zone not stated beside it) is a different
  schedule family; the two have not been reconciled, so no Exness-equivalence is claimed. Results are independent Quorum
  research on BiQuote data.
- Instrument metadata: contract size 100 XAU, min volume 0.01, volume step 0.01, 3 digits are known from screenshots.
  Tick size, tick value and point value are not stored, and the strategy's `slippage=10` is in TradingView ticks of an
  unknown mintick, so no execution-cost translation is made. The runner's documented XAUUSD cost assumption (0.40 USD/oz round trip) stays an assumption.
- M15 research starts only when the M15 stream itself reaches 1,000 qualified bars. Today the M15 stream has 819 stored bars
  and unqualified-gap history, so it has not started.

## Dec 10 update: Exness XAUUSDm Standard evidence and Premium Fusion M15
See docs/COMPLETION_LEDGER.md (last section). Core contract fields VERIFIED for XAUUSDm@Exness-MT5Real28/Standard only; support-confirmed items labelled separately; spread distribution, commission, margin/leverage, sessions, feed identity and file provenance remain UNVERIFIED; Premium Fusion M15 ACCEPTED (tf 900, sha 9bf23fa6…865d9), M5 registration untouched; branch protection verified; automated trading disabled.

## Dec 10 update: Premium Fusion hash investigation; Step Index terminal evidence
See docs/COMPLETION_LEDGER.md (last two sections). M5 vs M15 Premium Fusion source difference is line endings only (CRLF vs LF); logic identical; both registrations untouched. Step Index: volume_step and account_specifications VERIFIED (demo terminal, scoped); swap/timezone, spread distribution, feed identity pending; gate closed. Owner next: 24-hour QuorumSpreadMonitor (updated version in the ZIP) and QuorumFeedExport.

## Dec 10: byte-level confirmation of the M5/M15 difference
The owner's original uploaded file (`XAUUSD_Premium_Fusion_v1_05.pine`, 34,293 bytes, LF line endings) has SHA-256 `9bf23fa6fe4ff1d174ac50a69b3fd3cbce5f298c782e7b493c9c9784509865d9`, exactly the stored M15 hash. Converting that same file to CRLF line endings gives `7c33930f3979a724318ea0b58be2db55e72b860d4495b2cd5e461adba540fe93`, exactly the stored M5 hash. The two registrations are therefore the same source in two line-ending forms: formatting-only, no strategy change. Neither registration was modified.

## Dec 11 update
See docs/COMPLETION_LEDGER.md (last section): Premium Fusion M5 round died on a missing instrument tick size (fail-closed); runner now reports INSTRUMENT_METADATA_REQUIRED; owner supplies the tick size via lab_control instrument:<SYMBOL>. M15 stream 373 qualified bars of 976.
