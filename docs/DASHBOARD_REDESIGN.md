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
| Advisory evidence Q&A, news, strategy ideas, V12 charts, shadow accounts | Remain at `/advisory`, `/dashboard`, `/dashboard/classic` (not yet folded in) |

Not yet consolidated (still available at their original URLs): candle charts, V12 coverage/regime panels, shadow-account panels, advisory Q&A and news. Folding these in is a follow-up after owner review.

## Design choices
- Server: one new read-only owner-authenticated endpoint `/api/app/summary` (one set of D1 reads per minute, memoised); everything else reuses existing endpoints. Research details (`/api/research`) load only when requested.
- Client: vanilla JS, `textContent` rendering only, hash routes (`#/markets/US30`), refresh/back/forward safe, polling paused while hidden, stale data labelled (never shown as live), dark/light themes, keyboard-accessible.
- Real data only. The only static content is the "tracked requirements" list, labelled as mirroring the completion ledger.
- Stage labels: DRAFT/VALIDATED/BACKTESTED → Provisional; STRESS_TESTED/PROSPECTIVE_TESTING → Research-qualified; REVIEW_ELIGIBLE → Demo-eligible; REJECTED → Rejected. No gate changed.
