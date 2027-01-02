# Quorum development status — 2026-11-30

Draft PR #1, branch quorum-research-foundation. Main unchanged.
Baseline CI at 2a8504c: Python 3.10 and 3.12 each ran 180 tests; one failure
(test_position_limit_and_open_positions); evaluations skipped. The regression
was addressed by explicit existing exposure reconciliation; new CI pending.

Implemented, verification pending: cost-inclusive risk, exposure reconciliation,
local feed bridge, market profiles, persistent experiments, dataset checkpoints,
frozen forward evidence, adaptive family budgeting, paper suspension and local
read-only dashboard. This is NOT an operational continuous learning deployment.

Outstanding: native authenticated providers and rate limits; instrument-specific
contract conversions and verified cost metadata; stronger session calendars;
independent forward cohorts and equivalent champion/challenger comparisons;
paper simulator; worker leasing/heartbeats/recovery; authentication for remote
dashboard; full security audit and real-data validation. No real orders.

Verified subsequent checkpoint 86c8234: 181 unit tests and 15 evaluations passed
on each of Python 3.10 and 3.12. Later adaptive, dashboard, provider and integration
tests require separate CI verification. Read-only Kraken and Twelve Data adapters
now exist; live credentials, provider entitlements and network operation remain
unverified. Deriv and MT5 native connectors are still outstanding.

Integrated cycle: native Deriv and MT5 demo adapters, terminal loss metadata,
monetary paper sizing helper, virtual accounts, matched-window comparisons,
persistent scheduler, and read-only dashboard routes implemented on development
branch. Live provider and MT5 verification, real prospective learning evidence,
complete feature-level dashboard and remote security are not yet accepted.

Public-data verification workflow added for Kraken and Deriv, explicitly
historical replay only; actual prospective performance and broker cost evidence
remain mandatory acceptance gates. Source-level security review in SECURITY_REVIEW.md.

Verified checkpoint 7ee643d: 193 unit tests and 15 evaluations passed on
Python 3.10 and 3.12. Public data workflow run 46351700306 succeeded on 60c4a05:
Kraken BTCUSD reported 720 closed candles; Deriv Step Index reported 999.
Two research replays each; zero forward observations/virtual trades in that run.
Costs were hypothetical; no prospective performance or profitability verified.
V3 now excludes backfilled candles predating candidate creation from prospective
learning and paper simulation. Backup command and regression tests added.

Finalization: prospective adaptive-vs-full-grid matched-window trials added;
virtual accounts now apply daily loss, marked drawdown and losing-streak gates;
suspended virtual positions continue protective exits. No actual prospective
comparative results claimed. Tests pending.

Added adaptive-vs-static prospective trials, Windows CI, narrow source/history
security checks, local readiness evidence CLI and Windows setup guide. Real
broker costs, all-market history, nonoverlapping prospective results and
independent security acceptance remain unverified.

Dashboard evidence filters and source metadata view added. Portfolio page now
shows actual aligned closed-return correlations with at least 30 observations;
missing/unmatched data is not interpreted as zero correlation. This remains
read-only research, not consolidated account exposure.

Cloud V5.1: owner selected four streams, Cloudflare + GitHub free-first. V3 deployed health confirmed, but both collector/candle tables empty; no accepted scheduled collection. Integrated V5.1 Worker includes public shell, owner-gated data API, chart, deterministic research families, chronological holdout, frozen prospective trials, independent hypothetical paper accounts, research heartbeats and migration. V5 cloud tests and narrow security CI passed. V5.1 CI pending. No production deployment of V5.1 or Cloudflare runtime/CPU acceptance yet. Deriv public mappings and private Access config must be verified. No full Python parity, broker-certified costs, learning edge or execution authorization.

## 2026-12-02: cloud rules milestone (M4) on dev/cloud-rules-m4

Verified locally: 127 node tests, 250 Python tests, 17/17 system evaluations.
Cloud worker `quorum-ai` now runs four real rules on its stored candles (research evidence only, no orders):
XAUUSD Premium Fusion (M15), Step Index Q v2 (M5), US30 Monday dip and US30 all-day-long (M5, Philippine clock).
Each JS port is tested for exact parity with the Python engine on real MT5 history: Step Q 242 decisions and all plans
identical on two 6,000-candle slices; US30 rules identical on real US30 slices (9 dip and 19 all-day-long signals).
Deriv rate limits: measured about 15 collection errors in 16 hours, mostly HTTP 429 at the upgrade step. The old backoff
escalated to 6 hours and a fetch window of 98 candles could not backfill it, leaving holes of 17.7 h and 6.6 h in Step Index
data. Backoff for rate limits and network errors is now capped at 30 minutes and the fetch window is 288 candles (24 h of M5).
Unverified: the changes are not live until deployed; no TradingView parity for any port; weekly dip needs 25 stored
trading days of US30 candles (the database held about 3) so it reports WARMING_UP; Step Index data from Deriv remains
the only free source and shares Cloudflare egress IPs with other users.
None of the four rules has shown a profitable edge on the user's history (Fusion, Step Q, all-day-long: no edge; weekly dip:
validator approved, skeptic rejected).
Deployment note: the Cloudflare dashboard editor drops new module files, so the worker is deployed as the single file
built by `node cloud/build-single.mjs` (cloud/dist/worker.single.mjs). Existing installs run cloud/rules-schema-2.sql once.

