# Historical data sources for XAUUSD, US30 and BTCUSD (assessment of 2026-12-08)

Purpose: find genuine candles at no cost to extend or cross-check Quorum research history. Biquote returned no candles for the
historical gaps (statuses `GAP_REPAIR_EMPTY_UNVERIFIED`), so the existing dataset cannot be repaired from it.

Evidence labels used below: **VERIFIED** = retrieved in this session (2026-12-08) from the real endpoint; **DOCUMENTED** = taken
from the vendor's public documentation, not exercised; **UNVERIFIED** = could not be reached or confirmed. Licensing notes are a
reading of public terms, not legal advice: confirm the terms before relying on any source for anything beyond private research.

## Rules that apply to every source (non-negotiable)
1. Every source is an independent provider dataset with its own `provider` label (examples: `EXNESS_TICKS_M5`, `COINBASE_EXCHANGE`,
   `BINANCE_SPOT`). A dataset id is a hash of symbol, provider, timeframe and candles (`quorum/data_import.py`), so two providers can
   never collide.
2. Never use one provider's prices to fill a hole in another provider's dataset. A hole stays a recorded defect until its own provider
   supplies the bar. The existing `BIQUOTE_AGGREGATE` defects (Nov 27 early stop, Dec 1 hole, Dec 4 Friday final bars, BTCUSD Dec 6)
   remain open; none of the sources below repairs them.
3. Each import records the source file hash, the UTC offset or timezone assumption, the aggregation rule (for ticks), the bid/ask
   choice, and the qualification verdict (`quorum/data_qualification.py`). Missing bars are reported, never interpolated.
4. Imported history is research evidence about that provider's price feed. It is not execution evidence for any broker, and signal or
   backtest output on it is not evidence of profitability or demo readiness.
5. Sessions differ per provider. The NY17-v1 calendar describes the Biquote/CFD feed Quorum collects live; it must not be applied
   to another provider without that provider's own session evidence. Each dataset carries its own calendar and qualification.

## Summary and recommendation

| Market | Best free source for research history | Why | Main limits |
|---|---|---|---|
| XAUUSD | Exness public tick archive (VERIFIED), aggregated by Quorum to M5/M15 | Real bid/ask ticks, UTC millisecond stamps, at least 2018 to the current month, no login | Ticks need aggregation (a documented, recorded rule); Exness terms not reviewed; execution assumptions are Exness's |
| US30 | Exness public tick archive (VERIFIED file sizes; first rows not read), at least 2021 | Only no-login free source verified to carry US30 | Index CFD with Exness sessions and rollover; Dukascopy `USA30.IDX/USD` is a documented alternative but not retrieved |
| BTCUSD | Coinbase Exchange `BTC-USD` candles (VERIFIED API) for USD pricing and TradingView `COINBASE:BTCUSD` parity; Binance `BTCUSDT` (VERIFIED API) as a second independent source | Real exchange candles, native 5-minute granularity | Missing candles where no trades occurred; Binance is USDT not USD; Binance bulk-file terms restrict use |

None of this changes the live collector, and none of it is a basis for claiming a strategy works.

## Source by source

### Exness public tick history (VERIFIED)
- Instruments: ticks for each listed symbol. Checked by HTTP HEAD (file sizes) on `ticks.ex2archive.com/ticks/<SYMBOL>/<YYYY>/<MM>/Exness_<SYMBOL>_<YYYY>_<MM>.zip`:
  `XAUUSD` 2018-01 through 2026-12 present (2026-11 file 78.6 MB); `US30` 2021-01 through 2026-11 present; `USTEC` 2026-11 present;
  `BTCUSD` 2026-11 present (57.8 MB). Account-type suffix variants (`XAUUSDm`, `US30m`, `BTCUSDm`) exist as separate files; `XAUUSD_o` is 404.
- Read test: a 60 KB range request returned a valid zip entry `Exness_XAUUSD_2026_11.csv`; the first rows are
  `"exness","XAUUSD","2026-11-01 23:01:30.162Z",3885.209,3885.447` (columns Exness, Symbol, Timestamp, Bid, Ask).
  So timestamps are UTC with millisecond precision (the `Z` suffix) and the Sunday open of that month appears at 23:01 UTC.
