# Continue Quorum only

Resume draft PR #1 on quorum-research-foundation. Read AGENTS.md,
PROJECT_STATUS.md and CONTINUOUS_RESEARCH.md. Inspect latest CI before editing.
Confirm unit and system tests on both supported Python versions; fix regressions.
The next priorities are full worker integration tests (append/defer/restart,
calendar revision, candidate suspension), independent provider adapters,
broker contract metadata, and equivalent champion/challenger evaluation.
Never merge or deploy without authorization. Do not modify Premium Fusion AI.

Integrated cycle next acceptance: inspect newest CI, verify native feeds locally,
collect sufficient real chronological history and prospective observations, validate
MT5 contract and fee data, exercise scheduler recovery on Windows, complete UI
features and independent security review. No real execution or deployment.

Latest public-data smoke (46351700306): both feeds passed. No prospective
observations; do not interpret historical replay as forward verification. Use
v3 lineage and actual new bars after freeze. Recheck latest unit/system CI.

Use LOCAL_ACCEPTANCE.md and quorum.readiness to collect owner-side evidence.
Readiness never grants execution or release authority. The learning_trials table
records matched prospective adaptive/static comparisons; do not claim an edge
from a single or overlapping window.

Cloud direction: read cloud/README.md, apply research-schema.sql only to Quorum D1, manually install worker.mjs, verify version cloud-focus-v5.1, verify four registered streams and Cron. Use enable-focus.sql and acceptance.sql. Confirm heartbeat, real candles, owner Access denial/readback, CPU and actual later trials before marking operational. No merge or automated deploy. Never modify Premium Fusion.

## Handoff 2026-12-02 (M4 cloud rules)

- Branch dev/cloud-rules-m4 holds: cloud/stepq.mjs, cloud/us30.mjs, extended cloud/rule-runner.mjs (four rules, window gates,
  per-rule error isolation), Deriv backoff and window change in cloud/worker.mjs, fixtures and their generators
  (cloud/fixtures/make_stepq_fixture.py, make_us30_fixture.py, run with PYTHONPATH=. from the repo root), rules-schema-2.sql.
- Regenerate dist/worker.single.mjs with `node cloud/build-single.mjs` after editing any cloud module, then paste it as worker.mjs
  in the Cloudflare editor (or connect Wrangler to deploy modules directly).
- Next: seed US30 history so the weekly dip can leave WARMING_UP; Fusion breakout cooldown still counts from setups, not
  trades taken; TradingView parity unconfirmed; real news history still missing for the gold news rule.

## Handoff 2026-12-02 (evening)
- Deriv US30 retired (disabled in D1, removed from code). US30 rules: Biquote only.
- Step Index history gap-filled from MT5 export (provenance event HISTORY_IMPORT in quorum_system_events).
- Next: confirm V12 Step Index leaves V12_AWAITING_CONTIGUOUS_HISTORY once Deriv recovers from 429; decide US30
  history seeding (separate labelled MT5 feed vs waiting until about Dec 31); TradingView parity still unchecked.

- Deriv gold disabled; Deriv = Step Index only. Biquote carries XAUUSD and US30.
- `quorum.ticks` ready for Exness tick files; owner downloads months of XAUUSD and US30, we compare to Biquote
  before deciding whether Exness history replaces Biquote for research.

- GitHub collector for Step Index is written and tested but dormant: needs merge to main + 3 secrets. Then run it once
  with workflow_dispatch and check `github-deriv-collector` in quorum_workers and Step Index freshness.
- No keyless public broker feed for XAUUSD/US30 was found; staying on Biquote for live data.

## 2026-12-03 news collector
Add GitHub secrets already exist (CF_*). After the first scheduled run check `SELECT COUNT(*) FROM quorum_news_events` and the `github-news-collector` heartbeat in `quorum_workers`.
Research rule: only use rows where `actual_text` is set; forecast is frozen at `release_at`, so surprise = actual_num - forecast_num is lookahead-safe.
Open: FOMC rate and other non-BLS actuals have no source yet.