## 2026-12-02 (evening): cloud cleanup on dev/cloud-rules-m4
Owner decision: US30 is not traded on Deriv, so the Deriv US30 stream (OTC_DJI) is retired. Collection disabled in
quorum_markets; US30 rules read the Biquote feed only (`sources` allow-list in rule-runner); V12 key list, dashboard
selector and enable-focus.sql no longer list it. Stored Deriv US30 candles are kept, not deleted.
Collector: Step Index polls first (180 s), gold polls every 5 and 10 minutes (duplicate of Biquote); the history
backfill now runs when a duplicate gold stream fails, but never while Step Index is unhealthy.
Step Index gaps (78 + 212 bars) were filled from the owner's MT5 export after an exact match against the Deriv feed
on 272 daily and 137 M5 candles; the series is 723 contiguous bars. MT5 US30 differs from Biquote by about 0.08%, so it
was NOT imported into the Biquote series (it would create a seam); the weekly dip warms up from live Biquote data.
Verified locally: 130 node tests, 250 Python tests, 17/17 evaluations.
Open: Deriv upgrade-429 from shared Cloudflare egress cannot be fixed from our side; cTrader awaits approval;
Biquote keeps about one week of M5 history, so its archive backfill is parked by design.

## 2026-12-02 (late): Deriv reduced to Step Index only
Deriv gold (M5 and M15) disabled: it duplicated Biquote gold and used the shared-IP Deriv quota that Step Index needs.
Deriv now polls one stream. xau_fusion reads Biquote only. Deriv documents that unauthenticated public WebSocket use is
counted per client IP, and Cloudflare egress IPs are shared, so 429s remain possible; fixing it needs an authenticated
app token (owner approval, not done) or an own-IP collector.
Added `python3 -m quorum.ticks`: converts broker tick files (such as Exness tick history zips) into completed OHLC
candles and compares them with another candle CSV. Offline research helper; Exness data must be downloaded by the owner.
Exness tick history is public (bid/ask, whole months), but the page does not state the time zone or list instruments,
so the timezone must be checked by comparing against Biquote before use (`--compare`, `--utc-offset`).
Verified locally: 130 node tests, 256 Python tests.

## 2026-12-02 (night): GitHub Actions Step Index collector (not yet active)
cloud/collector/deriv-collector.mjs fetches Step Index M5 from Deriv's public feed from a GitHub runner and writes
missing closed bars to D1 over Cloudflare's REST API, reusing the worker's tested parser and gap logic. It records a
`github-deriv-collector` heartbeat; the Cloudflare poller stays quiet while that heartbeat is ONLINE and under 12 minutes
old, and resumes as fallback otherwise. Workflow: .github/workflows/deriv-collector.yml (every 5 minutes).
It is inactive until: the workflow reaches `main` (GitHub runs schedules from the default branch only; merge needs the
owner), and three repository secrets exist (CF_ACCOUNT_ID, CF_D1_DATABASE_ID, CF_API_TOKEN scoped to this D1 database).
Unverified: whether Deriv also throttles GitHub's addresses; no live run has been made from this environment.
Verified locally: 135 node tests.

## 2026-12-02 (night): GitHub Step Index collector is live
Owner authorised setup. Cloudflare API token (D1 Edit only, no expiry) stored as GitHub secret CF_API_TOKEN,
with CF_ACCOUNT_ID and CF_D1_DATABASE_ID. dev/cloud-rules-m4 fast-forwarded into main (f065c7b). Worker version 1e61f510
deployed. First manual run succeeded: Deriv accepted the GitHub runner, collector heartbeat ONLINE, the 12:50 to 14:50 UTC
hole filled, Step Index 748 contiguous bars. Scheduled runs every 5 minutes from main; Cloudflare poller is the fallback.
Open: GitHub scheduled runs can be delayed; Biquote remains the XAUUSD/US30 feed.

## 2026-12-02 (night): offline strategy study on MT5 history
(removed 2026-12-28: derived from restricted provider data; see docs/DATA_RIGHTS_NOTE.md): 10 pre-registered ideas per market on XAUUSD and US30 M15 (2018 to Nov 2026), three time
splits, costs and stress costs. No variant earns a net profit in both DEV and VAL; none survives a 20-test correction.
RSI(2) pullback loses significantly after costs. One gross effect on gold (long at the New York rollover hour) is positive
every year but is probably a spread artifact; unverified without bid/ask tick data. Costs are assumptions, not broker data.

## 2026-12-03 Economic calendar collector
- New table `quorum_news_events` (cloud/news-schema.sql, applied to the live D1): release time, consensus (forecast, frozen at release), previous, official actual.
- `cloud/collector/news-collector.mjs` runs on GitHub Actions every 15 minutes (`news-collector.yml`). Consensus and release time come from the public weekly calendar feed (no actuals in it).
  Actuals come from the BLS public API for NFP, unemployment, average hourly earnings, CPI and core CPI (m/m and y/y). Other releases keep a NULL actual (unsourced, not guessed); FOMC and PCE are not covered yet.