- Timeframes: none natively; ticks only. M5/M15 bars must be built by Quorum, with the rule written into the dataset record
  (for example: bid price, bar open time = floor to the timeframe in UTC, open = first tick, close = last tick, no volume). Bid and
  ask give a spread estimate that is Exness's quote, not a fill.
- Access: anonymous HTTPS download, no authentication. Whole months are large (50–350 MB zipped); the browser could stream a range,
  but the project shell cannot reach this host, so a bulk download must be done by the owner or from a runner that has egress.
- Cost: none seen. Licensing: terms not reviewed here; Exness describes the data as tick history for its own symbols.
- Sessions: Exness feed, includes its own daily break and weekend gap (first tick 2026-11-01 23:01 UTC). Needs its own calendar evidence.
- Quorum import: needs a small tick-to-candle aggregation step that does not exist yet (the importer takes candle CSV). That is a new
  production feature and needs separate authorization. Until then the aggregate can be built outside Quorum and imported through
  `parse_candles_csv` with provider `EXNESS_TICKS_M5` and an explicit UTC offset of 0.
- TradingView parity: only if the TradingView chart uses the same Exness feed (TradingView offers `EXNESS:` symbols for some
  products; not verified here). Otherwise parity is not valid.
- Suitability: good for independent research on XAUUSD and US30; the best free candidate found.

### Dukascopy (UNVERIFIED retrieval)
- DOCUMENTED: free historical data feed with ticks and candles including XAU/USD and the USA 30 Index (`USA30.IDX/USD`), formats
  csv/txt/bin, history for US30 from about 2013 per third-party tooling.
- Attempted: HTTPS requests to `datafeed.dukascopy.com/datafeed/...` from the browser tab returned 404 for a daily 5-minute candle
  path, 503 for tick and 1-minute paths, and then hung. Nothing was retrieved, so coverage, timestamps and format are unconfirmed.
  The 503s may be rate limiting or availability; retrying is a bounded task (one request per minute, three attempts, stop).
- Binary `.bi5` files are LZMA-compressed and need a decoder (Python `lzma` can read them). Month in those paths is zero-based.
- Cost/licensing: free to download per Dukascopy; redistribution and commercial use limits not reviewed.
- Status: keep as the second independent source for XAUUSD and US30 once retrieval is proven; never mix with Exness.

### TradingView (DOCUMENTED)
- No public data API. The chart export is a manual CSV of the data loaded on the owner's chart, a paid-plan feature. Scraping
  unofficial endpoints likely breaches the terms and is not used.
- Value: the TradingView export is the parity reference (trade list and candles from the exact chart). It is the only source that
  guarantees "same feed, same bars" for Premium Fusion v1.05 parity. Timeframes: whatever the chart shows. Timezone: the chart's
  timezone, which the export does not state, so the importer needs it supplied explicitly.
- Quorum import: supported now (`parse_candles_csv`, `parse_tv_trades`, `parity_report`); see PREMIUM_FUSION_BASELINE_PROCEDURE.md.
- Suitability: required for parity; not a bulk research source (export size limited by what the chart loads).

### Binance (BTCUSD only) (API VERIFIED, bulk files UNVERIFIED)
- API: `data-api.binance.vision/api/v3/klines?symbol=BTCUSDT&interval=5m&startTime=<ms>&limit=<n>` returned real 5-minute klines
  for 2026-12-07 (open time in milliseconds; open, high, low, close, volume, close time, quote volume, trades). No authentication.
- Quote asset is USDT, not USD: a different instrument from `BTCUSD` and from Coinbase `BTC-USD`. Label it `BINANCE_SPOT` with symbol
  `BTCUSDT` mapped to research market BTCUSD only by an explicit note, never silently.
- Bulk: `data.binance.vision` publishes daily and monthly kline zips with checksum files (DOCUMENTED). Fetch tests from the browser
  did not complete (a HEAD for one daily file failed, a monthly checksum path returned 404), so file availability is unverified.
