# Unified dashboard redesign (preview at `/app`)

Status: **preview only** — branch `feature/unified-dashboard`, draft PR. `/dashboard`, `/dashboard/classic`, `/advisory`, `/lab`, every `/api/*` route and the OAuth callback are unchanged, so bookmarks and integrations keep working. Nothing here replaces production until the owner approves.

## Phase 1 — audit of the existing interface
Four pages and ~9 endpoints:

| Page | Content | Data source |
|---|---|---|
| `/dashboard` | Market advisory home: per-market cards, researched strategy ideas, live conditions, news, workers | `/api/home`, `/api/strategy/:id` |
| `/dashboard/classic` | 37 technical sections: charts, stream health, V12 coverage, data quality, calendar evidence, rules, registry, trials, shadow accounts, cTrader connect, collector diagnostics, events | `/api/research`, `/api/ctrader/*` |
| `/advisory` | Market advisory and evidence Q&A | `/api/advisory`, `/api/advisory/explain` |
| `/lab` | Strategy Evolution Lab: upload, chunked data/trade-list import, email, stages, uploads, paper testing, rejected, experiments, datasets/quality, runner/quota | `/api/lab/*` |

Duplication/confusion found: market status appears on three pages; "Collection DISABLED" is hard-coded in the classic cTrader panel although native collection is now live; rejection codes are shown raw; stored and qualified candle counts are never shown side by side; Step Index is labelled "(paused)" on the home page.

## Capability map (every capability keeps a home)
| Existing capability | New location |
|---|---|
| Market cards, freshness, stored bars | Markets (stored vs qualified, per provider) |
| Data quality, gaps, qualification | Markets → expand market |
| Collector/gateway health, events, heartbeats | System → Data collectors / Technical diagnostics |
| cTrader connect (fetch-based, CSP-compatible) and status | System → cTrader Open API (same endpoints and header) |
| Strategy upload + Pine validation, library, history, export | Strategy Lab |
| Experiments / Scenario A/B, paper testing, rejected history | Strategy Lab, Discovery |
| Pause/resume research | Strategy Lab |
| Candle/trade-list chunked importer | Linked from Strategy Lab to `/lab` (unchanged) |
| Email status, test notification, daily report | Reports, System → Notification delivery |
| Discovery/research rounds | Discovery, Reports |
| Runner health, jobs, read budget | System |
| Advisory evidence Q&A, news, charts, V12, shadow accounts, importers | Folded into `/app` (see parity checklist below); originals remain available |

All previously unconsolidated items are now inside `/app`. The legacy pages stay operational and unchanged except for the corrected collection status.

## Design choices
- Server: one new read-only owner-authenticated endpoint `/api/app/summary` (one set of D1 reads per minute, memoised); everything else reuses existing endpoints. Research details (`/api/research`) load only when requested.
- Client: vanilla JS, `textContent` rendering only, hash routes (`#/markets/US30`), refresh/back/forward safe, polling paused while hidden, stale data labelled (never shown as live), dark/light themes, keyboard-accessible.
- Real data only. The only static content is the "tracked requirements" list, labelled as mirroring the completion ledger.
- Stage labels: DRAFT/VALIDATED/BACKTESTED → Provisional; STRESS_TESTED/PROSPECTIVE_TESTING → Research-qualified; REVIEW_ELIGIBLE → Demo-eligible; REJECTED → Rejected. No gate changed.


## Feature-parity checklist (legacy page → `/app`)

| Legacy capability | Legacy location | `/app` location | Status |
|---|---|---|---|
| Candlestick chart, OHLC hover, bars/scroll, Manila axis, gap markers | classic Markets | Markets → stream → "Price chart and technical details" (lazy) | Done |
| Technical observations, data quality, cross-timeframe, calendar evidence, latest candles | classic Markets | same panel | Done |
| Market news (high-impact USD releases) | /dashboard, /advisory | Markets → "Upcoming high-impact USD releases" | Done |
| V12 coverage, regime, experiments, leaderboard, statistics | classic Market Data/Learning | Discovery → "Research coverage, regime and experiments (V12)" | Done |
| Registry, supervisor jobs, lineage, notifications, adaptive vs control | classic Strategy Lab/Learning | Discovery → "Research registry, lineage and comparisons" | Done |
| Advisory Q&A | /advisory | Discovery → "Ask the advisory" | Done |
| Shadow accounts, risk reservation book, simulated trades | classic Virtual Portfolio | System → "Shadow accounts and independent virtual risk" | Done |
| Real-rule state and signals | classic Strategy Lab | System → "Real-rule observations" | Done |
| Candle importer and TradingView trade-list importer (chunked, sha256, 4 retries) | /lab | Strategy Lab → "Import historical candles or a TradingView trade list" | Done |
| Strategy upload, history, Pine export, pause/resume, test notification | /lab | Strategy Lab, System | Done |
| Broker connections, cTrader Connect (fetch + `X-Quorum-CT-Start`, `redirect:'error'`, Spotware-prefix check) | classic System Health | System → Broker connections / cTrader Open API | Done |
| Collector health, gateways, runner, budget, events | classic System Health | System | Done |
| Tick archive import | /lab (runner) | unchanged (runner-side) | Not applicable |

## Provenance labels
Every card is tagged LIVE (measured from production moments ago), HISTORICAL (result on past data), LEDGER (hand-maintained completion ledger) or UNAVAILABLE.

## Classic dashboard fix
The cTrader panel previously hard-coded "Collection DISABLED". It now reads the native stream from the live research payload ("Native collection: ENABLED · status"); trading remains DISABLED. `/dashboard` no longer labels Step Index "(paused)".

## API changes
New: `GET /app`, `GET /app/`, `GET /api/app/summary` (owner-only, no-store, 60 s per-isolate memo). No existing route, method, or response changed.

## Rollback
Redeploy the previous main-branch `cloud/dist/worker.single.mjs`. `/app` is additive, so removal needs no data change.