- The Step Index workflow cron moved to off-peak minutes because GitHub had run no scheduled workflow in this repo for 6+ hours.
- Cloud tests: 141 passing; Python 256 passing.
- 2026-12-03 22:00 UTC: GitHub had still run no scheduled workflow (only manual dispatches) after moving the cron. The Worker now also runs the news collector
  (`newsCycle`, every 15 minutes, only while the GitHub heartbeat is stale); first Worker run `worker-news-collector` ONLINE at 22:00:31 UTC. Cloud tests 143 passing. Worker deployed from main eb8c404.

## 2026-12-03 scheduler, watchdog, market profiles, Monday dip seed
- GitHub's cron never fired for this repo. `deriv-collector.yml` is now a self-restarting loop (about 5 hours, 5-minute cadence, news every 15 minutes, then `gh workflow run` for the next job; cron every 4 hours as a restart net). Candle and news heartbeats confirmed advancing; the self-restart step itself is unverified until the first loop ends.
- Feed watchdog in the Worker raises `FEED_STALE` events (market-hours aware, once per 30 minutes per feed).
- `quorum_market_profile` (3 rows) holds derived behaviour statistics; `quorum_daily_seed` holds 40 US30 daily closes so the Monday dip no longer waits for 25 Biquote days. Stored closes always override the seed; signals made on seed days carry source `weekly_dip_seeded`.
- Offline: US30 Monday dip +0.36% per trade (t 2.6, p 0.015); gold and Step Index multi-hour/scalp ideas have no edge. See docs/STRATEGY_ADVISORY.md.

## 2026-12-03 Advisory view and explainer
- New page `/advisory` (linked from the dashboard sidebar) and APIs `/api/advisory`, `/api/advisory/explain` (owner-only, GET). Per market: stance, suggestions each with Why / Evidence / Caveats / What would change this, profile chart (hourly share of movement, UTC with Manila tooltip), live Monday-dip state, economic calendar table.
- "Ask the advisor" is a rule-based explainer over stored evidence (`quorum_advisory_evidence`, 13 curated findings from `(removed 2026-12-28: derived from restricted provider data; see docs/DATA_RIGHTS_NOTE.md)/make_evidence_sql.py` -> `cloud/advisory-evidence.sql`). It is not a language model and cannot create evidence; no paid service. To update the advice, edit the script, regenerate the SQL and apply it.
- Cloud tests 156 passing. The page script is executed against a fake DOM in `cloud/advisory.test.mjs`.

## 2026-12-03 FRED actuals and watchdog fix
- News collector now fills actuals for Federal Funds Rate, Core PCE and PCE m/m, Unemployment Claims and JOLTS from the public FRED CSV download (no key). Polled in the first cycle of each hour for releases up to 3 days old; actual_source='FRED'. BLS still covers NFP, unemployment, earnings, CPI.
- Feed watchdog no longer alarms in the first 20 minutes after the daily break (FEED_STALE false positive seen at 23:00 UTC).
- First live FRED check: Unemployment Claims on 2026-12-03 13:30 UTC.
- Audit: all cloud and collector tests pass; Deriv 429s on Step Index persist (~26/day) but the GitHub poller keeps candles flowing.

## 2026-12-03 Live conditions (continuous research)
- New table quorum_live_profile (cloud/live-schema.sql, applied). The Worker recomputes hourly, per stream, from stored closed candles: 7-day and 24-hour median bar range, ratio to the long-history typical range, volatility regime (HIGH above 1.5x, LOW below 0.67x), 24h change, stored-bar coverage and range by UTC hour.
- The advisory page shows a Live conditions panel per market. Statistics only; no raw prices stored.
- Limit: with about a week of stored candles the weekly figures are thin; the reference is the long MT5 history where the timeframe matches.

## 2026-12-03 Dashboard rebuilt around the strategy library
- /dashboard is now a home page: per-pair cards, a matrix answering "has Quorum researched a strategy for this pair", and a strategy library per market (cloud/strategies.mjs, cloud/home.mjs). The previous eight-page dashboard moved to /dashboard/classic.
- Each strategy card shows verdict, rules in plain words (copyable), how to test on a demo account, live rule state and evidence. TradingView Pine scripts are served for the two US30 rules at /api/strategy/<id>.pine (owner only). They were written from the rule definitions and have NOT been compiled or backtested by Quorum.
- Only the US30 Monday dip is flagged CANDIDATE; every other researched idea is NO_EDGE. Update statuses in cloud/strategies.mjs when new research lands.

## 2026-12-03 Second gold study
- New library entry gold_overnight (status WATCH): gold drifts up 23:00-02:00 UTC; net positive only from 2023 at the assumed cost. Needs a forward demo test of at least 30 trades with the real spread recorded. Evidence row gold_overnight applied to D1.
- Weekday, daily momentum and session ideas showed nothing. Step Index is a random walk by construction: no directional strategy can be expected to have an edge.