## 2026-12-03 late
Check: `SELECT worker_id,status,datetime(heartbeat_at,'unixepoch') FROM quorum_workers WHERE worker_id LIKE 'github-%'` every few hours; a stale github-deriv-collector means the loop chain broke (re-dispatch the workflow; the Worker poller covers Step Index meanwhile).
First live Monday dip check: Sunday 23:04 UTC. Verify the `us30_weekly_dip` row leaves OUT_OF_WINDOW and signals appear with source weekly_dip_seeded.

## 2026-12-03
FRED actuals added (cloud/news-core.mjs FRED_MAP). Watchdog grace after the daily break. Pending: verify Claims actual on 2026-12-03, loop self-restart ~03:12 UTC, NFP actual on 2026-12-04, first Monday dip window 2026-12-06 23:04 UTC.

Dashboard: /dashboard (home, strategy library) and /dashboard/classic. Add new research to STRATEGIES in cloud/strategies.mjs and its evidence in cloud/advisory-evidence.sql. Pine scripts unverified in TradingView.

## Update 2026-12-03 (new markets)
Added USTEC, DE30, BTCUSD to collection, research and the home dashboard; see PROJECT_STATUS.md. Open items: first live USTEC/DE30 signals Monday 2026-12-07; one-week review on 2026-12-10; Pine scripts for the two new rules are unverified in TradingView; seeds for the 40/9-day averages live only in D1.

## Update 2026-12-04 (audit branch)
Read docs/AUDIT_LEDGER.md first; it is the single completion ledger. Order of next actions: (1) owner merges PR #5 or allows the merge, then deploy `cloud/dist/worker.single.mjs` from the merge commit and verify (steps in docs/RELEASE_BATCH1.md); (2) after 2026-12-07 00:00 UTC watch real XAUUSD/US30 weekend data for MISSING or MISMATCH gaps before claiming Stage 3 live acceptance; (3) run the lab on real XAUUSD candles (`python -m quorum.lab research`), compare any exported Pine in TradingView trade by trade; (4) schedule `python -m quorum.lab watch` for any STRESS_TESTED candidate; (5) separate authorization needed to deploy Stages 3-8. Rules unchanged: advisory only, real trading disabled, Step Index paused, USTEC/DE30 retired.

## Update 2026-12-04 (cloud lab)
- Architecture: GitHub Actions runner (`python -m quorum.lab_runner`, `.github/workflows/lab-runner.yml`) + D1 as the single research store. Decision record: docs/CLOUD_LAB_ARCHITECTURE.md. Worker routes in `cloud/lab.mjs` (`/lab`, `/api/lab/*`), shared tables in `cloud/lab-schema.sql`.
- To go live (each needs owner authorisation): merge audit branch, apply lab-schema.sql to D1 (additive), deploy Worker bundle (`cloud/dist/worker.single.mjs`), let `lab-runner.yml` start from main, create an Access service token and set `QUORUM_AUTOMATION_CLIENT_ID`, then send a test notification from /lab and confirm it actually arrives.
- Never claim: TradingView parity (needs real export), delivery (needs a received test), live acceptance of the session calendar (needs post-2026-12-07 data).
- Rollback for this work: nothing is deployed; deleting the branch or not merging leaves production untouched.

## D1 profiling and Access token (2026-12-04)
- Read the profile with `SELECT sig,calls,rows_read FROM quorum_query_profile WHERE day=date('now') ORDER BY rows_read DESC LIMIT 12` after the new Worker is live.
- Service token setup: docs/ACCESS_SERVICE_TOKEN.md. Existing Quorum Discovery Alerts / Daily Research Report automations are not visible from the cloud session; they need the token and the contract in that file.

## After the 2026-12-04 rollout
- Live: Worker `71eb4c17`, lab tables, `lab-runner.yml` on main (restart chain proven). Check `/api/lab/overview` and `quorum_query_profile` for read cost; confirm a full UTC day in the Cloudflare D1 metrics.
- Waiting on the owner: Access service token (docs/ACCESS_SERVICE_TOKEN.md), Premium Fusion v1.05 source, TradingView trade export + matching candles, real candle files. Then: upload at `/lab`, import candles, parity report, research, prospective paper.

