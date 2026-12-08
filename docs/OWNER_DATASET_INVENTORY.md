# Owner-supplied candle files: inventory (2026-12-08)

Produced with `tools/inspect_candle_file.py`. It reports what each file says and infers nothing: timestamps are as written, and the
provider, timezone, quantity step and bid/ask convention are **not recorded in any file**. The files stay in the owner's uploads and are not committed.

## Result
**No file can be qualified.** Every file lacks a recorded provider identity and a timezone, and the upload workflow requires both
(`utc_offset_seconds`, price convention, provider label). Quorum will not guess them. All the files are therefore preserved here as
**unqualified datasets**, and the missing items are listed below.

| File | SHA-256 (first 16) | Rows | First .. last (as written) | Notes |
|---|---|---|---|---|
| XAUUSD_M15.csv | 28a17f3bbe36593a | 200,000 | 2018-06-14 03:30 .. 2026-11-27 19:30 | headerless, comma, last column is the timeframe, not volume; ordered, no duplicates, OHLC valid |
| XAUUSD_M15_202312010000_202611271945.csv | b6705e7782a03949 | 70,551 | 2023-12-01 00:00 .. 2026-11-27 19:45 | MT5 tab export with `<TICKVOL>`, `<SPREAD>` (spread column present but its unit is not stated) |
| XAUUSD_M15_202312010000_202609160345.csv | 2eb5cad177b87871 | 65,855 | 2023-12-01 00:00 .. 2026-09-16 03:45 | same layout, a **different feed**: spread column ~100x larger than the file above |
| XAUUSD_M5.csv | 63f6bd996c6b2a5c | 200,000 | 2024-02-05 05:20 .. 2026-11-27 19:40 | headerless |
| XAUUSD_M1.csv | 0e4785e9847990ea | 200,000 | 2026-05-08 04:44 .. 2026-11-27 19:44 | headerless |
| USA30IDXUSD_M5.csv | dfa318979082eabe | 200,000 | 2023-12-27 11:05 .. 2026-11-27 18:10 | headerless |
| 853fd60e-USA30IDXUSD15.csv | 0d4d52e9cd4b2378 | 200,000 | 2018-02-01 17:15 .. 2026-12-02 10:45 | headerless, tab |
| 22197cd6-BTCUSD15.csv | 81e1c7d8bcf7f084 | 200,000 | 2021-02-25 11:30 .. 2026-12-03 00:45 | 7 days a week |
| 34cfd807-BTCUSD5.csv | 8916f86f796b9d54 | 200,000 | 2025-01-06 11:00 .. 2026-12-03 00:55 | 7 days a week |
| Other uploads | see `tools/inspect_candle_file.py` | | | USATECH, DEU, XAG, Step Index and the daily "historical data" files; same missing provenance |

Each of the 200,000-row files is a capped "last N bars" export. The start date is an artefact of the cap, not a market boundary.

## What the files do show (facts, not provenance)
- `XAUUSD_M15.csv` and the `...202611271945` export carry the same clock: with a 0 h shift 19,962 of 20,000 sampled closes agree; with ±1 h to ±3 h
  shifts about 3,400 to 6,000 do. They very likely come from the same feed. That is not a provider identification.
- The `...202609160345` export disagrees with the other two on about 4% of shared stamps and has a different spread column, so it is a different feed.
- Gold and indices have Sunday rows and no Saturday rows. BTCUSD has all seven days. Weekly and daily gaps are present (about 49 h weekly, about 1 h daily
  for gold). The files do not say which gaps are scheduled closures.
- The Nov 27 early closures stay unexplained until there is evidence.

## Exact information needed to qualify any of them (owner action)
1. Broker/provider and server of each MT5 export, and the symbol name exactly as the platform shows it.
2. The server clock offset from UTC. This includes the daylight-saving rule if it follows one.
3. Whether prices are bid or last, and the unit of the `<SPREAD>` column.
4. For Premium Fusion research: `mintick`, `pointvalue` and the quantity step of the instrument.
