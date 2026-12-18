# Plan to restore Deriv public XAUUSD collection (PLAN ONLY; the collector is not activated)

## What exists
- Provider label `DERIV_PUBLIC`, instrument `frxXAUUSD`, M5 and M15 bars were collected until 2026-12-02 (M5 457 bars, M15 282 bars) and stopped after `DERIV_UPGRADE_HTTP_429` caused by shared GitHub egress (docs/HISTORICAL_DATA_SOURCES.md). Step Index on the same provider continues.
- Deriv's public market-data endpoint `ticks_history` needs no authentication and supports candle style with granularity 300 and 900 (Deriv developer documentation, retrieved 2026-12-18). The documented granularity list is a fixed set in one version and "any integer" in the newer one, so the exact accepted values must be confirmed by a live request before activation.

## Checks required before activation (none done yet)
1. **Permitted API use.** Deriv publishes "API Users" terms (version R26|02, updated 2026-05-25) that grant a limited, revocable licence to use the API to develop, test and support an application and list prohibited uses. A reading of the whole terms against storing market data for private research is still required; it is not established here.
2. **Historical retention.** Whether `ticks_history` returns M15 candles far enough back to cover years is unverified (previous probe could not confirm depth). It must be measured with a read-only request for an old start time; only returned bars may be stored.
3. **Instrument identity.** `frxXAUUSD` on Deriv is Deriv's own gold quote. The TradingView symbol `DERIV:XAUUSD` is believed to come from the same broker but that is not verified, and neither is the same feed as Exness `XAUUSDm`. Provider identity and the instrument's specification are stored separately; no claim of equality is made.
4. **Timeframe.** M5 and M15 only, matching the existing collector; M15 is the primary Premium Fusion profile, M5 its own separate profile.
5. **Rate limits.** The earlier failure was a 429 from shared egress. Documented limits apply per connection and per user; the restored collector must keep to the smallest request rate that fills its window, respect Retry-After, back off, and never retry in a tight loop. The exact public limit must be read from the Deriv limits page before activation.
6. **Provenance.** Each stored bar keeps provider `DERIV_PUBLIC`, symbol, timeframe, and collection time; gaps stay gaps (no interpolation); sessions use the market's closed windows as declared by evidence, not assumed.

## Recommendation
If the owner and the terms review authorise it, resume collection under the existing `DERIV_PUBLIC` identity for XAUUSD M5 and M15 only, with no mixing with `BIQUOTE_AGGREGATE`, Exness, or TradingView data. Collection only adds bars going forward, so reaching useful M15 depth is slow unless the history request in item 2 returns older bars. Premium Fusion M15 research on a matched feed stays blocked until enough authorised bars exist and the identity question in item 3 is settled by evidence. Activation needs the owner's approval; nothing has been changed.