## Update 2026-12-08 (after PR #10)
Production is Worker `7b312d29` (rollback `766bd69f`). Do not change production code without separate owner authorization. Open verifications, each with a scheduled reminder: Dec 8 daily-break repair (23:30 UTC), Dec 8 full-day D1 reconciliation (Dec 9 00:30 UTC, compare quorum_read_budget with Cloudflare GraphQL), Dec 11 weekend closure and Friday close (Dec 12 00:30 UTC), BTCUSD review (Dec 10 02:00 UTC). Mark acceptance only from evidence; never classify unexplained gaps as closures; never mix provider datasets.
Owner actions pending: Access service token steps in docs/NOTIFICATION_SETUP.md (no secret in chat); supply Premium Fusion v1.05 source, trade list and candles (docs/PREMIUM_FUSION_BASELINE_PROCEDURE.md); decide on historical sources and review their terms (docs/HISTORICAL_DATA_SOURCES.md).
Tooling notes: the project shell has no egress to data hosts; use the signed-in Chrome tab for small retrievals and Cloudflare dash APIs; the D1 MCP works again.

## Update 2026-12-08 (completion directive)
Single status list: docs/COMPLETION_LEDGER.md. Premium Fusion v1.05 source is in the owner uploads (`b3804623-attachment.txt`, SHA-256 7c33930f...); it is Pine v6 and the interpreter rejects it explicitly; gap list in docs/PREMIUM_FUSION_V105_GAP.md. Next action: implement the listed Pine v6 constructs under the release gates, then the Exness tick-to-candle adapter. Owner MT5 exports (XAUUSD M5/M15, US30 M5, BTCUSD M5) are in the uploads, feed not stated.

## Update 2026-12-08 (afternoon)
- main has PRs #1 to #19; PR #20 (calendar registry, tick import, inventory, notification findings) is awaiting CI/merge. Python and docs only, no Worker deploy since version 68a5a9cb.
- Premium Fusion v1.05 is in production as an uploaded original (PENDING_VALIDATION). Nothing can be researched until a dataset qualifies: none of the owner's candle files
  records provider or timezone (docs/OWNER_DATASET_INVENTORY.md), and no Exness session calendar exists (docs/PROVIDER_CALENDARS.md).