## 2026-12-03 Health investigation
- Step Index research starved: the Worker never polls Step Index while the GitHub collector feeds it, and research only ran for streams the Worker polled (or when the Deriv circuit was open). Last Step Index V8 job was 2026-12-02 21:23 UTC. Fix (deployed, verified: status moved to AWAITING_NEXT_WINDOW at 00:55 UTC): every 5 minutes Step Index gets one full research turn. The offline path alone could not start new jobs and refreshed the heartbeat, so the heartbeat cannot gate it.
- Dashboard health now groups workers: active (<45 min), idle (<6 h) and retired (older). The retired ones are the old Deriv XAUUSD and US30 streams and the egress diagnostic.
- Known limitation, not fixed: V8 research needs 136 strictly contiguous bars. Gold and US30 have a daily break and weekends, so M5 can only run in the 11 hours after a reopening and gold M15 (34 hours) and V12 gold M15 can never run. A session-aware gap rule would fix it and changes research semantics, so it needs owner approval.
- Deriv 429s (about 21 a day on Step Index plus the history backfill) are rate limits on the Worker's Cloudflare address; the GitHub collector keeps the candles flowing.

## 2026-12-03 Classic dashboard cleanup; gap-rule decision
- /dashboard/classic: removed the cTrader stream option and authorisation link, removed the Deriv-vs-Biquote comparison panel (Deriv gold and US30 are no longer collected), updated the stale Strategy Lab note, renamed the gateway panel to "Deriv fallback connection" with an explanation, and added a Home link. Backend queries are unchanged.
- Decision: the session-aware gap rule for V8/V12 was NOT made. Forward windows, shadow accounts and frozen trials all index bars by exact epoch arithmetic, so allowing gaps in only the job-start check would create trials that can never be evaluated forward. It would need a redesign of window indexing with its own tests. Cloud research stays gap-strict; long-history research is done offline on the MT5 exports.

## 2026-12-03: new markets USTEC, DE30, BTCUSD
- Owner chose BTCUSD as the 24/7 market for now (Step Index paused, data and Step Q kept); review after one week (2026-12-10), then decide whether to keep it or try another pair (XAGUSD is the next candidate).
- Biquote (free feed) carries USTEC, DE30, BTCUSD, XAGUSD (verified with cloud-newmarkets-probe.yml). USTEC, DE30, BTCUSD M5 streams are enabled and collected; the Biquote collector now polls up to three due streams per visit and the V12 freshness guard is 420 s.
- Rules: ustec_weekly_dip (9-day average, Mon 07:04 PH) and de30_weekly_dip (40-day average, Mon 15:04 PH), both exit Wed 04:55 PH, running live in the rule runner. Daily-close seeds (90 days each, from MT5 exports) were loaded into quorum_daily_seed in D1 directly (not committed).
- Study: (removed 2026-12-28: derived from restricted provider data; see docs/DATA_RIGHTS_NOTE.md)/study_newmarkets.py. USTEC and DE30 Monday-to-Wednesday long are CANDIDATE (t 2.5 and 3.0, positive in all periods; unfiltered Monday buys are also positive, so the window matters more than the dip). AllLong USTEC/DE30, Zone Break on gold, silver and BTCUSD: no edge. Costs assumed; 9 tests run.
- Deployed Worker version 0f4f3be... from commit 205ff08. Strategy cards and evidence rows added to the home dashboard.

## 2026-12-03 D1 read-quota incident
- D1 free tier (5M rows read/day) was exceeded (10M in 24 h) after adding USTEC/DE30/BTCUSD; writes/collection paused until 00:00 UTC.
- Cause: per-minute `SELECT DISTINCT provider` scans in the rule runner (x6 rules) and `COUNT(*)` candle scans in the dashboard/home data.
- Fix (commit 1210380, Worker 8a529539): rule runner uses each rule's declared `sources`; counts now use MIN/MAX(epoch) index lookups (bars approximate).
- Follow-up: re-check read volume after the 08:00 Manila reset; Workers Paid only with owner approval.

## 2026-12-04 USTEC and DE30 retired from live
- Owner decision: Quorum focuses on US30, XAUUSD, BTCUSD (Step Index stays paused). USTEC/DE30 collection, live Monday-dip rules, dashboard tabs, cards and suggestions removed (commit e1e8163, Worker 8c9e56bf); quorum_markets rows set enabled=0.
- Kept: offline study ((removed 2026-12-28: derived from restricted provider data; see docs/DATA_RIGHTS_NOTE.md)) and D1 evidence rows, plus the stored candles/seed. To bring them back, revert e1e8163.

