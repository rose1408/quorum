# Quorum full-application audit: completion ledger

Branch `audit/full-repair-2026-12` (from main fa96e23). One ledger, updated per batch. Not deployed, not merged.
Test status labels: LOCAL = run in this branch; CI = GitHub Actions; LIVE = verified against production D1; CERTIFIED = independent research sign-off (none yet).

## Subsystem status

| Subsystem | Status | Evidence |
|---|---|---|
| News collector (GitHub Actions, `news-core.mjs`) | PARTIAL, repaired in batch 1 | Run 47203766026 failed at 21:10Z on Dec 3, inside the D1 free-tier read-limit window. Cause is the quota, not the SQL (13 params x 7 rows = 91 per statement, under the 100 limit; same SQL succeeded on Dec 2 and after the reset). The collector discarded the D1 response body, so this could not be proven from the log; diagnostics added. FRED actual for Unemployment Claims (2026-12-03) verified LIVE: 181K, source FRED. |
| Deriv/Step Index collector loop | PARTIAL, repaired in batch 1 | Run 47220690157 failed because GitHub reported the hosted runner lost communication after 2h20m (not an application error). The restart was a step in the same job, so nothing restarted the chain; the 4-hourly cron net did (run 47240961523). Restart is now its own job. |
| Collector-vs-fallback arbitration | COMPLETE | `githubCollectorFresh` requires status ONLINE and heartbeat < 720 s, so a stale collector cannot suppress the Worker fallback. |
| D1 read efficiency | PARTIAL, repaired in batch 1 | See "D1 findings". |
| Single-file Worker bundle | PARTIAL | `dist/worker.single.mjs` is not self-contained: it imports `ctrader.mjs`, `research-v12.mjs`, `v12-acceptance.mjs`. Those three match `cloud-production-baseline/` byte for byte. `cloud-production-baseline/worker.mjs` is an old snapshot (166 differing lines) and is reference only. |
| Deployed Worker vs repo | UNVERIFIED | Last deploy via dashboard editor was bundle e1e8163 (version 8c9e56bf). Not re-hashed against production in this batch. |
| Rule runner (US30 dip, US30 all-day, gold fusion) | COMPLETE | LOCAL tests. |
| USTEC / DE30 | RETIRED | Removed from live code, bundle and dashboard; guarded by a bundle test. Offline study and D1 evidence kept. |
| Step Index research | RETIRED (paused) | Collector kept for maintenance. |
| Session-aware V8/V12 windows (Stage 3.1) | NOT STARTED | Uninterrupted-epoch check still blocks session markets. |
| Evidence model, champion-challenger lifecycle (3.2, 3.3) | NOT STARTED in this batch | Existing evolution modules not yet audited. |
| Evolution Lab, uploads (Stage 4) | NOT STARTED | |
| Persistent paper simulation (Stage 5) | NOT STARTED | Several simulators exist; not yet compared. |
| Dashboard views (Stage 6) | NOT STARTED | |
| Discovery alerts (Stage 7) | NOT STARTED | |
| Security audit (Stage 8) | DONE (source review) | See `SECURITY_REVIEW.md` Stage 8 section: 1 fixed finding (interpreter recursion), 5 low open findings, no independent pentest. |

## Batch 1 (2026-12-04): operational blockers

Defects fixed
1. D1 REST failures lost their cause. `d1Client` now throws `D1_QUOTA_EXCEEDED` or `D1_HTTP_<status>` with a bounded, redacted `.detail` and the API error code. SQL and parameters are never included.
2. News `run()` crashed without a heartbeat when `storeEvents` failed. It now records `FAILED_<code>` and returns diagnostics.
3. Deriv restart chain depended on the collector job surviving. Moved to a separate `restart` job (`needs: collect`, `if: always()`). Concurrency group keeps one running plus one pending run. Takes effect only once merged to main (workflows run from main).
4. **Regression from the earlier read fix:** replacing `COUNT(*)` with `MIN(epoch),MAX(epoch)` in one SELECT still read the full range (production: 1,265 rows for US30 M5). SQLite only uses the one-row shortcut for a single MIN or MAX. Scalar subqueries read 2 rows (measured LIVE). Fixed in `home.mjs` and the dashboard state query; the classic dashboard `COUNT(*)` per stream was also removed (bar counts are now labelled approximate span).
5. Flaky test: `scheduler heartbeat survives an empty enabled set` depended on the wall clock (Step Index turn runs in the first minute of each 5-minute window). Clock pinned.

Added
- `read-budget` meter in the scheduled handler: counts `meta.rows_read`, keeps a UTC-day total in `quorum_read_budget` (`cloud/read-budget-schema.sql`, additive, rollback `DROP TABLE quorum_read_budget`), sheds work at 70% (advisory refresh, Step Index research) and 95% (news, watchdog, research) of a 4M soft budget. Candle collection and rules never shed. Absent table means no shedding. Dashboard/API reads and GitHub collector reads are not counted.
- Tests: `query-shape.test.mjs`, `release-integrity.test.mjs` (stale-bundle detection, deterministic build, known external modules, retired markets, restart job), `read-budget.test.mjs`, two collector regression tests.

D1 findings (LIVE, 2026-12-04)
- `quorum_candles` holds about 7,700 rows in total; its primary key `(symbol, provider, timeframe_seconds, epoch)` is the correct composite index and covers all candle queries. No new index needed.
- The 10M-row day came from query volume (per-minute `SELECT DISTINCT provider` across six rules plus counts), not table size.

Tests (LOCAL)
- Node: 181 pass, 0 fail (3 consecutive runs). Python unit: 256 OK. Python system evaluations: 17/17.

Database changes: none applied to production. Migration to apply when the owner approves: `cloud/read-budget-schema.sql`.
Differences from production: all changes are branch-only. Production still runs bundle e1e8163, which has the combined MIN/MAX scan.
Outstanding owner decisions: approve deploying this branch's bundle and applying the budget table; merge for the workflow restart change to take effect.

## Batch 1 release candidate: CI results (2026-12-04)