- Indicator seeding and partial-exit accounting are corrected consistently across interpreter, research scoring and paper testing (PR #19); parity with TradingView is unproven.
- D1 free-tier daily read limit was hit on 2026-12-08 (~05:18 UTC); resets 00:00 UTC. Find the heaviest reader from D1 analytics before adding load.
- Notifications: ChatGPT scheduled tasks cannot present an Access service token; see docs/NOTIFICATION_SETUP.md. Real trading stays disabled.
- Owner actions: see the ledger update of 2026-12-08 13:00-14:00.


## Handoff 2026-12-08 evening
1. After 00:00 UTC Dec 9: run only bounded D1 reads (quorum_read_budget by source, quorum_workers, lab_jobs counts, lab_uploads/lab_strategies for upload bd2f082b, collector last candle times).
2. Confirm the first drain-mode runner run in GitHub Actions; roll back with RUNNER_MODE=continuous if needed.
3. Deploy the Worker (optional upload timeframe) through the release gates, then re-upload Premium Fusion with timeframe M15 only if the owner wants that binding (new upload id, same source hash).
4. Owner actions pending: MT5 metadata, email secrets, Exness terms review before any tick import.

## Handoff 2026-12-09
1. Watch qualified bars per stream (latest `lab_quality_reports`); when a stream reaches 1,000 the runner starts its first research round on its own. Do not lower the minimum.
2. Owner re-uploads Premium Fusion with timeframe M15 and supplies tick size, tick value, point value; until then no genuine Premium Fusion baseline.
3. Fri Dec 11 22:00 UTC onward: weekend-closure repair and Friday-close evidence (scheduled reminders exist).
4. Keep dashboards from polling faster; check `worker-http` daily reads stay small.
5. Daily-report email, if wanted, needs an owner decision (new outbox kind); not implemented.

## Handoff 2026-12-09 (afternoon)
1. After merge, confirm the first DAILY_RESEARCH_REPORT row appears at the next ALERT_CHECK after 00:00 UTC and reaches DELIVERED; ask the owner to confirm receipt.
2. Confirm the runner restarted on the new code (new job kinds AGGREGATION_CHECK; STEP_INDEX quality reports under `STEP_INDEX:DERIV_PUBLIC:300`) and that at least three interval-mode restarts keep the heartbeat under 900 s.
3. Owner inputs still needed: Premium Fusion M15 registration + MT5 tick size/value/point value; Step Index Pine source (upload on M5) and a verified execution cost (`lab_control` key `cost:STEP_INDEX`); Exness terms review.
4. D1 reconciliation measured (Dec 8: platform 775,598 vs Quorum-recorded 573,859 rows read, 74%); the ~26% gap is unattributed. Next: find which statements are unmetered (profile table `quorum_query_profile`) and repeat for Dec 10.
5. Fri Dec 11 22:00 UTC onward: Friday-close and weekend observations (reminders exist). Do not declare calendar acceptance on one Friday.


## Step Index specification and discovery
Code: quorum/step_index_spec.py, quorum/step_discovery.py, runner h_discovery. Owner must verify volume step, swap basis and timezone, account specs, spread distribution, feed identity and the margin/leverage figure. Do not grant demo eligibility until those rows are VERIFIED. A Pine upload is now optional.

## Acceptance handoff (Dec 9 evening)
- Do not retry the rejected Step Index candidate against its spent holdout; the next Step Index round waits for 200 fresh bars (AWAITING_FRESH_HOLDOUT).
- Compile and parity package: `python -m quorum.ctrader_package OUTDIR`. Record a result only after it compiles and passes in a real cTrader environment.
- Owner actions: enable branch protection on main if wanted; verify the five Step Index items (record via `step_index_spec.record_verification` with a source); register Premium Fusion M15; supply MT5 tick metadata.
- Next observations: Dec 10 report (first cycle after 00:00Z), Dec 10 full-day D1 query (reminder trig_015GQALAL75CNRSZXWqFCjVA), Dec 11-13 Friday close and weekend (trig_01WiCWTMSfgrDK9MyqD6xaqP).

- cTrader: compile OWNER-CONFIRMED for the five parity cBots. Next: owner runs QuorumBarDump on the carrier CSV, sends the log; run `compare_bars.py` then `compare_signals.py`. Record parity only on a passing result. Feed identity stays UNVERIFIED. See docs/CTRADER_CSV_PARITY.md.

## Owner checklist (consolidated, Dec 10; evidence already supplied is not requested again)
1. GitHub branch protection: apply `docs/branch_protection.json` (Settings > Branches or Rulesets); blocked from the sandbox. Status: OPEN.
2. cTrader parity: compile QuorumBarDump and QuorumSignalHarness; run Step 1 carrier check, then Step 2 or Alternative B; send the JSON/logs. Status: OPEN.
3. Tick CSV: tell Quorum the layout cTrader shows for "Tick data from CSV file" and any authorised genuine tick/M1 source. Status: OPEN.
4. Step Index account specs, volume increment, margin/leverage (~1:10,000 implied), swap basis and timezone, spread distribution, Deriv-vs-cTrader feed identity: owner screenshots/values. Status: OPEN (execution stays PROVISIONAL).
5. Premium Fusion v1.05 M15 registration and Exness MT5 tick size/value/point value (docs/PREMIUM_FUSION_M15.md, docs/OWNER_MT5_METADATA.md). Status: OPEN.
6. Daily Gmail report: confirm the Dec 10 report reached the inbox (Dec 9 report already confirmed). Status: OPEN.
Dates: Dec 11 Friday-close, Dec 12-14 weekend/reopening scheduled checks (four markets).

- cTrader (Dec 10): harness compiled and logic parity VERIFIED (859/859, owner-reported). Owner next: compile QuorumBarDump and run the candle reconstruction check; then the cBots on cTrader-built bars for native indicator parity. Do not mark those verified before compare_bars.py / compare_signals.py pass.

- cTrader (Dec 10): reconstruction 992/993 preserved. Owner next: paste the updated QuorumBarDump.cs, rerun on the new carrier CSV (end date Dec 9), run `compare_bars.py`; only if IDENTICAL, run the five QuorumParity cBots on the same data and `compare_signals.py` per template. Do not mark reconstruction or native parity verified before those pass.

- cTrader parity (Dec 10): DONE for the scoped dataset and five parameter sets (reconstruction 1,152/1,152; signals 859/859). Do not reuse for other datasets/parameters; a new survivor needs its own comparison (`export_for_survivor` reports `parity`). Remaining cTrader-related owner items: feed identity (compare Deriv public candles with the cTrader feed for the same period, a separate test), SL/TP and execution checks on a demo account only after the five Step Index verifications.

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

## Dec 13 update
Unified dashboard accepted by the owner and frozen; it is the default at `/dashboard` (Worker variable `QUORUM_DEFAULT_DASHBOARD=app`). Legacy pages stay at `/dashboard/home`, `/dashboard/classic`, `/advisory`, `/lab`. Native cTrader stream is now an independent quality target and is NOT qualified (see docs/PROJECT_STATUS.md, 2026-12-13). Scheduled follow-ups: D1 cost and separation check (Dec 13 12:15Z), Premium Fusion diagnostics (Dec 14 00:45Z), weekend reopening (Dec 15 00:30Z), consolidated audit (Dec 15 03:00Z). Next owner decisions: deeper XAUUSD/US30/BTCUSD history, a second discovery family, GitHub secret scanning, repository license. Do not mark pending requirements complete without evidence.

## Dec 22 update
VTA paper tests added (see docs/PROJECT_STATUS.md, 2026-12-22). Owner steps: apply `cloud/vta-schema.sql`, redeploy the Worker. Then check the owner research page "VTA paper tests" section after a few sessions; compare with the backtest line only after 15-30 closed trades per test. Do not change the rules mid-test.

## Dec 28 update
Candlestick and SMC reference added (`docs/CANDLESTICK_SMC_PLAYBOOK.md`) at the owner's request, for manual setups. About 30
infographic setups were tested on local data and rejected; the owner's H1 FVG -> M5 CHoCH + engulfing method is the closest
candidate (gold only, weak against placebo). Five live-only paper tests keep running; none has traded yet over the holidays.

## Handoff 2027-01-01: where G1 stands
Read `docs/G1_GO_NO_GO_REPORT.md` first (decision, prerequisites, exact cutover approval text, G2 to G6 steps, incident assessment), then `docs/OWNER_ACTION_PACKAGE.md` and `docs/PREFLIGHT.md`. The day-of checks are now one command (`docs/owner-tools/preflight.mjs`). Nothing in G1 to G6 has been executed against production; deployment needs ChatGPT's G1 go and the owner's written approval of the exact text, and is done with `deploy-inherit.mjs` on the owner's computer. Do not rebuild final-1, do not reapply governance SQL, do not activate the private runner before G3 authorization.

## Handoff 2027-01-01 (later): cutover path
Use `docs/CUTOVER_OWNER_PROCEDURE.md` (preflight, then `cutover.mjs`). The governance incident is closed (`docs/G1_GO_NO_GO_REPORT.md` section 5b). Do not re-run T1/T1B/T1C, rebuild final-1 or reapply governance SQL. Any change to `cutover.mjs`, `preflight.mjs`, `deploy-inherit.mjs` or `snapshot.mjs` changes the SHA-256 values stated in the G1 approval text and the procedure: update them together.

