# Data and trade-list uploads (Strategy Evolution Lab)

Private, owner-only (Cloudflare Access), research only. Real trading does not exist.

## What can be uploaded on the website (`/lab`)
| Kind | Limit | Required, never guessed |
|---|---|---|
| Pine source (`.pine`) | 256 KB | market |
| Candle export (`CANDLES`, `.csv`/`.txt`) | 8 MB | market, provider label, timeframe (M5/M15), UTC offset of the file clock in seconds, price convention (bid/ask/mid/last/unknown) |
| TradingView trade list (`TRADES`, `.csv`) | 2 MB | market, provider label, UTC offset of the chart clock |
| Tick archives | not uploadable | too large for D1; the runner imports them with `quorum/exness_ticks.py` after the owner confirms the data terms |

## How it works
1. The browser hashes the whole file (SHA-256), splits it into 150,000-byte pieces, and sends each piece with its own hash. A failed piece is retried; a stopped upload is resumed by choosing the same file again (finished pieces are kept, duplicates are harmless).
2. The Worker checks owner authentication, same-origin, a single-use nonce, the exact piece length and the piece hash, then stores the piece in D1. Nothing is trusted yet.
3. `finish` checks every piece and the total size, then marks the file `PENDING_VALIDATION`.
4. The runner re-assembles the file, re-checks size and SHA-256, parses it with the declared timezone, imports it as an immutable dataset (or trade list), runs the qualification, and records the result. Unusable files are `REJECTED` with a reason; their pieces are kept.
5. Uploads left unfinished for 24 hours are aborted and their pieces freed.

## Budgets and limits (fail closed)
- Pending bytes across unprocessed/rejected files: 40 MB. Active uploads: 5. New uploads per day: 20.
- One request body is at most about 200 KB, far below Cloudflare's request limit; one D1 row at most about 200 KB, far below D1's 2 MB row limit.
- Duplicate files (same hash, market, provider, timeframe, offset, convention) are recognised and not stored twice.

## Qualification of uploaded candles
No session calendar is certified for owner-supplied feeds, so every gap needs evidence. Continuous data qualifies; data with weekends or holidays is `NOT_QUALIFIED` (or `QUALIFIED_TAIL_ONLY`) until closures are evidenced. This is deliberate. A dataset's provider id carries the price convention (`MT5_EXPORT_BID`), so conventions never mix.

## Fixtures
A fixture upload uses `fixture: true`, a `FIXTURE_*` symbol and a `FIXTURE_*` provider. It is labelled everywhere, is never one of the runner's real research targets, and never creates notifications or discovery alerts.