## 2026-12-04 Audit and upgrade (branch audit/full-repair-2026-12, draft PR #4; NOT deployed)
- Production unchanged: Worker 8c9e56bf (bundle e1e8163). Batch 1 release (PR #5, commit c34893d, CI green) prepared; D1 recovery bookmark 00000022-000005e2-00005137-b34e4efbb4f67823958543f12d8e223a recorded and the additive `quorum_read_budget` table applied. Merge and Worker deploy are pending (the merge action was blocked in the session). See docs/RELEASE_BATCH1.md.
- Stage 3 (session-aware windows, calendar NY17-v1, active from 2026-12-07 00:00 UTC) and the research evidence ledger are done locally; no live acceptance until real post-activation data is seen.
- Stages 4-8 done locally: Pine interpreter and Strategy Evolution Lab, persistent paper watch, local dashboard pages, discovery alerts and daily report, security review. Stage 9 regression and Stage 10 handoff: see docs/AUDIT_LEDGER.md (single completion ledger).
- Verified locally: 206 node tests, 309 Python tests, 17/17 system evaluations.
- Commands: `python -m quorum.lab submit|research|watch|report` (see quorum/lab.py).

## 2026-12-04 Batch 1 live; cloud lab integration built (audit branch only)
- Production: Worker b820d11d (Batch 1, merge f6b9f47). Live checks passed: health, auth redirect, budget meter writing. Cloud lab code below is NOT deployed.
- Built and tested locally on audit/full-repair-2026-12: D1 adapter and fenced job queue, GitHub Actions research runner (workflow added, not yet on main), Pine arrays/loops/request.security, candle and TradingView import with parity workflow, Worker `/lab` routes and page, notification outbox. See docs/AUDIT_LEDGER.md Stage 11 for the implemented / tested / CI / deployed / live table.
- Blocked on owner: Premium Fusion v1.05 source, a TradingView trade export plus matching candles, Access service token for the automations, authorisation to merge/deploy, and applying `cloud/lab-schema.sql`.

## D1 consumption (2026-12-04)
Root cause of the ~4M rows/day: a Step Index `SELECT DISTINCT provider` over `quorum_candles` ran every scheduled minute (2,372 rows). Fixed in the audit branch; per-statement profiling (`quorum_query_profile`) added. Live confirmation pending deployment. See AUDIT_LEDGER Stage 12.

## Rollout 2026-12-04
PR #4 merged (`e6c7106`), schema applied, Worker `71eb4c17` live, lab runner running on GitHub Actions. Rollback: Worker version `b820d11d`; Time Travel bookmark `00000023-00000e8a-00005137-e0908f931bad58fde75bbdd82d90e704`. The application is NOT complete: no real strategy or history is loaded, and notification delivery is unverified. See AUDIT_LEDGER Stage 13.

## 2026-12-05 Market data integrity (branch fix/data-integrity-gap-repair; awaiting owner authorization to merge/deploy)
Evidence-based data qualification gate, boundary-aware Worker gap repair and a Python session calendar. Unknown gaps are never treated as closures; affected datasets cannot reach strategy validation until quality requirements pass. See docs/AUDIT_LEDGER.md Stage 14.

## 2026-12-08 PR #10 released; operational acceptance in progress
Merged and deployed PR #10 (Worker `7b312d29`, deployment `eeda0731`, rollback `766bd69f`; D1 bookmark `00000048-00000424-0000513b-0c446be38128078d5acff21bca85dc97`). PR #11 and #12 (docs only) merged. Bounded repair retry (three empty answers then `PROVIDER_HAS_NO_DATA`), repair allowed during market closures when every collector is fresh, and US30 dip / all-day-long signals labelled OBSERVATIONAL_UNQUALIFIED. Real trading disabled.
Acceptance NOT complete: repair during a real closure, the Friday close, and a full-day D1 reconciliation are scheduled and unobserved (see ledger Stage 16). Calendar acceptance remains partial.
New docs: HISTORICAL_DATA_SOURCES.md (best free sources: Exness ticks for XAUUSD/US30, Coinbase and Binance for BTC), NOTIFICATION_SETUP.md, PREMIUM_FUSION_BASELINE_PROCEDURE.md.
Blocked on owner: Access service token and `QUORUM_AUTOMATION_CLIENT_ID`; which type (local or remote) the two notification tasks are; Premium Fusion v1.05 source, TradingView trade list and chart candles; terms review and download of bulk historical files.

## 2026-12-08 PRs #19 and #20; first genuine research blocked on provenance
- main has PRs #1 to #19; PR #20 (calendar registry, tick import, inventory, notification findings) is awaiting CI/merge. Python and docs only, no Worker deploy since version 68a5a9cb.
- Premium Fusion v1.05 is in production as an uploaded original (PENDING_VALIDATION). Nothing can be researched until a dataset qualifies: none of the owner's candle files
  records provider or timezone (docs/OWNER_DATASET_INVENTORY.md), and no Exness session calendar exists (docs/PROVIDER_CALENDARS.md).
- Indicator seeding and partial-exit accounting are corrected consistently across interpreter, research scoring and paper testing (PR #19); parity with TradingView is unproven.
- D1 free-tier daily read limit was hit on 2026-12-08 (~05:18 UTC); resets 00:00 UTC. Find the heaviest reader from D1 analytics before adding load.
- Notifications: ChatGPT scheduled tasks cannot present an Access service token; see docs/NOTIFICATION_SETUP.md. Real trading stays disabled.
- Owner actions: see the ledger update of 2026-12-08 13:00-14:00.


## 2026-12-08 evening
Runner now has bounded backoff and a scheduled drain mode; qualify() can read imported datasets (still gated by assess()); upload accepts an optional timeframe
(Worker deploy pending); email delivery implemented but disabled until the owner adds GitHub secrets. See docs/D1_RESOURCE_AND_RUNNER.md and docs/EMAIL_NOTIFICATIONS.md.
Next after 00:00 UTC Dec 9: bounded D1 verification (collector freshness, runner recovery, upload bd2f082b validation, read reconciliation), then Worker deploy.

## 2026-12-09
Runner is self-restarting again with 10-minute idle checks (drain mode was cron-dependent and failed). The Dec 8 query step is attributed to open dashboards; polling is now 5 minutes, paused when hidden, with a 60 s server memo. Upload has a timeframe selector. Test email is SMTP-accepted; receipt needs owner confirmation. No dataset has 1,000 qualified bars yet.

## 2026-12-09 (afternoon)
Owner confirmed Gmail delivery. Added: DAILY_RESEARCH_REPORT email (quorum/daily_report.py, one per date at 08:00 PHT, honest on empty days), deterministic M5-to-M15 aggregation
(quorum/aggregate.py; 712/712 complete buckets match the provider's native M15), Step Index back in the lab (M5 and derived M15 quality assessment; research gated on a verified
execution cost and an uploaded strategy), exponential rate-limit backoff in the Deriv collector, daily AGGREGATION_CHECK evidence job, cache-authorization test. Runner changes take
effect at the next runner restart (workflows run from main); the collector change at the next collector chain restart. No Worker deploy was needed.


## Step Index (Dec 9 evening)
Owner-supplied cTrader specs are stored as append-only evidence. Execution assumptions are PROVISIONAL (1-pip baseline). Daily DISCOVERY_ROUND runs on qualified bars only. Alerts are suppressed until every required item is VERIFIED. See docs/STEP_INDEX_CTRADER_SPEC.md.

## Release acceptance (Dec 9 evening)
The first daily report was delivered and owner-confirmed (VERIFIED COMPLETE). Engineering and operational acceptance are assessed separately in docs/FINAL_RELEASE_ACCEPTANCE.md. Neither is declared complete. Open: second live daily report, full-day D1 reconciliation, Dec 11-13 observations, cTrader compile/parity, owner-supplied Step Index verifications, Premium Fusion M15 registration and metadata.

Dec 9 night: five cBots compiled in owner's cTrader (owner-confirmed); signal parity PENDING; feed identity UNVERIFIED. CSV carrier package prepared (docs/CTRADER_CSV_PARITY.md). Order placement remains compiled out.

Dec 10: four active markets confirmed (no replacement of BTCUSD). cTrader package now also carries QuorumSignalHarness (signal logic only, uncompiled). Compile of five cBots OWNER-CONFIRMED; parity PENDING; feed identity UNVERIFIED. D1 read gap diagnosed but not fully explained (ledger).

Dec 10: C# signal-only logic parity VERIFIED by owner (859/859 on 993 genuine bars, five candidates). Native indicator parity, candle reconstruction and feed identity NOT verified; order placement disabled.

Dec 10: candle reconstruction first run PARTIAL (992/993 exact, offset 0; terminal bar not logged). Package updated with genuine run-out bars, scope.json and OnStop FINAL; retest pending. Native indicator parity not started; feed identity UNVERIFIED; orders disabled.

Dec 10: native cTrader candle reconstruction (1,152/1,152) and signal parity (859/859, five cBots) VERIFIED for the scoped dataset and parameter sets (owner-reported). Evidence integrated into the qualification workflow as scoped, append-only parity rows; execution gates unchanged. Feed identity UNVERIFIED; SL/TP, execution parity, profitability not established; orders disabled.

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

## 2026-12-13: status refresh (documentation only)
- Unified dashboard (`cloud/app.mjs`) is the default at `/dashboard` via `QUORUM_DEFAULT_DASHBOARD=app` (Worker variable; delete it to roll back). `/dashboard/home` is the previous home page, `/dashboard/classic` the classic dashboard, `/app` a direct link. Interface frozen by the owner; changes only for confirmed defects. Details and evidence: docs/COMPLETION_LEDGER.md (latest sections) and docs/DASHBOARD_REDESIGN.md.
- Native cTrader collection (`DERIV_CTRADER_DEMO`, STEP_INDEX M5, view-only demo) is enabled and stored separately from `DERIV_PUBLIC`. It is assessed as its own quality target (`lab_runner.TARGETS`, report key `STEP_INDEX:DERIV_CTRADER_DEMO:300`); first assessment 2026-12-13 11:00Z: NOT_QUALIFIED, 143 of 1,000 qualified bars, two unexplained source gaps. Not used for research.
- Open acceptance items are tracked only in docs/COMPLETION_LEDGER.md: Premium Fusion A/B diagnostics (Dec 14), weekend reopening and report dedup (Dec 15), consolidated roadmap audit after Dec 15.
- Known operational notes: long-lived GitHub runner jobs keep the commit they started on for up to about 5 hours after a merge; the D1 daily read total was near 3.6M projected on Dec 13 (soft budget 4M) and is being re-measured on a quiet day; the hourly quality jobs re-read each stream's full history, so cost grows with stored bars.
- Trading and automated order placement remain disabled. Research is advisory and paper-only.

## 2026-12-22: VTA academy paper tests (owner request)
- New cloud paper tests on XAUUSD (BIQUOTE_AGGREGATE), ported from the owner's MTF Scalper research and the Vanguard/Top Gun Trading Academy lessons: Asia-range breakout (M15, H1 EMA 50/200 trend, stop at the range middle capped at $9 at 0.01 lot, 1.5R, flat 16:00 UTC), momentum stall (M5, 3R, close after 8 h) and HYP3RSHOT (M5, EMA 5x20 + EMA 200 + key level + break of structure, 3R, close after 4 h). Files: `cloud/vta.mjs`, `cloud/vta-runner.mjs`, `cloud/vta-schema.sql`.
- Parity: `cloud/vta.test.mjs` proves identical signals, stop distances and paper-trade exits to the Python study on a committed synthetic fixture; on the owner's Exness XAUUSDm M5 2023-2026 history (local only, `VTA_REAL_FIXTURE`, never committed) it reproduced all 139 / 346 / 333 trades (+44.4R / +32.8R / +19.5R at a $0.25 cost). The runner's 300/1,000-candle windows reproduced every full-history signal on that history with no extras.
- `cloud/vta-runner.test.mjs` feeds candles one at a time through the scheduled runner over SQLite and checks it books the same trades as a full replay. Average about 500 rows read per new M5 candle (~150k/day); the H1 trend is incremental EMA state.
- Kept apart from the observational rule tables (own tables `quorum_vta_signals`, `quorum_vta_trades`, `quorum_vta_state`); `rule-signal-isolation.test.mjs` unchanged. Owner research page shows a "VTA paper tests" section (2 extra owner-only queries; `native-access.test.mjs` count 21 -> 23).
- Strategy library (`cloud/strategies.mjs`): three VTA paper tests as WATCH plus one NO_EDGE entry listing every rejected VTA setup; home page pluralizes "ideas to watch". Playbook: `docs/MTF_SCALPER_RESEARCH_PLAYBOOK.md`.
- Paper evidence only: no orders, no promotion, costs not broker verified (Biquote aggregate, $0.25 assumed).
- To activate: apply `cloud/vta-schema.sql` in the D1 console, then deploy `dist/worker.single.mjs` (rebuilt) or `worker.mjs` with `vta.mjs` and `vta-runner.mjs` beside it.
- 2026-12-22 (later): owner asked for an own tab and a name without "VTA". New dashboard tab "MTF Scalper research" (`renderMtf` in `cloud/app.mjs`, data from owner-only `GET /api/app/mtf`, two reads, only when the tab is open). The panel was removed from the System tab and from `/api/research` (native-access count back to 21). Strategy names now say "MTF Scalper research"; playbook renamed `docs/MTF_SCALPER_RESEARCH_PLAYBOOK.md`. Internal ids stay `vta_*` (database rows already exist under them).
- 2026-12-23: owner asked for a strictly live-only record. The runner now takes a signal only if its candle closed at most 15 min (M5) / 20 min (M15) before the run (`LIVE` in `cloud/vta-runner.mjs`); no back-fill on a first run, after an outage or from a late feed; open trades are still managed on every stored candle. The one back-filled Asia trade of 2026-12-22 (09:45 UTC signal booked at 15:13 UTC) was deleted from D1 with its signal. Tab fixes: "Last signal" now read from `quorum_vta_signals`; "1 trade" / "1 win" wording.

## 2026-12-23 — US30 overnight hold paper test (owner-approved)
- New live-only paper test `us30_overnight` in `cloud/vta-runner.mjs`, shown as a fourth card on the MTF Scalper research tab:
  buy US30 (BIQUOTE_AGGREGATE M5) at the 15:55-16:00 New York candle close, Mon-Fri; sell at the open of the first candle at or after the
  next weekday's 09:30 New York. No stop/target, as researched; results in index points after a 3-point cost. Same tables as the gold
  tests (no schema change), same live-only rule (entry only if the 16:00 candle closed <= 15 min before the run).
- Evidence: owner-local study; figures are not stored in this repository (restricted provider data).
  Session/news research the same day (NFP/CPI/FOMC rules, ORBs, gold session drift, Gemini ideas) found no rule that passed.
- Advisory/paper only; no orders.

## 2026-12-23 — US30 stretch fade paper test (owner-approved)
- New live-only paper test `us30_stretch_fade` in `cloud/vta-runner.mjs`, shown as a fifth card on the MTF Scalper research tab.
- Rule: futures day 22:00 UTC -> 22:00 UTC. At each weekday close, z = (close - mean of the previous 20 day closes) / sample standard deviation. z >= 2 sells, z <= -2 buys; exit at the next weekday close. No stop, 3-point cost, results in index points.
- Live-only: a day is used only if the run happens within 20 minutes of that day ending. Warm-up: needs 21 completed weekday days of BiQuote US30 M5 candles (feed starts 2026-11-27), so the first possible signal is in late December 2026.
- Owner chose the 20-day window because Quorum's US30 history is too short for 100 days. Study: owner-local; figures are not stored in this repository (restricted provider data).
- No schema change. Tests: `cloud/us30-stretch.test.mjs`.
- Read-cost fix (same day): the first version's day-close query joined quorum_candles to itself and read 48.6 million rows in one manual diagnostic run. The worker was rolled back to the previous bundle within minutes. Day closes are now read once per futures day with two primary-key lookups (~2 rows) and cached in quorum_vta_state key "stretch"; a test asserts one state read per run and no JOIN.

## 2026-12-28 — Candlestick and SMC playbook (docs only)
- New `docs/CANDLESTICK_SMC_PLAYBOOK.md`: every candlestick, chart-pattern and SMC term from the owner's infographics (FVG, CHoCH,
  BOS, order blocks, liquidity, CRT, Power of 3), the multi-timeframe workflow, the owner's H1 FVG -> M5 checklist, and what the
  local backtests showed. `MTF_SCALPER_RESEARCH_PLAYBOOK.md` gains the H1 FVG pullback results. No code or schema change.

## 2026-12-28 — H1 FVG + M5 CHoCH engulfing paper test (owner-approved)
- New live-only gold paper test `vta_fvg_choch` (sixth card on the MTF Scalper research tab): H1 FVG pullback, then an M5 engulfing
  candle that breaks the last 6-candle swing (CHoCH); stop beyond the pullback and the zone, 2R, 8 h exit, one trade per FVG,
  no daily loss stop (as in the study). Logic: `fvgStep` in `cloud/vta.mjs`; runner hook in `evaluateM5`.
- Read budget: no extra candle query. It reuses the M5 window rows already read for the other M5 tests and keeps H1 hours, open
  zones and the last 7 candles in `quorum_vta_state` key "fvg" (one small state row read and written per new M5 candle).
- Checked locally against the Python study on the owner's gold history: every JS signal matched the study's time and side.
  Tests: `cloud/fvg-choch.test.mjs`. Matching Pine v6 script given to the owner for manual backtests (not stored here).

## 2027-01-01 — G1 readiness (advisory; production unchanged)
- Merged to `main`: #114 (`fa41ebdd`), #117 (`85005eeb`), #118 (`5a72bd23`). T1, T1B and T1C rehearsals complete (T1C 20/20, archive independently reviewed); ChatGPT issued the deployment-method certification. Final-1 bundle and manifest unchanged; production still on Worker version `43b343b6…`; governance migration verify-only (14 objects present, tables empty, protected counts unchanged); trading disabled; private runner inactive.
- Wrangler 4.177.0 returned Cloudflare errors 6003, 6111 and 10000 on the owner's machine. Replaced by `docs/owner-tools/preflight.mjs` (direct HTTPS API, hidden token prompt, read-only, fail-closed, sanitized evidence); diagnosis and instructions in `docs/PREFLIGHT.md`; tests in `cloud/preflight.test.mjs` (mock API, no network).
- Governance incident remains open: token `83a6db0f…` versus the repository secret `CF_API_TOKEN` is unverified (secret metadata not reachable from the assistant's session; Cloudflare token lookups returned 404 and 403 for ChatGPT). Risk assessment is in `docs/G1_GO_NO_GO_REPORT.md` section 5a.

## 2027-01-01 (later) — governance incident closed; guided cutover launcher
- The repository secret `CF_API_TOKEN` was verified (owner-authorized one-off read-only workflow, run `53148122115`) to be token `83a6db0f…efe4e`, the token of the 2026-12-29 audit events: the governance objects are attributed to the owner-operated public runner using its own secret. Incident closed as attributed and benign; evidence in `docs/evidence/governance-token-identity-2027-01-01/`. Temporary PR #120 closed unmerged; branch `tmp/token-identity-check` (file removed) awaits deletion by the owner.
- Added `docs/owner-tools/cutover.mjs` (guided launcher over the verified `snapshot.mjs` and `deploy-inherit.mjs`: pinned hashes, one token prompt, before2 comparison, dry run, typed approval, separate upload and activation, after comparison, rollback offer, evidence) with `cloud/cutover.test.mjs` (15 tests, including interrupted-run recovery) and a `--token-env` option for `preflight.mjs`. One consolidated owner procedure: `docs/CUTOVER_OWNER_PROCEDURE.md`. Production has not been changed; cutover and G2 await ChatGPT's G1 GO and the owner's written approval.


- 2027-01-02: G2 FINAL PASS (owner accepted 13:21 Manila). Supplement `docs/G2_ACCEPTANCE_SUPPLEMENT.md` and the single G3 procedure `docs/G3_ACTIVATION_PROCEDURE.md` prepared (PR pending). Private runner NOT activated; trading disabled; governance VERIFY-ONLY.
