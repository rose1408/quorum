# Online data sources for Premium Fusion M15 and the four active markets (review of 2026-12-18)

Scope: genuine gaps only. Provider terms below are a reading of public pages by a non-lawyer; nothing is imported or stored from any new source until the owner approves it. Restricted Exness exports and Deriv exported files remain unprocessed; the Exness public tick archive is also not used because the owner's Exness support advice was local analysis only (the tick import is disabled).

| Market | What exists online today | Gap |
|---|---|---|
| XAUUSD | `BIQUOTE_AGGREGATE` M5/M15 collected live (weeks of history, collected since early December; strict gap handling); Deriv `frxXAUUSD` collection stopped 2026-12-02 | Premium Fusion M15 needs a deep, properly identified XAUUSD M15 history; stored history is short. The strategy was authored on DERIV:XAUUSD in TradingView and is intended for Exness Standard XAUUSDm, so neither the Biquote aggregate nor any other feed may stand in for either without the difference being recorded |
| US30 | `BIQUOTE_AGGREGATE` M5 | Depth |
| BTCUSD | `BIQUOTE_AGGREGATE` M5; Coinbase Exchange `BTC-USD` candles exist (public market data API, native 5-minute granularity, missing candles where no trades occurred) | Not yet collected as a separate provider; its market-data terms were not fully read |
| Step Index | `DERIV_PUBLIC` M5 (3,400+ bars), cTrader Demo native M5 | Depth; swap and feed identity evidence; Deriv exported files not usable |

Candidates (none approved):
1. **Coinbase Exchange API (BTC-USD).** Public market-data API, free, rate limited. Its Market Data Terms of Use apply to access; the page found says the API is subject to those terms, and whether private research storage is permitted was not established here. Action: owner or ChatGPT reads the terms; if permitted, add as its own provider (never mixed with Biquote or Binance).
2. **Dukascopy historical data feed.** Free downloads advertised, covers gold and indices; their terms of use were not located in readable form, and third-party tool vendors note users remain bound by Dukascopy's license. Status: terms unverified; treat as a candidate only after the terms are read; own provider label; never mixed with other feeds.
3. **Deriv public API history** (`frxXAUUSD` M15, existing collector capability). The live API collection is already part of Quorum; the unresolved permission concerns exported files. Re-enabling XAUUSD collection would only add data going forward (a slow way to build M15 depth). Needs owner decision.
4. **TradingView** is not used (no public data API; unofficial endpoints likely breach terms).

Recommendation: the genuine gap is depth of XAUUSD M15 history on a feed that matches the strategy's intended venue. No free, clearly permitted, matched source is established today. The honest status is "Premium Fusion M15 research on a matched online dataset is blocked by data availability and data rights", not a substitute dataset. Next evidence step, no cost: obtain written terms for Dukascopy and Coinbase, and the owner's decision on resuming Deriv public XAUUSD collection with its own provider label.