- Licensing: Binance Vision publishes dataset terms (version dated Aug 2026) restricting use of the datasets and derived data.
  Review before storing bulk files in Quorum; the API for small ranges is not the same as bulk redistribution, but confirm.
- Sessions: 24/7 spot; no market closures, so gaps are real defects or exchange outages.
- TradingView parity: `BINANCE:BTCUSDT` on the chart.

### Coinbase Exchange (BTCUSD only) (VERIFIED)
- API: `api.exchange.coinbase.com/products/BTC-USD/candles?granularity=300&start=<ISO>&end=<ISO>` returned real 5-minute candles
  for 2026-12-07 00:00–01:00 UTC. Row format `[time_epoch_seconds, low, high, open, close, volume]` (note the order).
- Granularities (DOCUMENTED): 60, 300, 900, 3600, 21600, 86400. At most 300 candles per request, so about one day per request at M5.
  No candle is published for an interval without trades, so some bars can be absent; those stay recorded gaps. No authentication.
- Cost: free. Licensing: public market-data API terms apply (not reviewed here).
- Sessions: 24/7 with occasional maintenance. TradingView parity: `COINBASE:BTCUSD`.
- Quorum import: convert the JSON to candle CSV with `time,open,high,low,close,volume` (mind the column order), provider
  `COINBASE_EXCHANGE`, UTC offset 0.
- Suitability: best BTCUSD source for USD pricing and the simplest verified API.

### cTrader-compatible brokers (UNVERIFIED, depends on owner approval)
- The Worker already contains a view-only cTrader demo reader (`cloud/ctrader.mjs`) that can read M5 trendbars for one account at
  a time, but the cTrader application approval is still pending (see PROJECT_STATUS). No candle has been retrieved from it.
- Historical depth, instruments and timeframes depend on the specific broker's symbol list and cTrader Open API limits. Authentication
  is OAuth with a cTrader ID; scope would be view-only. Cost: free with a demo account. Licensing: the broker's data terms.
- Suitability: candidate for broker-specific execution-realistic research after approval; not available now.

### Deriv (existing capability; history retrieval UNVERIFIED today)
- Instruments in Quorum's map: `frxXAUUSD` (gold), `OTC_DJI` (US30; a Deriv index product, not the same feed as Biquote or
  Exness), crypto BTC symbols. Production evidence in the database: `DERIV_PUBLIC` XAUUSD M5 457 bars (2026-11-30 to 2026-12-02), M15
  282 bars, US30 M5 203 bars, Step Index M5 3,433 bars to the present. XAUUSD and US30 Deriv collection stopped on 2026-12-02 after
  the shared-egress `DERIV_UPGRADE_HTTP_429` failure.
- API (DOCUMENTED): `ticks_history` with `style: candles` and a `granularity` such as 300; no authentication for market data; request
  count limits apply. A WebSocket probe from the browser tab failed with a connection error, so history depth was not confirmed today.
- Suitability: useful only as an independent third provider; very short stored history; not a historical-repair source.

## Compatibility with the existing import system
- Candle CSV with a time column (epoch or ISO with offset), open, high, low, close: supported. Naive timestamps need an explicit
  offset. Size cap 8 MB and 400,000 rows per upload; split larger ranges by month.
- Tick files: not supported; aggregation must be done and documented first (needs production code authorization to automate).
- Provider labelling: the Worker upload route fixes provider to `BIQUOTE_AGGREGATE` and M5 for strategy source only. Candle datasets
  use the library path described in PREMIUM_FUSION_BASELINE_PROCEDURE.md with the provider set explicitly.

## Proposed next steps (no code changes)
1. Owner: choose whether to download the Exness monthly files and the Coinbase daily candles (the project shell has no egress to these
   hosts; the browser retrieval works for small ranges only).
2. Prove Dukascopy retrieval with three spaced attempts; record the result either way.
3. Review the terms for Exness, Dukascopy, Binance and Coinbase before storing bulk data.
4. Keep every dataset qualification separate; the 1,000-clean-bar rule stays only an initial gate.