Release commit `b981128` on `release/batch1-reliability-2026-12` (draft PR #5). GitHub Actions: Quorum tests (run 47254085181) success; Quorum narrow security checks (47254085187) success; Quorum cloud unit tests (47254085161) success. Local success is not live production acceptance. Nothing is merged or deployed. Required before release: D1 Time Travel bookmark taken immediately before deploy, migration review of `cloud/read-budget-schema.sql`, and explicit owner authorization. Rollback: redeploy Worker version 8c9e56bf (bundle e1e8163), revert the merge, `DROP TABLE quorum_read_budget`.

Read-budget coverage (corrected): counted per source in `quorum_read_budget` rows (PK day,source): Worker scheduled runs, Worker HTTP requests (lower bound, batched at most once a minute per isolate), and the two GitHub collectors (`github-deriv`, `github-news`). NOT counted: Cloudflare dashboard, MCP and wrangler queries. Coverage is reported as incomplete in the API and dashboard.

## Stage 3 (2026-12-04): session-aware research windows, LOCAL ONLY (audit branch, not in the Batch 1 release)

Design: `cloud/session-calendar.mjs`, calendar `NY17-v1` (New York 17:00-18:00 ET daily break; Fri 17:00 ET to Sun 18:00 ET weekend; US DST). Gap classes CONTIGUOUS / CLOSURE / MISSING / MISMATCH. No holiday knowledge: unexplained gaps (holidays, early closes, missing data) are MISSING and fail closed.
Scope: XAUUSD and US30 on BIQUOTE_AGGREGATE only. BTCUSD, Step Index and other providers remain strict.
Frozen evidence protection: activation instant `SESSION_CALENDAR_ACTIVE_FROM` = 2026-12-07 00:00 UTC. Any window whose cutoff or forward start precedes it keeps the original strict rule, so nothing frozen earlier is reinterpreted. V3 and V9 cycles only drain old frozen trials and stay strict.
Lifecycle covered: V12 job start validation, snapshot recheck, hold-out, forward start, forward window end and repair/reject, gap detection and repair range, V8 cycle and shadow accounts, and the simulator (no entry on the first bar after a closure, flat at the last bar before one, reason SESSION_CLOSE; time-based exits preserved).
Tests: `session-calendar.test.mjs` (9), `session-lifecycle.test.mjs` (12, including exact equivalence of simulate/validSample against `cloud-production-baseline/research-v12.mjs`: 920 comparisons in an ad-hoc run, 0 mismatches). Node 206 pass / 0 fail; Python unit 256 OK.
Not yet verified: holidays and early closes are not modelled; live data across a real weekend after 2026-12-07 has not been observed. Deploying this needs the sibling modules `research-v12.mjs` and `v12-acceptance.mjs` redeployed with the Worker.

## Batch 1 production release log (2026-12-04)
- Pre-release checks: PR #5 head db7ae85, mergeable clean, 17 changed files (all Batch 1), CI green (tests 3.10/3.12 ubuntu+windows, source-history, parser-tests; earlier runs for b981128 incl. cloud unit tests and narrow security checks).
- Recovery point: D1 Time Travel bookmark `00000022-000005e2-00005137-b34e4efbb4f67823958543f12d8e223a` taken via the Cloudflare dashboard on 2026-12-04 11:0x Manila, before the schema was applied (restore window 2026-11-30 12:43 to 2026-12-04 11:01).
- Rollback verified on paper: previous bundle reproducible with `git show e1e8163:cloud/dist/worker.single.mjs`; Worker version 8c9e56bf.

## Stage 3 completion (2026-12-04, LOCAL, audit branch)

Calendar source and applicability (verified from CME Group pages on 2026-12-04): CME Globex gold futures and equity-index futures trade Sunday 6:00 p.m. to Friday 5:00 p.m. ET with a 60-minute daily break from 5:00 p.m. ET (cmegroup.com gold contract specs). This is what `NY17-v1` models. Applicability limits, stated plainly: (1) the Quorum feed is the Biquote aggregate for spot XAUUSD and US30 CFD, not CME futures, so the calendar is an assumption about a related market until real post-activation data confirms it; any disagreement shows up as a MISSING or MISMATCH gap and fails closed. (2) Index futures have extra mid-afternoon halts (about 4:15-4:30 p.m. ET) that NY17-v1 does not model; they appear as MISSING if the feed stops. (3) Holidays and early closes (CME lists 2026-12-25) are not modelled and stay fail-closed. (4) CME notice SER-9766 (June 2026) describes expanded Globex hours; if adopted, the calendar version must be bumped, never edited in place.
Pre-activation frozen experiments: unchanged by construction (strict legacy rule for any window starting before 2026-12-07 00:00 UTC); asserted by `session-lifecycle.test.mjs`.
Python system evaluations: 17/17 PASS (re-run after Stage 3). Python unit tests: 264 OK (8 new). Node: 206 pass.
CI: audit branch commit acfd18b (Stage 3.1) green on tests, cloud unit tests and narrow security checks.
Evidence model (3.2/3.3): `quorum/research_ledger.py`, tests `tests/test_research_ledger.py`. Append-only tables (UPDATE/DELETE refused by triggers) for datasets (content-hash identity incl. calendar version), lifecycle states, holdout consumption, experiments (including failures) and rejections. Lifecycle DRAFT, VALIDATED, BACKTESTED, STRESS_TESTED, PROSPECTIVE_TESTING, REVIEW_ELIGIBLE, REJECTED (terminal; a new immutable version is required). Rules enforced: no skipped states; validation needs parser and signal parity; holdout must start after training and may be used once per strategy lineage (children included); overlap is recorded as LEAKAGE and rejects; freeze may not include later data and must record the session calendar; REVIEW_ELIGIBLE needs observations strictly after the freeze, at least 20 prospective trades, positive net and stress results, no halt, and a human-review flag. Quorum never promotes.
Not yet connected: the ledger is not yet fed by the Cloudflare research jobs (V12 jobs keep their own tables, unchanged). Linking them is future work and must not rewrite existing job rows.
Live acceptance: NOT claimed. No post-2026-12-07 market data has been observed.

## Stages 4-8 (2026-12-04, LOCAL, audit branch only; nothing deployed)

Stage 4 Strategy Evolution Lab (`quorum/pine.py`, `quorum/pine_lab.py`, `quorum/lab.py`)
- Safe Pine v5 subset interpreter with line-numbered rejection of anything unsupported. Parity: independent plain-Python SMA reference matches trade for trade; printed text re-parses to the identical program and trades; no look-ahead (future replacement leaves past trades unchanged).
- Your US30 all-day-long script is supported and trades on the correct Manila-time bars. Your US30 Monday-dip script is REJECTED as unsupported (arrays and `request.security`); it cannot be researched or exported until simplified. Pine has never been compiled in TradingView here, so TradingView parity of any exported text is unverified until you compare trade lists.
- Seven logic-level mutation types (trend, volatility, session, regime filters; ATR stop; stop and target; time stop), each with a plain explanation; bounded input search (hard cap 60 evaluations); every mutant scored on training data only and logged; one champion candidate; neighbour-fragility check; single-use holdout per lineage; stress at 2x spread; regime concentration check; margin over parent required (10%). Rejections and failed experiments are stored.
- Evidence on synthetic data only: pure random walks produce no passing strategy (6 seeds); planted time-of-day momentum mostly yields REJECTED or small improvements. No profitability claim is made about any real market.
- Export carries a header with parent id, change, reason and parity statement.
- Not done: automatic translation to MQL5; interpretation of arbitrary Pine (functions, loops, arrays, request.*); real XAUUSD history has not been run through the lab (no local candle export available in this session).
Stage 5 persistent paper simulation (`quorum/pine_paper.py`): freeze, deterministic replay of closed bars only, trades entering after the freeze only, append-only storage, halt and reject on revised history, replay mismatch, 8% drawdown, 6-loss streak, or non-positive result; pause on data-quality failure; REVIEW_ELIGIBLE needs 20+ positive trades after costs and stress and a human-review flag. Survives restart (tested on disk). Not connected to a scheduler yet: run `python -m quorum.lab watch`.
Stage 6 dashboard: read-only pages "Strategy Evolution Lab" and "Discovery Alerts" (Python dashboard). The Cloudflare dashboard is unchanged.
Stage 7 alerts: `quorum/research_alerts.py` (three kinds, deduplicated, append-only, daily report). Alerts are recorded locally; no push or email delivery exists yet.
Tests: Python 304+ pass, 17/17 evaluations; Node 206 pass.
Production status: Batch 1 NOT merged or deployed (merge action blocked in this session). Stages 3-8 NOT deployed and need separate authorization.

## Stage 9 regression and acceptance (2026-12-04)
- Audit branch commit 7ae2cba: CI green on Quorum tests (Python 3.10 and 3.12 on Ubuntu and Windows), cloud unit tests, narrow security checks. An earlier commit failed on Windows only (a test left a SQLite file open during temp-folder cleanup); fixed in the test, no product change.
- Local: Node 206 pass, Python 309 pass, system evaluations 17/17.
- LOCAL success is not LIVE acceptance. Not live-verified: Batch 1 production behaviour (not deployed), session calendars against real post-2026-12-07 data, the lab on real XAUUSD history, TradingView parity of exported Pine.
- Real trading remains disabled everywhere (`orders_enabled` false, no order routing code; scanner passes).

## Batch 1 production acceptance (2026-12-04)

- Merge commit: f6b9f47 (PR #5, merged manually by owner). Deployed Worker version: b820d11d; code verified to contain the exact `cloud/dist/worker.single.mjs` bundle from f6b9f47.
- Migration: additive `quorum_read_budget` table, applied; first rows observed.
- Rollback: redeploy previous Worker version 8c9e56bf from the Cloudflare dashboard; or revert the merge; budget table is additive and can be left or dropped (`DROP TABLE quorum_read_budget`). D1 Time Travel bookmark recorded in the release log above.
- Live results (checked 2026-12-04 ~12:00 Manila):
  - `/api/health`: ONLINE, DB CONNECTED, `trading_enabled:false`.
  - `/api/home` (owner-authenticated session) returns `budget` object: level NORMAL, 8,987 rows read (0.2% of 4M soft budget).
  - `quorum_read_budget` rows: `worker-scheduled` (11,430 read) and `worker-http` (531 read) present.
  - Collectors github-deriv and github-news ONLINE; US30/XAUUSD/BTCUSD candles fresh.
  - Warnings 24h: FEED_STALE 8, COLLECTION_ERROR 5 (pre-deploy window not separated). `worker-news-collector` last FAILED_HTTP_429 (idle, ~2.7h old).
- NOT yet verified: `github-deriv` / `github-news` budget rows (appear after those collectors next run on main); unauthenticated-request rejection on private routes (not tested from this session); post-activation (2026-12-07) session calendar behaviour with real data.
- Status: Batch 1 deployed and partially accepted; remaining items stay open.

### Batch 1 acceptance addendum (2026-12-04, later)
- `quorum_read_budget` now has `github-deriv` (5,635 read / 334 written), `worker-http` and `worker-scheduled` rows. There is **no** `github-news` row, by design: the standalone news workflow's cron never fires in this repo (its last run was 2026-12-03 21:10 UTC and failed) and the calendar is fetched by the Step Index collector loop every 15 minutes (counted under `github-deriv`). The Worker fallback only runs when the GitHub heartbeat is >20 min stale, so there is one real fetcher, not two. Upserts are keyed, so an overlap could not duplicate rows.
- Worker news 429: the fallback re-tried the rate-limited public feed with no backoff. Fixed in the audit branch (1-hour backoff, test `news-cycle.test.mjs`); **not deployed** (needs separate authorisation).
- Unauthenticated requests (no credentials, every private route, POST, an unknown path and `/api/health`) are all redirected to the Cloudflare Access login from the browser. This proves the Access layer; the Worker's own JWT check is covered by `auth.test.mjs` and was not exercised live.
- Finding: `worker-scheduled` read about 674,000 rows in roughly 4 hours (about 170,000/hour, i.e. about 4M/day if sustained). The meter and shedding exist for this; level was NORMAL (17%) at the time. The dominant reader has not been profiled (the meter is per source, not per query). Follow-up before the budget is relied upon.
- Calendar acceptance stays pending until the session-aware code is deployed and genuine post-activation (2026-12-07) data exists.

## Stage 11: cloud integration of the Strategy Evolution Lab (2026-12-04)
Status vocabulary: Implemented = code exists; Locally tested = tests pass here; CI verified = GitHub CI green on the pushed commit; Deployed = running in production; Live verified = observed working in production; Externally blocked = needs something only the owner can provide.

| Capability | Implemented | Locally tested | CI verified | Deployed | Live verified | Externally blocked / notes |
|---|---|---|---|---|---|---|
| D1 adapter, atomic batches (`quorum/d1.py`) | yes | yes (ledger + paper suites re-run through it) | yes (3cf2f0f) | no | partly: multi-statement request is atomic on the real D1 (probe tables, dropped) | |
| Job queue: idempotent keys, leases, renewal, fencing tokens, dead-letter | yes | yes | yes (3cf2f0f) | no | partly: fence guard rolls back a stale batch on the real D1 (probe) | |
| GitHub Actions runner `lab-runner.yml`, cross-chain restart | yes | runner logic yes; workflow YAML parsed only | Python logic yes (3cf2f0f); workflow itself not run | no (workflows only run from `main`) | no | Actions limits: job max 6 h (loop is 290 min), public repo, concurrency group, GITHUB_TOKEN 1,000 requests/h |
| Runner cycle: validate upload, research, paper start/step, alert collection, quality reports, pause | yes | yes, end-to-end on synthetic candles | yes (3cf2f0f) | no | no | no uploaded real strategy has run |
| Pine: arrays, bounded for-loops, `request.security` (closed HTF bars, safe `lookahead_on` idiom), `var`, session logic | yes | yes, against independent re-implementations | yes (3cf2f0f) | no | no | **TradingView parity NOT verified**; HTF day alignment is UTC, TradingView's differs for session markets |
| Candle/trade-list import, hashes, chunked D1 dataset store, parity workflow | yes | yes | yes (3cf2f0f) | no | no | needs a real TradingView export and the matching candles |
| Worker routes and `/lab` page, authenticated writes with nonce, same-origin, size limits | yes | yes (10 node tests) | yes (3cf2f0f) | no | no | deploy needs separate authorisation; `cloud/lab-schema.sql` must be applied first |
| Notification outbox, dedupe, cooldown, retry, dead-letter | yes | yes | yes (3cf2f0f) | no | no | delivery channel is the owner's automations; automation auth needs an Access service token and `QUORUM_AUTOMATION_CLIENT_ID`; **no notification has been received** |
| XAUUSD Premium Fusion v1.05 Pine | no | no | no | no | no | source not supplied; not reconstructed |
| Real historical candle import (MT5/TradingView exports) | importer only | synthetic only | | | | owner must supply the files |

Known limits: the paper watch re-reads its candle window each step (up to 30,000 bars every 4 hours per watch), so the runner's own daily budget (1M rows) allows about two watches; `PaperWatch` was corrected to hash only bars closed at the freeze (a bar that opened exactly at the freeze was being counted as history). Dashboard data quality gaps are reported raw (unclassified), the session calendar is not applied in Python.

## Stage 12: D1 read-consumption audit (2026-12-04)
Evidence (real D1, 2026-12-04 to 08:41 UTC): `worker-scheduled` 875,644 rows read (about 2.4M/day), `worker-http` 35,282, `github-deriv` 10,029. Tables are small (8,060 candles, 203 events), so volume comes from repeated scans, not data size.
Finding 1 (dominant): the rule runner discovered providers for Step Index with `SELECT DISTINCT provider FROM quorum_candles WHERE symbol=? AND timeframe_seconds=?`. `provider` is not a prefix of the primary key, so D1 read every Step Index bar (2,372 rows, measured with `meta.rows_read`) on every scheduled run. Step Index is paused, so this was pure waste. Fix: every rule names its sources (`step_q` -> `DERIV_PUBLIC`); test asserts no `DISTINCT provider` statement runs.
Checked and found bounded: candle collection (indexed range/limit reads), rule evaluation (UNCHANGED short-circuit: one `MAX(epoch)` plus one state row per rule), feed watchdog and news cycle (time-gated), live-profile refresh (hourly), research cycles (LIMIT 120-180 and pending-trial short circuits), dashboard (`MAX/MIN` on the primary key; HTTP is 35k/day).
Measurement tooling added: `meteredDb` now attributes rows read to normalised statements and flushes the top 12 every 10 minutes to `quorum_query_profile` (additive; ignored if absent). After deploy this table is the authoritative per-query record; the estimate below must be confirmed against it.
Estimate (not yet live-verified): about 1,400 scheduled runs a day x 2,372 rows removed = about 3.3M rows/day off the Cloudflare-metric total; the remaining existing workload is expected near or below the 2M target. Not claimed until the live profile and the Cloudflare D1 metrics confirm it. No research, evidence or collection was disabled to get there.
GitHub collector budget rows: `github-deriv` is recorded (10,029 rows today). `github-news` is absent because the standalone calendar workflow has not executed since 2026-12-03 21:10 UTC (GitHub's cron does not fire reliably for this repository). The calendar actually runs inside the Deriv collector loop every 15 minutes, so its reads are already counted under `github-deriv`; nothing is missing from the quota total. Total quota coverage statement: counted = Worker scheduled, Worker HTTP (lower bound), GitHub deriv/news collectors, lab runner; not counted = Cloudflare dashboard/MCP/wrangler queries.
Other hardening in this release: `lab-runner.yml` restart waits 240 s so a failing run cannot become a tight loop; tests prove the Access service-token identity reaches only the three outbox/report routes and is refused by the shared owner gate.

## Stage 13: controlled production rollout (2026-12-04, UTC)
Release commit `31ff1d9` (CI green on the exact commit: Quorum tests 3.10/3.12 x ubuntu/windows, cloud unit tests, narrow security checks). PR #4 merged as `e6c7106` (main already contained, no conflicts, bundle byte-identical to a fresh build, SHA-256 `330b40b3...aeef`, siblings ctrader/research-v12/v12-acceptance deployed with it). No secrets found; `trading_enabled:false`; no order route exists.
Order actually used (migration before merge, so the runner's cron could not start before its tables existed):
1. D1 Time Travel bookmark `00000023-00000e8a-00005137-e0908f931bad58fde75bbdd82d90e704` (08:55 UTC), then additive `cloud/lab-schema.sql` applied (re-run safe; 11 objects confirmed).
2. PR #4 merged; Worker version `71eb4c17` deployed 100% as deployment `fb7e68cf` (08:57:47 UTC) with bindings carried over (three plain-text Access variables plus `RESEARCH_DB`). **Rollback target: version `b820d11d` (deployment `f1b804cd`)**, redeploy from Deployments; the migration is additive and can stay.
3. Live checks: `/api/health` ONLINE, `trading_enabled:false`; `/api/lab/overview` answers for the owner; all nine new routes redirect unauthenticated callers to Access login; focus collectors fresh (XAUUSD, US30, BTCUSD, Step Index within ~4 minutes).
4. News 429 backoff: deployed. Not exercisable live because the GitHub calendar (inside the Deriv loop) is fresh, so the Worker fallback stays idle; covered by `news-cycle.test.mjs` only.
5. Runner started by manual dispatch (run 47303546965), limited workload: quality reports and alert checks only, because no strategy has been uploaded.
6. Live proof: jobs claimed with fence 1 and idempotency keys; a planted job with an expired lease from a dead owner was re-claimed with fence 2 / attempts 2 and finished; real quality verdicts stored (BTCUSD CLEAN; XAUUSD and US30 HAS_UNCLASSIFIED_GAPS, which is evidence to review, not a runner fault).
7. Persistence across independent runs: run 1 cancelled mid-loop; the restart chain started run 47304861232 about 4 minutes later (240 s delay + dispatch); run 1's job rows persisted, none duplicated, the heartbeat resumed.
8-9. Prospective paper and discovery processing are enabled in the runner but have nothing to process: no real strategy, dataset or TradingView export exists, and synthetic data is never used for evidence.
10. Notification delivery NOT verified: the automations need the Access service token (docs/ACCESS_SERVICE_TOKEN.md). No test notification has been queued or received.
Read consumption after the fix (live): scheduled Worker about 690 rows/min (about 1.0M/day) versus about 2.5k/min before; counted total today 1.0M by 09:20 UTC. Heaviest remaining statements (from `quorum_query_profile`): rule-window candle reads on new bars, the 136-bar research window, the research market selector. Target (about 2M/day or less) is met on the counted sources; confirm against the Cloudflare D1 metrics page over a full UTC day (2026-12-05).
Six-state summary after rollout: Implemented yes. Locally tested yes. CI verified yes (31ff1d9). Deployed: Worker, schema and runner yes. Live verified: health, auth, claim/fence/lease recovery, restart persistence, quality reports, read reduction (partial day). Externally blocked: Access service token and automation wiring (notification receipt), Premium Fusion v1.05 source, TradingView trade export and matching candles, real historical candle files.

## Stage 14: market data integrity (2026-12-04/05, branch fix/data-integrity-gap-repair; NOT yet merged or deployed)
Findings on the live data: daily breaks and weekends are normal closures under calendar NY17-v1 but the production runner (pre-change code) still reported them as unclassified. Two gaps are not explained by the calendar: 2026-11-27 early stops in XAUUSD and US30 (no PRIMARY evidence; the US30 stop matches a secondary-source CME early close of 13:15 ET, the XAUUSD stop matches nothing found), and a 4-bar hole at 2026-12-01 20:05-20:20 UTC in both symbols. Both stay UNEXPLAINED until the provider returns bars or the owner confirms a closure.
Changes: (1) Worker repair path no longer stops at the archive boundary; it looks back 7 days there (every 6th hour), repairs the oldest un-tried gap, and inserts only provider-returned closed bars (INSERT OR IGNORE). Nothing is fabricated or interpolated. (2) `quorum/market_calendar.py`, a Python port of the NY17 calendar, parity-tested against the JS module. (3) `quorum/data_qualification.py`: every gap is classified; only calendar closures or PRIMARY/OWNER_CONFIRMED evidence (append-only `lab_calendar_evidence`) count as explained; SECONDARY evidence, nearby collector errors and provider-empty repair outcomes never do. `qualified_from` is the first bar after the last unresolved defect; at least 1000 qualified bars are required. (4) The runner's quality report, research rounds and paper steps use only qualified candles and refuse with DATA_NOT_QUALIFIED otherwise. (5) /lab quality table shows unresolved defects, qualified-from and verdict.
Tests: 380 Python tests, all cloud tests (gap-repair, bundle, release integrity) green locally. Deployment of the Worker repair fix and the runner change needs separate owner authorization.
Open: Dec 5 full-day D1 consumption check; Dec 7 calendar activation (2026-12-07 00:00 UTC, first reopen 23:00 UTC Sunday) must be verified on genuine data before any acceptance claim.

### Stage 14 acceptance finding (2026-12-04 18:10 UTC): automatic repair did not run
Verification after the 18:00 UTC slot found no rows in `quorum_v12_repairs` and the 2026-12-01 holes untouched. Root cause: `collectArchive` required exactly three enabled Biquote streams; BTCUSD (added 2026-12-03) made four, so it returned before doing anything. The first-release rotation would also have picked the same stream at every boundary hour once the count changed. Fix (branch `fix/archive-repair-market-count`, strengthened on 2026-12-05): no dependence on the number of streams or on the clock. Each quarter-hour slot (minute 7) serves the one due stream whose last history activity is oldest, taken from persistent state (archive checkpoint, repair attempts, and a `GAP_SCAN_NO_ACTION` marker row in `quorum_v12_repairs`, from_epoch 0). Boundary streams are due once per six hours; every stream gets a seven day scan at least once per six hours, a progressing stream checks two days in between. History runs only while every enabled stream has a fresh successful poll, so it cannot replace current collection; at most one provider call per slot, behind the existing gateway lease, cooldown and Retry-After handling. Interrupted attempts write nothing and are retried; failures are recorded and not re-asked for six hours (empty provider answers, one day). 17 tests cover 0, 1, 3, 4, 5, 6 and 9 streams, enable/disable during rotation, restart, lease expiry, 429 and outage, partial provider answers and duplicate prevention. A side effect to expect: BTCUSD has no history checkpoint, so it starts a cheap archive backfill of older genuine provider candles (one provider call per slot at most). Not deployed until the owner authorizes it.

### Stage 14 release record (2026-12-04, UTC)
Owner authorized merge and deploy of PR #7 after CI on the exact commit. CI green on `e92598e` (all six checks); merged as `233df38`. D1 Time Travel bookmark before deploy: `00000026-00000c5c-00005137-10c3c5e2405ffbad8bacd103e2ea322f`. Rollback target: Worker version `71eb4c17` (deployment `fb7e68cf`). Deployed Worker version `a5f041e1` as deployment `e325f45f` at about 14:14 UTC; bundle and the three sibling modules byte-identical to the release (SHA-256 prefixes d257659d8970, f3abd70ea599, 37c39d59d4e2, 3ff44c10cad3). `/api/health` ONLINE, `trading_enabled:false`. Runner restarted from `233df38` (old-code run cancelled, lease recovery as in Stage 13).
Live acceptance so far: the first new-code quality jobs (15:22 UTC) report XAUUSD and US30 NOT_QUALIFIED with 2 unresolved defects each (UNRESOLVED_DEFECTS_AND_TAIL_TOO_SHORT, qualified-from 2026-12-01 20:25Z), BTCUSD 0 defects but NOT_QUALIFIED (TOO_FEW_BARS, 647 of 1000); daily breaks and weekends are no longer counted as defects. /lab shows these values. Counted D1 reads 1.29M at 15:23 UTC; no repair has run yet, so the added cost of repair is not yet measured. Repair at the archive boundary runs only in the 18:00 UTC hour slot; its outcome is to be recorded here.
November 27 early closes: last stored bars are US30 18:10 UTC and XAUUSD 19:40 UTC. No Biquote-published schedule was found. Broker schedules found (Tickmill, FXOpen, markets.com) disagree with each other and with these times, and the CME equity early close (13:15 ET) that matches US30 is not evidence for a CFD provider. Both gaps remain UNEXPLAINED. The 1,000-clean-bar rule is only the first data-quality gate; sample size, independent holdout, regime coverage, execution stress and prospective paper testing are still required separately. Rejected datasets and defects stay in the evidence history.

### Stage 14: repair rotation and calendar activation, first genuine evidence (2026-12-08 00:30 UTC)
Repair after PR #9 (Worker `766bd69f`): it did not run during the weekend closure (guard blocked, see PR #10), then ran every other quarter-hour slot from the Sunday 23:00 UTC reopen, one stream per slot, in rotation: BTCUSD M5 (12-06 23:37), XAUUSD M15 (12-07 00:07), US30 M5 (00:37 and 02:37), XAUUSD M5 (01:07 and 03:07), then `GAP_SCAN_NO_ACTION` markers once nothing was left to ask. Every attempt returned an empty provider answer (`GAP_REPAIR_EMPTY_UNVERIFIED`, 0 candles inserted, none invented): the 2026-12-01 20:05-20:20 UTC hole in XAUUSD and US30, the missing last Friday bars of 2026-12-04 (XAUUSD M5 21:55, US30 M5 21:50 onward, XAUUSD M15 21:45), and BTCUSD M5 05:10-05:15 on 2026-12-06. Biquote does not have these bars; all stay unresolved defects in the evidence ledger, and are re-asked at most once a day. BTCUSD's history walk reached ARCHIVE_BOUNDARY_UNVERIFIED (earliest stored 2026-12-02 09:25 UTC, nothing older from the provider), so BTCUSD can only gain clean history going forward.
Quality verdicts at 23:55 UTC 12-07: XAUUSD and US30 NOT_QUALIFIED (3 unresolved defects each: 11-27 early stop, 12-01 hole, 12-04 Friday final bars), BTCUSD NOT_QUALIFIED (1 defect, 12-06 05:10-05:15).
Calendar NY17-v1 (active from 2026-12-07 00:00 UTC): the Monday 12-07 daily break is genuine data that matches the calendar, last bar 21:55 UTC, reopen bar 23:00 UTC, in both XAUUSD and US30 (the 12-01 to 12-03 breaks match too), the Sunday reopen bar is at 23:00 UTC on 12-06, no WARNING or ERROR events since activation, collectors ONLINE. Open observation: on 12-04 the provider's weekend gap began about five to fifteen minutes earlier than the calendar's 22:00 UTC (final bars missing for three streams). One weekend cannot show whether that is systematic; the 12-11 close will. Until a provider-specific schedule or enough repeated evidence exists, those bars stay defects (fail closed) and the calendar is not changed. Calendar acceptance is therefore partial: daily breaks and the Sunday reopen verified on genuine data, Friday close not yet.

### Stage 14 acceptance finding 2 (2026-12-05 00:15 UTC): market closures blocked repair
After deploying PR #9 (Worker version `766bd69f`, deployment `6c8ef221`, 23:56 UTC; D1 bookmark before deploy `0000002a-00000026-00005137-77eecefcbb2aef413b7ff9c70b9cfae1`; rollback target `a5f041e1`/deployment `e325f45f`) no repair ran at the 00:07 slot. Cause: the "every enabled stream must be ONLINE" guard also rejected `STALE_OR_MARKET_CLOSED_UNVERIFIED`, which is what XAUUSD and US30 report during the weekend closure and every daily break, so history was blocked for the whole closure. Fix (PR #10): a stream whose last poll succeeded (ONLINE or STALE_OR_MARKET_CLOSED_UNVERIFIED) and is fresh within 240 s allows history; failing collectors still block it. Awaiting owner authorization to merge and deploy.
NFP check (scheduled reminder): the BLS actual for 2026-12-04 13:30 UTC is -6K against a 92K consensus (actual_source BLS, observed 13:45 UTC); the collector filled it correctly.

### Stage 14: full-day D1 consumption, 2026-12-05 UTC (checked 2026-12-06 00:30 UTC)
Cloudflare D1 analytics (authoritative): 1,598,115 rows read, 25,675 rows written (43,210 read queries, 20,881 write queries). 2026-12-04, the day of the fix rollout, was 3,085,349 read. Quorum's own counters for 12-05: 1,022,820 read (worker-scheduled 742,420, github-lab-runner 188,930, github-deriv 91,290, github-news 180) and 12,360 written; the roughly 0.58M difference is queries the counters do not see (Cloudflare dashboard, MCP tools and the Worker HTTP flush). The target of about 2M/day or less is met with 20% headroom, with the 12-05 weekend closure included; weekday volume will be higher and must be rechecked on a trading day. Heaviest statements: the latest-candles windows used by research and rules. Runner: RUNNING, 153 jobs DONE, 0 failed or dead. No repair rows yet (PR #10 awaits authorization).

### Stage 15: release hardening (2026-12-08)
Repair retry is bounded: an empty provider answer for a gap is re-asked at most once a day and at most three times in total; the third empty answer records `PROVIDER_HAS_NO_DATA` and the gap is never requested again (deleting its row in `quorum_v12_repairs` is the owner reset). The data qualification gate treats both statuses as "provider has no data", still a defect. History runs while collectors are ONLINE or `STALE_OR_MARKET_CLOSED_UNVERIFIED` with a fresh successful poll, never while a collector is failing.
Rule signals (`quorum_rule_signals`: US30 Monday dip, US30 all-day-long, Step Q) were audited: only the Worker rule runner writes them and only the dashboard, home and advisory views read them; the lab runner, data qualification, prospective paper testing, discovery alerts and champion logic never read them (tests: `cloud/rule-signal-isolation.test.mjs`). They are now labeled `OBSERVATIONAL_UNQUALIFIED` in the API and the dashboard panel states they are not data-qualified, not paper tests, not alerts, cannot become champions, and are not evidence of profitability. Existing signals are preserved unchanged for audit.
D1 consumption on a normal trading day (Monday 2026-12-07 UTC): Cloudflare analytics 2,592,346 rows read, 29,415 written; Quorum's counters 1,681,961 read (65%). 2026-12-06: analytics 1,566,894 vs tracked 1,109,744; 2026-12-05: 1,598,115 vs 1,022,820. Causes of the untracked 30-35%: (1) dashboard and API requests (HTTP path; no `worker-http` row was recorded on 12-05 to 12-07) including full-table scans such as the per-stream "latest candle" grouping (about 11k rows a call) and the contiguous-window statistic; (2) the Worker profile is flushed every ten minutes for the top twelve statements, so isolates that end early lose counts (the top statement shows 579 calls and 763k rows tracked against 758 calls and 963k rows in analytics); (3) queries from the Cloudflare dashboard and MCP tools (small). Tracked counters are a lower bound; use Cloudflare analytics as the quota truth. A trading day is about 2.6M reads, 52% of the 5M free daily allowance and above the 2M working target; the biggest statements are the research and rule candle windows.

### Stage 16: release of PR #10 and operational acceptance status (2026-12-08)
Release record. PR #10 merged as `900ffc86e0cf671d0502d43167583ee18abcf218` after all six checks passed on its exact head `d65b32d96ff09326460d12519b68b53301b56b60` (scope: worker, bundle, home, two Node tests, data_qualification and its test, ledger). D1 Time Travel bookmark taken before the deploy: `00000048-00000424-0000513b-0c446be38128078d5acff21bca85dc97`. Rollback target: Worker version `766bd69f-5b3a-4cd7-8af0-5fe916a51a76` (deployment `6c8ef221-6236-455f-b3ea-6f63e881f729`). New version `7b312d29-a81f-4803-a5ae-871688d6d13a`, deployment `eeda0731-4d0d-446e-8678-1465d2981b68`, 100%. The four release files were fetched from the merge commit and each SHA-256 matched the locally built file (`worker.single.mjs` 3c8217e9..., `ctrader.mjs` f3abd70e..., `research-v12.mjs` 37c39d59..., `v12-acceptance.mjs` 3ff44c10...). After deploy: health ONLINE, `trading_enabled` false, unauthenticated `/api/lab/overview` is an opaque Access redirect, collectors for XAUUSD, US30 and BTCUSD ONLINE and fresh. PR #11 and #12 are documentation only and were merged after CI.

Acceptance status (nothing marked complete without evidence):
- Repair during the 2026-12-08 daily break (22:00-23:00 UTC): NOT YET OBSERVED. The only repair rows so far were written by the previous version (GAP_REPAIR_EMPTY_UNVERIFIED and GAP_SCAN_NO_ACTION). A check is scheduled for 23:30 UTC.
- Repair during the weekend closure from 2026-12-11 22:00 UTC and Friday-close calendar behaviour: NOT YET OBSERVED (scheduled).
- Full normal-trading-day D1 consumption: 2026-12-08 UTC reconciliation scheduled for 2026-12-09 00:30 UTC; tracked counters were about 91,000 rows read at 01:15 UTC, which is not a basis for any conclusion.
- Runner stability: 345 lab jobs DONE, none failed or dead, latest job 00:56 UTC on 2026-12-08 (this is a snapshot, not full-day acceptance).
- Collector stability: BIQUOTE XAUUSD M5/M15, US30 M5 and BTCUSD M5 ONLINE with last success within seconds at 01:15 UTC. STEP_INDEX (Deriv) also online but paused for research. Deriv XAUUSD/US30 remain disabled after the 2026-12-02 HTTP 429.
- Cloudflare D1 connector: restored; queries return normally. The earlier drop presented as a request to re-authenticate, consistent with a temporary session expiry; no credential was requested or exposed and no permission change was needed.

Strategy rule signals are labelled OBSERVATIONAL_UNQUALIFIED in the API and dashboard (PR #10) and remain isolated from qualification, paper testing, discovery alerts and champions; existing signals are preserved for audit.

Historical data: the alternative-source assessment is in `docs/HISTORICAL_DATA_SOURCES.md`. Genuine retrievals: Coinbase BTC-USD M5, Binance BTCUSDT M5 klines (API), Exness tick archive XAUUSD (first rows read, UTC milliseconds) and file existence for US30 (2021 onward) and BTCUSD. Dukascopy and Deriv history retrieval were not achieved today and are recorded as unverified. No data was imported and no dataset was mixed or repaired.

### Stage 17: completion directive audit (2026-12-08)
Authoritative starting state recorded in docs/COMPLETION_LEDGER.md. Verified live: runner RUNNING (heartbeat 105 s), 345 jobs DONE, orders DISABLED, `OBSERVATIONAL_UNQUALIFIED` present in `/api/home`, observational notice on `/dashboard/classic`. Lab empty (0 uploads, strategies, datasets, experiments, watches; empty outbox). Premium Fusion v1.05 source located in owner uploads and rejected by the interpreter as Pine v6 (expected fail-closed); gap analysis in docs/PREMIUM_FUSION_V105_GAP.md. GitHub Actions usage endpoints are blocked from this environment.

### Post-reset verification and Dec 8 reconciliation (2026-12-09 00:30-00:45 UTC)
Evidence: Cloudflare GraphQL `d1AnalyticsAdaptiveGroups` (signed-in dash tab), bounded D1 reads after the 00:00 UTC reset, GitHub Actions REST.
- **Dec 8 is NOT a full normal day and is not accepted.** Quorum database: 775,598 rows read, 6,907 written, 17,508 read queries (Dec 7 baseline 2,592,346 / 29,415 / 47,699). Quorum's hourly reads were 97k at 00:00 UTC, rose to 139k-192k from 01:00 to 04:00 UTC, then fell to about 2k per hour from 06:00 UTC when the account quota was reached. The account-wide cause was another application's database (4,463,742 rows read on Dec 8).
- Tracked vs total: tracked 573,859 (worker-http 279,718; worker-scheduled 206,119; github-lab-runner 68,221; github-deriv 19,749; github-news 52) = 74.0% of 775,598; untracked 201,739 (26.0%). Dec 7 tracked share was 64.9%. Tracking stopped growing once D1 refused writes, so the share is not comparable.
- The 2M working target: not evaluable for Dec 8. At the 04:00 UTC rate (about 190k rows/hour) the day would have exceeded it; the rate was rising before the quota stop. The hourly series is in the analytics, not in D1.
- **+1,000 queries/hour from 01:00 UTC Dec 8: still NOT attributed.** Hourly read queries went 2,126 (00:00) to 2,995 (01:00) to 3,315 (03:00). Lab job creation was identical before and after (3 DATA_QUALITY + 1 ALERT_CHECK per hour), so job volume is not the cause, and no workflow started at 01:00 UTC. `quorum_query_profile` is daily and covers about 20% of rows; its heaviest signature is the candle-window load (`ORDER BY epoch DESC LIMIT ?`, 83k of 150k profiled rows on Dec 8; 763k on Dec 7). Next evidence: compare hourly queries for drain-mode hours after 01:00 UTC today.
- Dec 9 so far (00:00-00:35 UTC): 31,519 rows read, 894 read and 589 write queries, which includes catching up the backlog.
- **Runner recovery: verified.** Drain-mode scheduled runs at 18:15, 19:48 and 23:10 UTC completed while D1 was over quota. After the reset a manual dispatch (run 48196973599) finished in about 2.5 minutes: lab_jobs DONE 361 before, +39 DATA_QUALITY, 2 ALERT_CHECK, 1 VALIDATE_UPLOAD; none pending. Heartbeat row shows STOPPED at 00:35 UTC, as designed for a finished drain run.
- **Premium Fusion v1.05 upload: ACCEPTED.** upload_id bd2f082b7d9a4fad... equals the hash of the original source; `lab_strategies.source_sha256` = 7c33930f3979a724318ea0b58be2db55e72b860d4495b2cd5e461adba540fe93, 34,845 bytes, identical to the owner's file; registered by `owner`. Binding is XAUUSD / BIQUOTE_AGGREGATE / M5 (the original default); the M15 intent needs a re-upload with the new timeframe field or a dataset-targeted binding.
- Collector freshness at 00:31 UTC: BTCUSD, US30, XAUUSD M5 last candle 00:20 UTC bucket; STEP_INDEX 00:25; heartbeats under 1 minute old. Market-collector and history-backfill report HISTORY_TARGET_REACHED.
- **Repairs since deploy 7b312d29:** every attempt in `quorum_v12_repairs` shows `inserted = 0`; empty answers are in `GAP_REPAIR_EMPTY_UNVERIFIED:N` (N = 2 on the latest rows, so none has reached `PROVIDER_HAS_NO_DATA` yet). No attempt fell inside the Dec 8 22:00-23:00 UTC break (last attempts 05:07 UTC Dec 8 and 00:07 UTC Dec 9). Break behaviour is therefore not exercised; the weekend closure from Dec 11 22:00 UTC remains the test. Calendar acceptance is NOT claimed.
- GitHub Actions usage figures are not readable from this environment (billing endpoints return 404). Repository is public, so standard runner minutes are not billed.

- **Dec 10 C# signal-only logic parity: VERIFIED by owner.** QuorumSignalHarness compiled and ran in Deriv cTrader on 993 embedded genuine Step Index M5 candles; compare_signals.py after a 200-bar warm-up: 49/49, 16/16, 103/103, 220/220, 471/471 (859/859), mismatch 0.0. Owner-reported; raw logs not seen by Quorum. Scope limit: the harness uses its own maths, so native indicator parity, candle reconstruction and feed identity remain unverified.

- **Dec 10 candle reconstruction (owner-reported):** 992 of 993 candles matched exactly at offset 0; last candle 2026-12-09T10:40Z not logged; verdict PARTIAL. Cause consistent with OnBar/Last(1) end-of-data behaviour. Fix: genuine run-out bars with a pre-declared scope of the original 993 candles (digest unchanged), plus an OnStop FINAL snapshot that must equal the candle exactly. Acceptance gate unchanged; retest pending.

- **Dec 10 native cTrader parity (owner-reported, scoped):** candle reconstruction 993/993 + 159/159 = 1,152/1,152 at offset 0; native signal parity EMA 49/49, RSI 16/16, Donchian 103/103, Band 220/220, Momentum 471/471 = 859/859, mismatch 0%, ExecuteOrders=False. Scope: STEP_INDEX DERIV_PUBLIC M5 2026-12-06T00:00Z..2026-12-09T10:40Z (+159 run-out), the five tested parameter sets, 200-bar warm-up. Not covered: feed identity, SL/TP numbers, execution, profitability, eligibility. Raw logs not seen by Quorum.

## Dec 10 update: Exness XAUUSDm Standard evidence and Premium Fusion M15
See docs/COMPLETION_LEDGER.md (last section). Core contract fields VERIFIED for XAUUSDm@Exness-MT5Real28/Standard only; support-confirmed items labelled separately; spread distribution, commission, margin/leverage, sessions, feed identity and file provenance remain UNVERIFIED; Premium Fusion M15 ACCEPTED (tf 900, sha 9bf23fa6…865d9), M5 registration untouched; branch protection verified; automated trading disabled.

## Dec 10 update: Deriv support reply and Step Index verification package
See docs/COMPLETION_LEDGER.md (last section). Support statements recorded append-only with non-VERIFIED statuses; all five Step Index verifications remain open. Owner next: build and run QuorumStepIndexSpec, QuorumSpreadMonitor (live, ideally 24h+) and QuorumFeedExport, then compare_feed.py against Deriv public API candles. C# is UNCOMPILED_UNVERIFIED; no orders anywhere.

## Dec 10 update: Premium Fusion hash investigation; Step Index terminal evidence
See docs/COMPLETION_LEDGER.md (last two sections). M5 vs M15 Premium Fusion source difference is line endings only (CRLF vs LF); logic identical; both registrations untouched. Step Index: volume_step and account_specifications VERIFIED (demo terminal, scoped); swap/timezone, spread distribution, feed identity pending; gate closed. Owner next: 24-hour QuorumSpreadMonitor (updated version in the ZIP) and QuorumFeedExport.

## Dec 10 evening update
Consolidated completion ledger added to docs/COMPLETION_LEDGER.md. Premium Fusion M5/M15: byte-level formatting-only proof. Swap/rollover corroborated by Deriv public pages (still PENDING: terminal display zone, real swap). Feed comparison waits for the owner existing QuorumFeedExport log.

## Dec 10 night update
See docs/COMPLETION_LEDGER.md (last section). The recovered QuorumFeedExport log did not reach Quorum (checksum recorded as owner-reported). Public D1 data cover all 2,003 slots including the three native-missing Dec 5 slots. compare_feed.py hardened. Ask=7302.1 correction recorded. Open API: no OAuth state ever issued; externally blocked.

## Dec 11 update
See docs/COMPLETION_LEDGER.md (last section): Premium Fusion M5 round died on a missing instrument tick size (fail-closed); runner now reports INSTRUMENT_METADATA_REQUIRED; owner supplies the tick size via lab_control instrument:<SYMBOL>. M15 stream 373 qualified bars of 976.

## 2026-12-12 00:30 UTC (08:30 Manila): Friday 2026-12-11 weekend-close check (read-only D1)
Demonstrated facts only. Calendar NY17-v1 places the Friday close at 22:00 UTC.
- XAUUSD BIQUOTE_AGGREGATE M5: 11 bars from 21:00 UTC, contiguous; the last stored bar opens 21:50 UTC (ends 21:55), 5 minutes before the calendar close.
- US30 BIQUOTE_AGGREGATE M5: 10 bars from 21:00 UTC, contiguous; the last stored bar opens 21:45 UTC (ends 21:50), 10 minutes before the calendar close.
- This is the second Friday in which the provider's last stored bars end before 22:00 UTC (see the 2026-12-04 Friday final-bar defect above); recorded as repeated provider-specific evidence. The calendar was not changed and no bar was classified as a closure; no PRIMARY or owner evidence was supplied.
- BTCUSD BIQUOTE_AGGREGATE M5: 36 of 36 bars from 21:00 to 23:55 UTC; continuous, and stored through 00:20 UTC on Dec 12.
- STEP_INDEX DERIV_PUBLIC M5 (synthetic index): 36 of 36 bars from 21:00 to 23:55 UTC; stayed continuous across 22:00 UTC, stored through 00:25 UTC on Dec 12.
- Not checked in this pass: repairs written during the weekend closure and the Sunday reopening (scheduled for 2026-12-15).

## 2026-12-12 production check of PR #48, #49 and #51 (cycle at 00:06:39 UTC, D1 read-only)
- PR #48: the XAUUSD M5 Premium Fusion round (artifact 6f5a1eeb…) finished DONE, attempts 1, as INSTRUMENT_METADATA_REQUIRED instead of retrying to DEAD. The original DEAD job from Dec 11 is preserved.
- PR #49: all four DISCOVERY_ROUND results and both RESEARCH_ROUND results carry instrument, provider, timeframe_seconds, dataset and research_round_day (BTCUSD, STEP_INDEX, US30, XAUUSD).
- PR #51: the blocked result shows the scoped-metadata instructions (strategy_profile and instrument:<SYMBOL>:<PROVIDER>:<profile>).
- DEFECT FOUND IN PRODUCTION: both sensitivity scenarios returned `PineUnsupported: a partial exit needs the instrument's quantity step (qty_step)`, so no scenario metrics were produced. Cause: the strategy's partial exits need a quantity step as well as a tick size. Fix in this PR: both scenarios now carry `qty_step_assumption` 0.01 (the volume step observed on the Exness Standard XAUUSDm account, used for both scenarios as a labelled assumption, not assigned to this strategy) and scoped metadata may carry an optional `qty_step`. Verified offline on the real Premium Fusion v1.05 source: both scenarios run, slippage 0.01 and 0.10 price units. Production confirmation is due at the next cycle.
- Results: US30 DATA_NOT_QUALIFIED (847 qualified bars); XAUUSD M5 discovery NO_CANDIDATE; BTCUSD REJECTED (random-entry tests); STEP_INDEX REJECTED NEIGHBOUR_FRAGILE (3/5).
- Premium Fusion XAUUSD M15: 459 qualified bars of 1,062, up from 373 (needs 1,000); XAUUSD M5 has 1,379 qualified bars.

## Weekend and reopening observation, 2026-12-12..14 (recorded 2026-12-16; observation only)

Source: quorum_candles M5, queried 2026-12-16 ~01:00Z. The NY17-v1 calendar was NOT changed and is NOT accepted on this evidence; the Friday close remains unverified by the Friday evidence rule, and one weekend is not enough.
- XAUUSD (BIQUOTE_AGGREGATE): last bar before the weekend 2026-12-11 21:55Z; first bar after reopening 2026-12-13 23:00Z (inside the expected 22:00-23:00Z window); single gap, 176,700 s.
- US30 (BIQUOTE_AGGREGATE): last bar 2026-12-11 21:50Z; first bar after reopening 2026-12-13 23:00Z; single gap, 177,000 s.
- BTCUSD (BIQUOTE_AGGREGATE): continuous across the weekend (no weekend gap). Two 1,200 s gaps (4 missing bars each) on 2026-12-13, starting 05:05Z and 07:10Z, unexplained by evidence; classed by the quality assessor as unresolved.
- STEP_INDEX (DERIV_PUBLIC): continuous, no gaps in the window.
