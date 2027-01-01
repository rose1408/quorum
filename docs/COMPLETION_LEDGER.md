# Quorum AI completion ledger (single authoritative list)

Opened 2026-12-08 under the final completion directive. Updated only from evidence. Classification terms: VERIFIED COMPLETE,
IMPLEMENTED BUT NOT LIVE VERIFIED, IN PROGRESS, EXTERNALLY BLOCKED, AWAITING GENUINE OBSERVATION, FAILED. Three completion levels stay
separate: engineering completion, operational acceptance, strategy-specific demo eligibility. No strategy has any level of demo eligibility.

## Starting state audited 2026-12-08 01:20-01:35 UTC
- Repository: `main` at `3d33a96` (PR #13). PRs #1 to #13 all merged; no open PRs. CI green on every recent commit (Quorum tests, cloud unit
  tests, narrow security checks).
- Worker `7b312d29-a81f-4803-a5ae-871688d6d13a` deployed 100% (deployment `eeda0731`), rollback `766bd69f`. Health ONLINE, `orders: DISABLED`,
  `research: ADVISORY_ONLY`, unauthenticated requests redirect to Access.
- Runner: `RUNNING`, heartbeat age 105 s, 345 jobs DONE and none failed or dead. Lab holds 0 uploads, 0 strategies, 0 imported datasets, 0
  experiments, 0 paper watches, empty notification outbox. Quality verdicts: three datasets NOT_QUALIFIED.
- Collectors: BIQUOTE XAUUSD M5/M15, US30 M5, BTCUSD M5 ONLINE and fresh. Deriv XAUUSD/US30 off since 2026-12-02 (HTTP 429). Step Index
  paused for research. USTEC and DE30 retired (last bars 2026-12-04).
- Actions: lab runner and Step Index collector run in a restart chain (a queued run waits behind the active one by design); calendar collector
  succeeds on schedule. GitHub Actions usage and billing endpoints are blocked from this environment, so Actions minutes/storage usage is
  UNVERIFIED (the repository is public, which normally means unmetered standard-runner minutes; confirm in the GitHub UI).
- Cloudflare D1 connector: working.

## Items

### Batch A: reliability and operational acceptance
| Item | Status | Evidence / blocker |
|---|---|---|
| Worker health, D1 connectivity, Access authentication, trading disabled | VERIFIED COMPLETE (snapshot 2026-12-08) | health JSON, opaque redirect for unauthenticated, `orders: DISABLED` |
| Collector freshness | VERIFIED COMPLETE (snapshot) | `quorum_collectors` last_success within seconds |
| Runner availability, restart chain | VERIFIED COMPLETE (snapshot) | heartbeat, jobs DONE |
| Leases, fencing, idempotency, retry limits, dead letter, provider cooldowns | IMPLEMENTED BUT NOT LIVE VERIFIED | unit tests (gap-repair 19 tests, lab/outbox tests); no failure injected in production |
| Historical repair, Dec 8 daily break | AWAITING GENUINE OBSERVATION | check scheduled 23:30 UTC |
| Historical repair, weekend closure; Friday-close calendar | AWAITING GENUINE OBSERVATION | Dec 11 22:00 UTC; check Dec 12 00:30 UTC |
| Repair under outage, rate limit, restart, stream-count change | IMPLEMENTED BUT NOT LIVE VERIFIED | covered by tests only |
| Historical maintenance cannot starve collection | IMPLEMENTED BUT NOT LIVE VERIFIED | guard requires fresh collectors, runs only at minute 7 |
| Calendar NY17-v1: daily breaks and Sunday reopen | VERIFIED COMPLETE (observed Dec 1-3, 7) | ledger Stage 14 |
| Calendar: Friday close | AWAITING GENUINE OBSERVATION | Dec 11 |
| Rollback readiness | VERIFIED COMPLETE | rollback `766bd69f`, bookmark recorded |

### Batch B: quota
| Item | Status | Evidence / blocker |
|---|---|---|
| Reconcile counters with Cloudflare analytics (weekend, one trading day) | VERIFIED COMPLETE for Dec 5-7 | tracked 65% of analytics on Dec 7 |
| Full trading-day consumption, Dec 8 | AWAITING GENUINE OBSERVATION | reconciliation scheduled Dec 9 00:30 UTC |
| Baseline at or under about 2M reads/day | IN PROGRESS | Dec 7 trading day 2.59M; no change shipped yet that would reduce it |
| Query profiling, indexes, bounded scans, budget-aware scheduling, quota protection | IMPLEMENTED BUT NOT LIVE VERIFIED (profiling live) | profiler flushes top 12 statements; budget level NORMAL |
| Recovery after quota exhaustion | IMPLEMENTED BUT NOT LIVE VERIFIED | not exercised |
| GitHub Actions limits and usage | EXTERNALLY BLOCKED (observation) | API blocked from this environment; owner to read Settings, Billing |

### Batch C: historical data
| Item | Status | Evidence / blocker |
|---|---|---|
| Source assessment | IN PROGRESS | docs/HISTORICAL_DATA_SOURCES.md; Exness ticks, Coinbase, Binance verified by retrieval; Dukascopy, Deriv history, cTrader unverified |
| Select datasets per market | IN PROGRESS | recommendation recorded; terms review needed (owner) |
| Tick-to-candle adapter for Exness | IMPLEMENTED BUT NOT LIVE VERIFIED | `quorum/exness_ticks.py`, 17 tests: streaming ZIP, UTC ms, bid/ask kept, explicit bid/ask/mid, spread stats, duplicate/bad-tick counters, hashes, resumable; no real archive month imported yet (terms review pending) |
| Coinbase BTC-USD / Binance BTCUSDT adapters | IMPLEMENTED BUT NOT LIVE VERIFIED | `quorum/crypto_candles.py`, 6 tests: USD and USDT kept separate, bounded request plans, forming bars dropped |
| Owner MT5 exports in uploads (XAUUSD M5/M15, US30 M5, BTCUSD M5; 200k rows each, ending 2026-11-27 to 2026-12-03) | IMPLEMENTED BUT NOT LIVE VERIFIED | genuine files, provider/feed not stated in the files; not imported or qualified yet |
| Biquote gaps | EXTERNALLY BLOCKED | provider has no data; defects remain recorded |

### Batch D: qualification
| Item | Status | Evidence / blocker |
|---|---|---|
| Gap, duplicate, OHLC, order, staleness detection; provider-specific calendar; defects preserved | VERIFIED COMPLETE (live qualification verdicts, unit tests) | NOT_QUALIFIED verdicts in production |
| Unqualified data cannot enter qualified rounds, paper, promotion, alerts | IMPLEMENTED BUT NOT LIVE VERIFIED | tests; no dataset has reached the gate in production |
| Observational signals labelled | VERIFIED COMPLETE | `OBSERVATIONAL_UNQUALIFIED` in `/api/home`; notice on `/dashboard/classic` |
| Nov 27 early closures | EXTERNALLY BLOCKED | needs provider-specific authoritative evidence; left unexplained |

### Batch E to G: Strategy Evolution Lab and methodology
| Item | Status | Evidence / blocker |
|---|---|---|
| Upload, immutability, Pine v5 interpreter (arrays, loops, persistent variables, request.security, multi-timeframe) | IMPLEMENTED BUT NOT LIVE VERIFIED | tests; zero uploads in production |
| Website upload of candle files and TradingView trade lists (chunked, hashed, budgeted, resumable) | DEPLOYED, ROUTES VERIFIED LIVE; no genuine file uploaded yet | PR #17 merged at 3c38ce4; additive D1 tables applied (bookmark before: 00000049-00000be0-0000513b-4a3b962332b57793180188b3d9938c1a); Worker version 68a5a9cb, deployment 9a430748 (previous deployment eeda0731 is the rollback). Live: unauthenticated requests redirect to Access, `/api/lab/files` returns an empty list, the page has the upload panel, tick upload is refused with TICKS_NOT_UPLOADABLE, orders DISABLED, runner RUNNING. Runner picks up `IMPORT_FILE` on its next start from main. A real end-to-end upload needs an owner file |
| Fixture-only end-to-end acceptance | IMPLEMENTED BUT NOT LIVE VERIFIED | `tests/test_fixture_e2e.py`: upload -> Pine -> import -> qualification -> baseline -> challengers -> validation -> paper start; isolated, no outbox rows; failure paths covered |
| Pine v6 / Premium Fusion v1.05 interpretation | IMPLEMENTED BUT NOT LIVE VERIFIED (merged, PR #15) | original source runs unmodified on owner MT5 XAUUSD M15 (532 fragments); TradingView-compatible indicator seeding; partial exits need an owner-supplied `qty_step`; NO TradingView parity claim |
| Constructs needed by Premium Fusion v1.05 | IN PROGRESS | see PREMIUM_FUSION_V105_GAP.md |
| Baseline, weakness analysis, optimisation, bounded logic mutations, champion-challenger | IMPLEMENTED BUT NOT LIVE VERIFIED | tests; no production run |
| Holdout one-use, multiple-testing control, split discipline | IMPLEMENTED BUT NOT LIVE VERIFIED | tests |
| Strategy research on genuine data | EXTERNALLY BLOCKED | needs a supported strategy plus qualified data |

### Batch F: original strategies
| Item | Status | Evidence / blocker |
|---|---|---|
| Premium Fusion v1.05 source | VERIFIED COMPLETE (located) | `b3804623-attachment.txt` in the owner uploads, 34,845 bytes, SHA-256 `7c33930f3979a724318ea0b58be2db55e72b860d4495b2cd5e461adba540fe93`, Pine v6, XAUUSD M15 with H1 confirmation |
| Matching TradingView trade list and chart candles | EXTERNALLY BLOCKED | file named `...Exness_Pro_Research_DERIV_XAUUSD_2026-12-02(1).csv` is not among the uploads |
| TradingView parity | EXTERNALLY BLOCKED | needs the trade list and chart candles |
| US30 Monday dip, all day long | IMPLEMENTED BUT NOT LIVE VERIFIED as research; observational only | fixtures in `tests/fixtures`; signals unqualified |
| BTCUSD strategy | EXTERNALLY BLOCKED | no owner-approved BTCUSD strategy exists; none invented |

### Batch H, I: autonomous operation and paper engine
| Item | Status |
|---|---|
| Continuous collection and scheduling | VERIFIED COMPLETE (snapshot) |
| Autonomous research cycle on genuine data | EXTERNALLY BLOCKED (no qualified dataset and no supported strategy) |
| Interrupted-job and lease recovery | IMPLEMENTED BUT NOT LIVE VERIFIED |
| Paper engine: immutability, closed bars, no retroactive trades, replay, append-only, suspension on bad data | IMPLEMENTED BUT NOT LIVE VERIFIED (0 watches in production) |
| Prospective evidence | AWAITING GENUINE OBSERVATION (cannot start without a qualified candidate) |

### Batch J: notifications
| Item | Status | Evidence / blocker |
|---|---|---|
| Outbox, dedupe, retries, auth, replay protection | IMPLEMENTED BUT NOT LIVE VERIFIED | tests; no item ever delivered |
| Service token | EXTERNALLY BLOCKED | owner creates it (docs/NOTIFICATION_SETUP.md) |
| Automation platform compatibility | IN PROGRESS | cloud tasks support header secrets; the two named tasks are not visible from this account |
| Actual delivery | EXTERNALLY BLOCKED | |

### Batch K to M: dashboard, security, end-to-end
| Item | Status |
|---|---|
| Dashboard accuracy vs persisted state | IN PROGRESS (home and classic spot-checked; full page-by-page audit not done) |
| Security audit | IN PROGRESS (earlier SECURITY_REVIEW.md; no new full pass today) |
| End-to-end acceptance on fixtures | NOT STARTED in production (to be labelled fixture-only) |
| End-to-end on genuine data | EXTERNALLY BLOCKED |

## Update 2026-12-08 13:00-14:00 Manila (PRs #19, #20)
Three completion levels stay separate. Nothing here is a profitability, parity or demo-eligibility claim.

| Item | Status | Evidence / blocker |
|---|---|---|
| ta.ema seeded from the first source value; ta.rma/rsi/atr SMA-seeded with na handling | VERIFIED COMPLETE (engineering) | PR #19, reference-vector tests; follows the Pine reference rules, NOT compared with a genuine TradingView export |
| Partial exits are weighted fragments of one position in metrics, regimes, paper testing | VERIFIED COMPLETE (engineering) | PR #19, tests/test_partial_accounting.py |
| Premium Fusion v1.05 uploaded to production | VERIFIED COMPLETE (upload) | SHA-256 7c33930f... matched in the page before upload; upload `bd2f082b...` accepted 201, status PENDING_VALIDATION; original preserved, not committed |
| Premium Fusion validated and researched | EXTERNALLY BLOCKED | needs a qualified XAUUSD dataset with provider identity, timezone and instrument metadata (see OWNER_DATASET_INVENTORY.md) |
| Owner candle files inspected | VERIFIED COMPLETE (inspection) | docs/OWNER_DATASET_INVENTORY.md; none can be qualified: provider and timezone not recorded |
| Provider session calendars | IMPLEMENTED (PR #20) | evidence-gated registry, exact provider matching, Biquote never applied elsewhere; no Exness calendar because no primary schedule could be retrieved |
| Exness tick-archive route | IMPLEMENTED BUT NOT LIVE VERIFIED (PR #20) | manual workflow, typed terms confirmation, bounded months/size, ZIPs deleted, provenance and resources recorded; tested on synthetic archives only; no real archive downloaded |
| Qualified genuine datasets | EXTERNALLY BLOCKED | even a clean Exness import stays NOT_QUALIFIED until an Exness session calendar or per-gap evidence exists |
| Baseline research, challengers, paper-testing start | EXTERNALLY BLOCKED | no qualified dataset |
| US30 weekly dip / all day long entering the Lab | AWAITING GENUINE OBSERVATION | enter when a dataset qualifies; nothing forced |
| Notifications | EXTERNALLY BLOCKED | the automations are ChatGPT tasks; they cannot hold an Access service token (docs/NOTIFICATION_SETUP.md); owner picks a private channel |
| D1 daily row-read quota | **INCIDENT** | at ~05:18 UTC Dec 8 D1 refused reads (free-tier daily limit); resets 00:00 UTC Dec 9; scheduled checks that need D1 move to after reset; cause not yet attributed (needs D1 analytics after reset) |
| Scheduled operational checks | PENDING | Dec 8 23:30Z check cannot read D1; Dec 9 00:30Z, Dec 10 02:00Z, Dec 12 00:30Z unchanged |

Owner actions added: (a) provider, server, timezone offset, bid/last and spread unit for each MT5 export, plus mintick/pointvalue/qty step; (b) the
Exness session schedule from the platform's symbol specification, or confirmation of it; (c) review the Exness archive terms and then dispatch
`tick-import.yml` with the typed confirmation; (d) choose a private notification channel.

## Next engineering actions, in order
1. Premium Fusion v1.05: build the missing Pine v6 support only for the constructs the strategy uses, each tested, anything else failing
   explicitly (gap list in docs/PREMIUM_FUSION_V105_GAP.md). Needs a code PR under the standing authorization and the full release gates.
2. Exness tick-to-candle adapter (recorded rule, separate provider label), then import and qualify datasets.
3. Fixture-only end-to-end acceptance, clearly labelled.
4. Reconcile D1 for Dec 8 and observe the scheduled closures.

## Consolidated owner-action report
1. Premium Fusion trade list and candles. Needed to establish parity. Export the Strategy Tester "List of trades" and the chart's candles
   for the same chart and window, note the chart timezone, send them as attachments. Verify: the validation script prints a parity status.
   Other work continues without it.
2. Cloudflare Access service token. Needed so the two automations can read the outbox and report. Follow docs/NOTIFICATION_SETUP.md; never paste the
   secret in chat. Verify with its five checks. Other work continues.
3. Tell me whether each notification task is Remote or Local. Needed to choose the secret mechanism. Continues without it.
4. Terms review and permission to store Exness, Dukascopy, Binance and Coinbase data. Other work continues with the owner's own MT5 exports.
5. State which feed produced the MT5 exports (broker, server, symbol). Needed to label the provider; without it the datasets stay unlabelled.
6. GitHub Actions usage figures from Settings, Billing. Needed because the API is blocked here.

## Update 2026-12-08 15:00-16:30 Manila (D1 quota day; no D1 queries issued after the error)
| Item | State | Evidence |
|---|---|---|
| Runner quota/transient backoff, heartbeat throttle, drain mode | Engineering done (tests), not yet running in production | tests/test_lab_runner.py; workflow change merges with this PR |
| qualify() reads genuine imported datasets without bypassing assess() | Engineering done (tests) | tests/test_lab_runner.py BackoffAndDatasets |
| Upload timeframe (M1/M5/M15) in Worker | Coded and tested; **Worker deploy pending** (needs D1 for the Time Travel bookmark gate) | cloud/lab.test.mjs |
| Private email delivery via GitHub secrets | Implemented, **disabled until owner adds secrets; delivery unverified** | docs/EMAIL_NOTIFICATIONS.md, tests/test_notify_email.py |
| +1,000 queries/h from 01:00 UTC Dec 8 | **Not attributed**; post-reset bounded reconciliation required | docs/D1_RESOURCE_AND_RUNNER.md |
| Exness documentation | Recorded; no calendar registered; archive terms unstated | docs/EXNESS_DOCUMENTATION_FINDINGS.md |
| Owner MT5 metadata instructions | Written | docs/OWNER_MT5_METADATA.md |
Engineering completion is NOT declared: D1 is unreadable until 00:00 UTC Dec 9, production verification, the Worker deploy and the first genuine research all remain.

## Release 2026-12-08 ~17:30 Manila: Email Notifications section (Worker)
| Item | Evidence |
|---|---|
| Before release | Send test notification existed in production only inside the upload row; no Email Notifications section |
| Recovery point | D1 Time Travel bookmark 0000004b-0000012c-0000513b-1f6e5db74984e33db55609a4cc661de5 (no schema change in this release) |
| First deploy | version c2cebb8a / deployment 2f867d74 from PR #22: page script quoting error found on live check; ROLLED BACK to 68a5a9cb (deployment 032df0ba). Lesson: tests now parse and render the embedded page script |
| Final deploy | PR #23 merge da4152f; bundle sha256 4f16b4704f5f... (323,137 bytes) verified equal to main; version a0ab796c / deployment c29ebb12; 4 bindings preserved |
| Live check | Section renders; button inside it; status shows UNKNOWN until the runner reports (D1 quota still exhausted, so overview reads return empty and the runner line shows NEVER_STARTED until reset) |
| Not verified | An actual test email: secrets not yet set, D1 writes blocked until 00:00 UTC Dec 9. Rollback target for this version: 68a5a9cb |

## Update 2026-12-09 (12:00-14:00 Manila)
| Item | State | Evidence |
|---|---|---|
| Runner stale heartbeat | Root cause found and fixed | Scheduled drain mode (PR #21) depended on GitHub cron; no run 00:32-04:06 UTC; finished run left STOPPED heartbeat that the dashboard treats as unhealthy. PR #26 restores a self-restarting runner (10-minute idle checks, quota and error backoff). Verified live: RUNNING, heartbeat under 10 min |
| Test notification | SMTP-accepted, mailbox receipt unconfirmed | Outbox row TEST_NOTIFICATION created 03:55 UTC, DELIVERED 04:06 UTC, attempts 1, no error. Only the owner can confirm it arrived. No duplicate test created |
| +1,000 queries/h step (Dec 8 01:00 UTC) | Attributed (supported by evidence) | No-runner baseline on Dec 9: 1,755-1,901 queries and 57-66k rows/h; Dec 8: 2,995-3,315 and 139-192k; `worker-http` reads 0 (Dec 6-7), 279,718 (Dec 8), 10,389 (Dec 9). Cause: open dashboards refreshing the 13-query overview every 60 s. Fix PR #26: 5-min polling, paused when hidden, 60 s Worker memo. Worker version c372f17d / deployment 148a147d; bookmark 0000005b-000007a4-0000513c-0d673baee74d20e6bad99ee8e3d9d8f8 |
| Upload timeframe selector | Deployed | PR #27, version 447d798e / deployment 7b297000; options M5, M15, M1; rollback c372f17d |
| Collector recovery after quota | Verified | XAUUSD and BTCUSD M5 candles complete (12 per hour) for Dec 8 03:00-23:59 UTC; the only gap is XAUUSD 22:00 UTC (daily break); nothing invented |
| Premium Fusion intended binding | Open (owner action) | Registered XAUUSD/BIQUOTE_AGGREGATE/M5 (artifact 6f5a1eeb...). Intended M15: re-upload the same file with the new selector set to M15 (new artifact id because the timeframe is part of identity). tick size, tick value and point value still missing |
| Dataset qualification | Not met | Latest quality bucket: qualified bars XAUUSD 612, US30 82, BTCUSD 849 (minimum 1,000 for a research round). No M15 quality row yet. Owner CSV datasets stay unqualified (no provenance) |
| Baseline research, challengers, paper testing | Not started: prerequisites unmet | Waiting on qualified bars (BTCUSD and XAUUSD M5 may reach 1,000 within about 1-2 days of clean data) and on owner metadata for Premium Fusion |
| Discovery alerts and daily report | Policy verified by tests, delivery unverified | Alerts need an evidence reference, dedupe and cooldown (6 h discovery, 24 h demo review); tests are labelled TEST. The daily report is a read endpoint for the ChatGPT automation; the email path does not send it |
Engineering completion is not declared: weekend-closure and Friday-close checks, qualified-data research, and the owner items remain.

## Update 2026-12-09 (15:00-17:00 Manila): owner approvals and scope adjustment
| Item | State | Evidence |
|---|---|---|
| Gmail delivery | VERIFIED COMPLETE (owner-confirmed) | Owner confirmed the TEST notification arrived in the Gmail inbox. SMTP acceptance 04:06 UTC, attempts 1, no error. |
| Daily research report email | Implemented, tested; first live send pending runner restart | New outbox kind DAILY_RESEARCH_REPORT (`quorum/daily_report.py`), queued once per date by the hourly ALERT_CHECK on or after 00:00 UTC (08:00 PHT), dedupe key = date. Sent even when nothing qualifies; unreadable facts show as unavailable. Tests: `tests/test_daily_report.py`. ChatGPT automations untouched. Live delivery is not claimed until the first row is DELIVERED. |
| Premium Fusion M15 derivation | Verified on real data | 712 of 712 complete M5-built M15 bars identical to the provider's native M15 (OHLC), 0 misaligned, 5 incomplete buckets not built or filled (docs/PREMIUM_FUSION_M15.md). Original M5 registration and source hash untouched. |
| Premium Fusion M15 research | Blocked on data and owner inputs | M15 stream not yet qualified (819 stored bars with gaps); owner must register the M15 artifact with the selector; tick size/value/point value not stored; Exness MT5 session table not reconciled with the BiQuote calendar. |
| Step Index reactivation | Collection verified; research gated | STEP_INDEX/DERIV_PUBLIC M5 ONLINE, 3,792 contiguous bars, failure_count 0; 429s were the Worker poller, not the GitHub collector; exponential rate-limit backoff (5-60 min) added and tested; now quality-assessed by the runner (M5 hourly, derived M15 every 6 h). Research and paper testing wait on `EXECUTION_COST_UNVERIFIED` and on an owner-uploaded Step Index strategy (docs/STEP_INDEX_REACTIVATION.md). |
| Research readiness | Verified by tests | BTCUSD with a strategy and 1,000 clean bars enters a research round; 999 does not; unqualified XAUUSD data is blocked with no ledger entries; the 1,000 minimum is unchanged and not treated as proof of reliability. Live qualified bars at ~07:00 UTC: BTCUSD 886, XAUUSD 649, US30 119 (none above 1,000); no BTCUSD or US30 strategy is registered. |
| Dashboard cache safety | Verified | Authorization runs before the memo is consulted; a new test shows an unauthenticated caller and the automation token both get 403 while the owner is served from the memo; the memo holds no secrets and is per Worker isolate. |
| Runner restart cycles | NOT yet verifiable | Only one interval-mode run exists (run 61, started 04:11 UTC, loop ~290 min); at least two more restart cycles are needed. Not claimed. |
| Idle query reduction | Not claimed | No tenfold figure is asserted. Measured earlier: runner idle share small; Dec 9 no-runner baseline 1,755-1,901 queries/h versus 2,995-3,315 on Dec 8. A before/after of the 600-second idle interval needs a full day with the new code. |
| D1 reconciliation, full day | Measured; ~26% of platform reads are not in Quorum's own counter | Cloudflare analytics for this database versus Quorum's `quorum_read_budget` (rows read): Dec 8 (complete UTC day) platform 775,598 vs recorded 573,859 = 74.0% (gap 201,739); Dec 9 so far platform 814,405 vs recorded 604,633 = 74.2%; Dec 7 platform 2,592,346 vs recorded 1,681,961 = 64.9%. Platform queries: Dec 8 17,508 read / 5,436 write; Dec 9 so far 16,425 / 7,442. The gap is not attributed (candidates: statements the counters do not meter such as budget/heartbeat/control writes and reads, the Worker's other paths, and manual MCP/console queries made during investigation); it is reported, not explained away. Quorum's counter therefore under-reports and must not be used as proof of staying under the shared 5M/day allowance. |
| Friday-close / weekend checks | Pending observation | One winter Friday observed (Dec 4): last M5 bar 21:50, so the 21:45 M15 bucket was incomplete. The next Friday close and weekend open are Dec 11-13; existing reminders stay. Calendar acceptance is not claimed. |
Engineering completion is not declared: runner restart cycles, a full-day reconciliation, the first live daily report, the Friday-close observations, qualified-data research and the owner items remain.


## Dec 9 evening: Step Index cTrader specification

| Item | Level | State |
|---|---|---|
| Owner screenshot evidence recorded (append-only) | Engineering | Done, see STEP_INDEX_CTRADER_SPEC.md |
| Provisional 1-pip cost via `cost:STEP_INDEX` | Engineering | Done, not marked verified |
| Bounded original discovery with holdout, null and multiple-testing control | Engineering | Done, first real round awaits 1,000 qualified bars |
| Account specs, volume step, swap basis/timezone, spread distribution, feed identity, margin figure | Operational | UNVERIFIED, owner input needed |
| Supervised demo eligibility for Step Index | Strategy | Not granted |
| cTrader C# export | Engineering | Not generated |

## Dec 9 late afternoon: workstreams A-F

| Item | Level | State |
|---|---|---|
| A. Step Index qualification | Engineering | 3,809 contiguous, grid-aligned, clean M5 bars in D1. No quality report row yet because the runner has not run the new code. Qualification result is pending, not assumed. |
| B. Discovery on four markets | Engineering | Scheduled daily. No real round has run because no market has 1,000 qualified bars except possibly Step Index (pending qualification). |
| C. Execution model | Engineering | Done. Volume step, swap basis/timezone, account specs, spread distribution, feed identity remain owner-verification items. |
| D. cTrader C# export | Engineering | cBot generator done, UNCOMPILED_UNVERIFIED. Needs compile and parity check on a machine with cTrader. |
| E. CI / release | Engineering | PR checks green; production runner activation pending the queued run. |
| F. Operational acceptance | Operational | Open: first live daily report, restart cycles, Friday-close checks. |

## Dec 9 ~09:15Z: production evidence (runner 48267258529, merge of PR #32)

- Step Index M5 qualified: 3,816 bars, 0 gaps, reason ALL_GAPS_EXPLAINED (no calendar; none needed). A is closed.
- First genuine Step Index discovery round: 20 candidates tested, 7 passed training screening, champion REJECTED on the holdout (net not positive; fails 2-pip spread and slippage; random-entry p = 0.80 against alpha 0.05). Nothing promoted. This is a real negative result, not a failure of the system.
- XAUUSD 673, US30 142, BTCUSD 909 qualified bars: DATA_NOT_QUALIFIED/below 1,000. Discovery correctly did not run.
- First live DAILY_RESEARCH_REPORT outbox row: DELIVERED (attempt 1). Owner receipt still to be confirmed.
- Operational acceptance remains open: multiple restart cycles, full-day idle measurement with the new code, Friday-close and weekend checks (Dec 11-13).

## Dec 9 evening: final release acceptance continuation

| Item | Level | State |
|---|---|---|
| First end-to-end daily research report delivery | Operational | **VERIFIED COMPLETE** (outbox DELIVERED attempt 1 at 09:07Z; owner confirmed Gmail receipt on Dec 9) |
| Recurring daily delivery at 08:00 PHT, dedupe, retry, restart recovery | Engineering | Tested; second live delivery (Dec 10) not yet observed |
| CI inventory (six vs five checks) | Engineering | Explained (path-filtered cloud tests); filter removed, see FINAL_RELEASE_ACCEPTANCE.md. GitHub branch protection is not enabled (owner setting) |
| Spent-holdout rule, stop-aware null, null limitations | Engineering | Done and tested; first Step Index rejected result preserved |
| Execution gates in exports and notifications | Engineering | Done and tested |
| cTrader compile/parity package | Engineering | Prepared; C# compatibility UNVERIFIED until it passes in cTrader |
| Production restart cycles | Operational | 4 runs in 24 h, no duplicates, no stuck jobs, fence never exceeded 1; crash recovery not observed |
| Full-day D1 reconciliation, Dec 11-13 Friday-close and weekend, Premium Fusion M15 | Operational | Open |

## Dec 9 evening (2): consolidated acceptance evidence

| Item | Level | State and evidence |
|---|---|---|
| Dec 10 scheduled-task timezone | Operational | Verified correct: 2026-12-10T01:30:00Z = 09:30 PHT ("PST" is Philippine Standard Time) |
| Branch protection | Engineering | Available (public repo, admin). Config and test prepared; applying was refused by the sandbox proxy; owner step |
| Crash/fencing for discovery | Engineering | Isolated tests added; one real orphaning defect found and fixed |
| cTrader parity ZIP | Engineering | Delivered; compile/parity UNVERIFIED |
| Spent holdout and Step Index rejected result | Strategy | Preserved; next look needs 200 fresh bars |
| Second live daily report, full-day D1 reconciliation (UTC Dec 9), Dec 11-14 Friday-close/weekend/reopening | Operational | Open: need genuine time to pass; scheduled |
| Step Index execution verification, Premium Fusion M15 and metadata | Strategy/Operational | Open external owner blockers |

## Dec 9 night: cTrader owner confirmation and CSV parity route
| Item | Level | Status |
|---|---|---|
| Five QuorumParity cBots compile in Deriv cTrader | Operational | OWNER-CONFIRMED (Dec 9, 19:44 Manila), ExecuteOrders=False |
| QuorumBarDump cBot compile | Operational | Not yet compiled |
| Step Index server backtest | Operational | Fails on broker history (not a Quorum defect) |
| CSV carrier data package with genuine bars and reference signals | Engineering | Delivered; see docs/CTRADER_CSV_PARITY.md |
| Carrier bar check (cTrader-built bars equal input) | Operational | PENDING |
| Signal parity | Operational | PENDING |
| Broker-feed identity | Operational | UNVERIFIED |

## Dec 10: D1 read-gap diagnostic (bounded, evidence only; no code changed)
- Dec 9 platform 2,359,769 vs counters 1,809,629 (gap 550,140). `quorum_query_profile` for Dec 9 attributes the Worker's metered reads to designed candle-window loads: rule-runner history reads (`ORDER BY epoch DESC LIMIT ?`, 382 calls, 446,565 rows: the XAU fusion M15 and Step Q M5 windows of 1,500 bars on each new bar), the hourly live-profile refresh (120 calls, 172,496 rows), and the V12 supervisor window (685 calls, 93,160 rows). Together about 712k of the 947,939 worker-scheduled rows. Remaining top statements are small per-call lookups.
- No redundant or repeated read defect was found in those paths, so no query change was made. Shrinking the 1,500-bar windows would change indicator warm-up and is not justified by this evidence.
- The counters by design exclude dashboard, MCP and wrangler queries (`BUDGET_COVERAGE`), and the platform also counts index and write-side rows; the writes gap (32,034 vs 14,796) shows the same pattern. The part of the 550,140 gap caused by my own MCP/console investigation queries on Dec 9 cannot be separated from the rest after the fact. The gap therefore stays UNEXPLAINED; platform analytics, not the counter, is the authority.
- Savings: none claimed. Verification route for any later change: Cloudflare `d1AnalyticsAdaptiveGroups` hourly rows read for this database id, compared on a day with no investigation traffic (Dec 10 or later).

## Dec 10: three completion levels (separate)
1. Engineering completion: NOT declared. Open: cTrader harness and BarDump unverified in a real build; read-gap unexplained; branch protection not applied.
2. Full operational acceptance: NOT declared. Open: mailbox receipt of the Dec 10 report, runner restart cycles and crash recovery observed in production, Friday-close/weekend observations Dec 11-14, cTrader parity, owner verifications.
3. Strategy supervised-demo eligibility: NONE. No strategy has passed the research gates; BTCUSD and Step Index first results are accepted negative results; XAUUSD and US30 not yet qualified.

## Dec 10: D1 reconciliation for the complete UTC day 2026-12-09 (measured 02:00Z Dec 10)
Cloudflare GraphQL `d1AnalyticsAdaptiveGroups` (00:00Z to 24:00Z) versus Quorum's `quorum_read_budget`. Read-only; no other database was touched beyond reading analytics.
| Measure | Platform | Quorum counter | Gap |
|---|---|---|---|
| quorum-ai-research-db rows read | 2,359,769 | 1,809,629 (github-deriv 91,235; github-lab-runner 607,984; github-news 120; worker-http 162,351; worker-scheduled 947,939) | 550,140 (counter = 76.7% of platform) |
| quorum-ai-research-db rows written | 32,034 | 14,796 | 17,238 |
| Platform queries | 49,603 read / 23,665 write | not counted | n/a |
| Other two databases (read-only analytics) | 163,760 and 5,584 rows read | n/a | n/a |
- **Shared account allowance:** account-wide rows read 2,529,113 (50.6% of 5M); rows written 32,110. No quota exhaustion is shown: every counter kept updating through 23:59Z and all runner jobs in the window finished DONE. The platform figure, not Quorum's counter, is the one to use against the allowance.
- **Gap:** reported, not explained. Earlier days were 64.9% (Dec 7) and 74.0% (Dec 8) covered; Dec 9 is 76.7%. Unmetered paths and manual MCP/console queries made during investigation remain candidates, unproven.
- **Idle comparison:** hourly read queries on Dec 9 were 1,755-1,901 at 01-03Z (the earlier no-runner baseline, rows 57-66k/h) and 1,742-2,018 at 18-23Z with the 10-minute-idle runner active (rows 80-97k/h). Idle query counts did NOT fall measurably; no reduction is claimed. A clean before/after still needs a full day with the new code and no investigation traffic (Dec 10 is the first candidate).

## Dec 10: C# signal-only logic parity
| Item | Level | Status |
|---|---|---|
| QuorumSignalHarness compile | Operational | OWNER-CONFIRMED |
| C# signal-only logic parity, 5 candidates, 993 genuine bars | Operational | VERIFIED (owner-reported 859/859, mismatch 0.0) |
| Native cTrader indicator parity | Operational | PENDING |
| Candle reconstruction (BarDump + compare_bars.py) | Operational | PENDING (BarDump not yet compiled) |
| Broker-feed identity | Operational | UNVERIFIED |
| Profitability / supervised-demo eligibility | Strategy | NOT ESTABLISHED / NOT ELIGIBLE |

## Dec 10: candle reconstruction, first owner run
| Item | Level | Status |
|---|---|---|
| QuorumBarDump v1 run in cTrader on the carrier CSV | Operational | OWNER-CONFIRMED |
| Candle reconstruction, first run | Operational | PARTIAL: 992/993 exact, offset 0, last bar (2026-12-09T10:40Z) not logged (end-of-data behaviour; evidence preserved) |
| Terminal-bar fix (genuine run-out bars, declared scope, OnStop FINAL) | Engineering | Implemented and unit-tested; not yet run in cTrader |
| Candle reconstruction, retest on the new package | Operational | PENDING |
| Native cTrader indicator parity (five cBots) | Operational | PENDING until reconstruction is IDENTICAL |

## Dec 10: native cTrader parity (scoped)
| Item | Level | Status |
|---|---|---|
| Candle reconstruction, carrier CSV (993 + 159 run-out) | Operational | VERIFIED for this dataset (owner-reported 1,152/1,152, offset 0) |
| Native signal parity, five cBots, native indicators | Operational | VERIFIED for this dataset and these parameter sets (owner-reported 859/859, mismatch 0%) |
| All five cBot compiles; ExecuteOrders=False throughout | Operational | OWNER-CONFIRMED |
| Parity evidence in the qualification workflow (append-only, scoped, cannot open execution gates) | Engineering | Implemented and tested |
| Broker-feed identity | Operational | UNVERIFIED |
| SL/TP numerical parity; execution parity | Operational | UNVERIFIED (not tested) |
| Profitability; supervised-demo eligibility | Strategy | NOT ESTABLISHED; NOT ELIGIBLE |

## Dec 10: Exness MT5 core contract (XAUUSDm, Standard) and repository controls
Profile key `XAUUSDm@Exness-MT5Real28/Standard`: a separate profile, NOT the original XAUUSD Pro research profile. Costs, swaps, spreads and historical feed identity are not assumed equal.
| Item | Level | Status |
|---|---|---|
| Core contract spec (digits 3, point/tick 0.001, tick value $0.10, contract 100, volume 0.01/200/0.01, swap long -627.4 pts, short 0, points mode) | Operational | VERIFIED for this account and symbol only (owner-run read-only script `QuorumSymbolSpec`, 2026-12-10) |
| Pip 0.01, pip $1.00/lot, point $0.10/lot, server UTC+0, rollover 21:00/22:00 UTC, triple swap Wednesday, MT5 history = Bid OHLC at bar-open server time | Operational | BROKER_SUPPORT_CONFIRMED (Exness support, via owner); not terminal-observed |
| Tick value, pip value, server=GMT sample arithmetic checks | Engineering | DERIVED_CONSISTENT; USD swap per night DERIVED_NOT_VERIFIED |
| Evidence recorded append-only (`quorum/exness_spec.py`, seeded idempotently by the runner, no gate touched) | Engineering | Implemented and tested |
| Spread distribution; commission; margin/leverage; trading sessions | Operational | UNVERIFIED |
| Identity of stored XAUUSD research candles (BIQUOTE_AGGREGATE) with this account's MT5 bars; provenance of previously uploaded files | Operational | UNVERIFIED (not assumed) |
| Premium Fusion v1.05 M15 upload | Operational | ACCEPTED in production Lab: artifact e6d315d1…b433eb324, tf 900, SHA-256 9bf23fa6…865d9; M5 registration (7c33930f…fe93) untouched. Owner to compare hash with local `sha256sum` |
| GitHub `main` branch protection | Operational | VERIFIED live: six required checks, enforce_admins, no force-push/deletion |
| Baseline, profitability, supervised-demo eligibility, automated trading | Strategy | NOT ESTABLISHED; disabled |

## Dec 10: Deriv support reply on Step Index specifications, and verification package
Evidence recorded append-only in `lab_instrument_evidence` (source: Deriv support reply relayed by the owner; refs deriv.com/trading-specifications, developers.deriv.com/llms/active-symbols.md, developers.deriv.com/llms/ticks-history.md). No row is VERIFIED; the five `REQUIRED_VERIFICATIONS` stay open and Step Index execution stays PROVISIONAL.
| Item | Level | Status |
|---|---|---|
| 0.01-lot volume increment | Operational | SUPPORT_NOT_CONFIRMED (not in published specifications); `volume_step` UNVERIFIED |
| 1:10000 leverage | Operational | TERMINAL_OBSERVED_NOT_CONFIRMED as instrument-specific |
| Margin = volume x contract size x price / leverage | Operational | SUPPORT_REPORTED; 0.1 lot at ask 7310.1 gives 0.73101 USD, DERIVED_CONSISTENT with the ticket's 0.73 (relies on the unconfirmed leverage) |
| Swap = volume x contract size x price x (rate/100) / 360 | Operational | SUPPORT_REPORTED (documented formula); about -0.2031 USD per day at 0.1 lot, ask 7310.1 is DERIVED_NOT_VERIFIED; `swap_convention_and_timezone` UNVERIFIED |
| Rollover 21:59 UTC, 20:59 UTC from 2027-03-14 | Operational | SUPPORT_REPORTED; the owner's swap time 05:59 equals 21:59 UTC only if the terminal shows UTC+8 (terminal time zone not stated): DERIVED_NOT_VERIFIED |
| 1-pip spread fixed | Operational | SUPPORT_NOT_CONFIRMED |
| Historical bid/ask spread distribution | Operational | SUPPORT_UNAVAILABLE; must be observed live; `spread_distribution` UNVERIFIED |
| Public API underlying_symbol; cTrader Open API symbol identifier; public API vs cTrader feed equivalence | Operational | UNVERIFIED |
| Read-only utilities: QuorumStepIndexSpec, QuorumSpreadMonitor, QuorumFeedExport, compare_feed.py, summarise_spread.py, beginner README, one ZIP | Engineering | Implemented and unit-tested (Python tools tested; C# UNCOMPILED_UNVERIFIED); no trading functionality, AccessRights None; no gate reads their output |
| Spec read, live spread distribution, native feed comparison | Operational | PENDING owner runs |

## Dec 10: Premium Fusion v1.05 M5 vs M15 source comparison (read-only, nothing modified)
Both stored artifacts compared inside D1 (no write): M5 `6f5a1eeb…c16b4f` (sha 7c33930f…fe93, 34,845 bytes) and M15 `e6d315d1…b433eb324` (sha 9bf23fa6…865d9, 34,293 bytes). Each upload equals its artifact text.
| Check | Result |
|---|---|
| Raw bytes | differ by exactly 552 bytes |
| Line endings | M5: 552 CRLF pairs (CR 552, LF 552). M15: 0 CR, 552 LF. Same number of lines |
| Encoding | both pure ASCII (bytes = characters), no BOM (both start `//@`), no tabs; both end with a final newline |
| Normalised (CR removed) | M5 text equals M15 text exactly (34,293 characters each) |
| Line-by-line diff | 0 differing lines after normalising line endings |
| Strategy logic | identical (the text is identical, so inputs, indicators, entries, exits, sizing and stops are identical) |
Verdict: FORMATTING-ONLY (CRLF vs LF). The timeframe is a registration attribute (300 vs 900), not part of the source. Both registrations and their hashes are preserved; the M15 registration is a legitimate separate artifact because the hash is over the raw bytes. Owner confirmed receipt of the Dec 10 daily research report: mailbox receipt CONFIRMED (two reports now owner-confirmed).

## Dec 10: Step Index live terminal evidence (demo account) and spread-monitor hardening
Recorded append-only by `quorum/step_index_terminal.py` (source: owner-run QuorumStepIndexSpec and QuorumSpreadMonitor, DEMO, Account.IsLive=False).
| Item | Level | Status |
|---|---|---|
| Terminal properties (lot size 10, units 1/1000/step 0.1, pip/tick 0.1, pip value 0.1 per unit, commission 0 UsdPerMillionUsdVolume, swap -1/-1 Percentage, stop-out 50, FullAccess) | Operational | TERMINAL_OBSERVED_LIVE |
| Lots: min 0.1, max 100, step 0.01 (units/lot size); pip value 1.00 per lot (0.10 per 0.1 lot) | Operational | DERIVED_CONSISTENT with the Dec 9 screenshot and the Quorum model (PIP 0.1, 8-pip floor 0.8, 1-pip spread cost is price-unit based) |
| Margin at 0.1 lot: terminal 0.73, formula 0.73021 (implied ask 7302.1) | Operational | consistent at 2 dp; follows the ACCOUNT leverage figure |
| Leverage 1:10000 | Operational | account-level, demo; instrument-specific/dynamic leverage NOT reported and NOT assumed |
| `volume_step` | Operational | VERIFIED (terminal, demo; support did not confirm from published specifications) |
| `account_specifications` | Operational | VERIFIED for this DEMO account only |
| `swap_convention_and_timezone` | Operational | PENDING (formula and rollover are support-reported; nothing measured) |
| `spread_distribution` | Operational | PENDING. Live smoke test: 78 s, 80 samples, all 1 pip: LIVE_SMOKE_TEST, not a distribution |
| `feed_identity` | Operational | PENDING (native feed export vs Deriv API) |
| Execution gate (all five required) | Operational | CLOSED: three of five still pending |
| QuorumSpreadMonitor 24-hour safety | Engineering | Hardened: exact histogram storage (no list, no cap, no silent truncation), change-or-60-second logging (~1,500 lines/day), `max_gap_seconds`, interim blocks every 10 minutes survive a crash; Python recompute from SPREADHIST. C# still UNCOMPILED beyond the owner's first run of the previous version |

## CONSOLIDATED COMPLETION LEDGER: Thu 2026-12-10 (about 17:30 Manila / 09:30 UTC)
Three levels are kept separate. Every row cites evidence; nothing is declared complete without it. Automated trading, demo-order placement and real trading are disabled everywhere.

### Level 1: Engineering (code, tests, CI, repository)
| Item | Status | Evidence |
|---|---|---|
| Test suites | PASS | 588 Python (1 skipped), 264 Node, before the final PR of this day |
| Required CI on `main` | PASS and ENFORCED | six checks required; `enforce_admins` true; no force-push or deletion (branch protection read live) |
| cTrader parity tooling (CSV route, harness, BarDump, compare tools) | COMPLETE | PRs #36 to #42 |
| Append-only evidence for Exness XAUUSDm Standard, Deriv support, Step Index terminal and public docs | COMPLETE | PRs #43 to #46; no row of support or public-doc evidence is VERIFIED |
| Verification utilities (spec, spread monitor, native feed export, compare_feed.py, summarise_spread.py) | COMPLETE as code | C# UNCOMPILED by Quorum; QuorumStepIndexSpec and an earlier QuorumSpreadMonitor ran for the owner; QuorumFeedExport was run by the owner (evidence not yet seen by Quorum) |
| Spread monitor 24-hour safety (exact histogram, no truncation) | COMPLETE | tests including a simulated 86,400-sample day; updated cBot not yet run by the owner |

### Level 2: Operational (production behaviour and owner-side observation)
| Item | Status | Evidence |
|---|---|---|
| Daily research report | CONFIRMED twice | Dec 9 and Dec 10 reports delivered (attempts 1, one per day) and both owner-confirmed |
| Jobs in the last 24 h | all DONE | AGGREGATION_CHECK 2, ALERT_CHECK 23, DATA_QUALITY 119, DISCOVERY_ROUND 4, RESEARCH_ROUND 2, VALIDATE_UPLOAD 1 |
| Collection (M5 unless stated) | RUNNING | BTCUSD 2,299 bars to 09:05Z; US30 2,445; XAUUSD 2,443 (and M15 919); STEP_INDEX 4,105 (DERIV_PUBLIC); USTEC and DE30 stopped on Dec 4 as intended |
| Friday close Dec 11, weekend and reopening Dec 12 to 14, Dec 14 and 15 report/runner dedupe | SCHEDULED, NOT YET OBSERVED | two scheduled tasks enabled (next runs Dec 12 00:30Z and Dec 15 00:30Z) |
| Runner restart and crash recovery in production | NOT OBSERVED (not manufactured) | |
| Heartbeat age | not readable from `lab_control` (behind Access) | |
| D1 Dec 9 read gap 550,140 rows | UNEXPLAINED | no query changed |
| Step Index cTrader parity | VERIFIED for one dataset | candles 1,152/1,152; signals 859/859 |
| Step Index volume step and account specifications | VERIFIED (DEMO account terminal, scoped) | PR #45 |
| Step Index swap convention and rollover time zone | PENDING | formula and rollover (21:59 UTC; 20:59 UTC from 2027-03-14) agree across Deriv support, Deriv's public swap calculator and its public weekend swap-free page; the cTrader display time zone of the 05:59 swap time and a real swap charge have not been observed. Needed: the owner confirms cTrader's display time zone setting |
| Step Index spread distribution | PENDING | smoke test only (78 s, 80 samples, all 1 pip); owner's 24-hour run under way |
| Step Index feed identity | PENDING | QuorumFeedExport log not available to Quorum; comparison not run |
| Exness XAUUSDm Standard core contract | VERIFIED for that account and symbol only | spread distribution, commission, margin, sessions, feed identity and file provenance UNVERIFIED |
| Premium Fusion v1.05 M15 registration | ACCEPTED; same source as M5 | byte-level proof: owner file hash equals the M15 hash; its CRLF form equals the M5 hash |
| Premium Fusion M15 qualified research | NOT YET PERMITTED | XAUUSD M15 round: 910 bars, 307 qualified, DATA_NOT_QUALIFIED (needs 1,000 qualified); an estimate, not evidence, is about 7 to 8 more trading days with no new defect |
| Step Index execution assumptions | PROVISIONAL | three of five required verifications pending; gate CLOSED |

### Level 3: Strategy and demo eligibility
| Market | Latest result (Dec 10 00:50Z round) | Status |
|---|---|---|
| XAUUSD (M5) | 849 qualified of 2,343 bars | DATA_NOT_QUALIFIED; may cross 1,000 later today if no new defect; the next scheduled round tests it |
| US30 | 318 qualified | DATA_NOT_QUALIFIED |
| BTCUSD | 20 candidates tested: 18 too few train trades, 2 train not profitable | NO_CANDIDATE (valid negative result, preserved) |
| Step Index | 139 of 200 fresh bars at that round | AWAITING_FRESH_HOLDOUT (spent holdouts preserved; first result a valid negative) |
| Profitability; supervised-demo eligibility | NOT ESTABLISHED; NOT ELIGIBLE | no strategy has passed the research gates; Premium Fusion has no qualified baseline |

### Owner-only items still open
1. Send the QuorumFeedExport log (`feed_log.txt`, FEEDBAR lines) from the earlier run, plus the Deriv API candles for the same window if you have them. No new run is needed.
2. Run the updated QuorumSpreadMonitor for 24 hours (in progress).
3. Confirm cTrader's display time zone (the 05:59 swap time check).
4. Exness: spread distribution, commission, margin, sessions, and where the earlier XAUUSD files came from.
5. Tick CSV layout, only if a tick-level test is wanted.

## Dec 10 night (23:26 Manila / 15:26 UTC): feed evidence batch
| Item | Status | Evidence |
|---|---|---|
| Recovered QuorumFeedExport log (owner-reported: 180,921 bytes, SHA-256 7530423f…ee5d4, 2,000 closed M5 candles, 2026-12-03T08:10Z to 2026-12-10T07:00Z) | NOT RECEIVED BY QUORUM | the message carried the directive text only; the log file did not reach the workspace. The owner-reported summary and checksum are recorded as OWNER_REPORTED_UNREVIEWED so the file can be matched, and nothing in it is reproduced or relied on |
| Public side of the same window | OBSERVED (Quorum D1, read-only) | DERIV_PUBLIC Step Index M5 has 2,003 of 2,003 slots between 2026-12-03T08:10Z and 2026-12-10T07:00Z, including 2026-12-05 08:10, 08:15 and 08:50 UTC (prices continuous across 08:05 to 08:55). The three owner-reported native-missing slots are therefore NOT shared gaps; they are native-only gaps, cause UNEXPLAINED (the public data are not a verified archive, and no provider interruption notice has been found) |
| Public API symbol | OBSERVED | live active_symbols: `stpRNG` = "Step Index 100", pip 0.1, submarket step_index; siblings stpRNG2 to stpRNG5 are Step Index 200 to 500. Identity with the cTrader instrument is NOT assumed; cTrader Open API symbol identifier UNVERIFIED |
| compare_feed.py audit | HARDENED and tested | exact decimal tick-grid comparison; detects malformed records, identical and conflicting duplicates, invalid OHLC, off-grid prices, misaligned timestamps, wrong kind/timeframe/backtest/closed-only metadata, wrong public symbol or granularity; reports expected slots, exact overlap, matches, mismatches, missing in each feed, shared gaps, per-component max and median tick differences, zero-offset rate, alternative offsets, mismatch evidence, input SHA-256; verdicts IDENTICAL, MATCH_WITH_GAPS, SHIFTED, PARTIAL, DIFFERENT, INVALID_INPUT, INSUFFICIENT_OVERLAP, NO_OVERLAP; scoped gate note; IDENTICAL is impossible while any slot is missing |
| Feed comparison verdict | PENDING the log file | `feed_identity` stays UNVERIFIED; even a clean result would be scoped to this instrument, M5, period and price convention |
| Evidence correction | RECORDED | the original terminal specification log contained Ask=7302.1; recorded as `ask_at_spec_read` (TERMINAL_OBSERVED_LIVE) and a CORRECTION row; the earlier "implied ask" row is preserved and superseded; margin 1 unit x 7302.1 / 10000 = 0.73021 matches |
| Step Index execution verification | 2 of 5 | volume_step and account_specifications VERIFIED (demo); feed_identity, spread_distribution, swap_convention_and_timezone PENDING |
| Spread monitor final log | NOT YET AVAILABLE | 24-hour run in progress; validation steps (duration, histogram totals vs sample counts, sequence numbers, maximum gaps, zero/negative spreads, statistics, coverage) will be applied when the log arrives; 24 hours is not assumed sufficient |
| cTrader Open API (view-only demo connector) | EXTERNALLY BLOCKED / NOT ESTABLISHED | production `quorum_ct_oauth` has 0 rows (no OAuth state has ever been issued), so no authorization flow has run; Spotware application approval cannot be established from here and is not assumed; OAuth state validation, token exchange, refresh, redaction, deployed WebSocket handshake, demo authentication, symbol discovery and candle retrieval are fixture-tested only. Owner action: confirm the Spotware application approval status and complete the owner OAuth authorization |
| GitHub controls (re-read live) | VERIFIED | six required checks, enforce_admins, no force-push or deletion |

## Dec 11 morning check (09:40 Manila / 01:40 UTC) and defect: research job DEAD for missing instrument metadata
| Check | Result (D1, read-only) |
|---|---|
| Dec 11 daily report | 1 row, DELIVERED, attempts 1 (created 00:23:58Z, delivered 00:24:10Z); Dec 9 and Dec 10 rows unchanged; no duplicate (kind, idem_key) across all jobs |
| Jobs in 24 h | all DONE except ONE DEAD (below) |
| Round at 00:22Z | DISCOVERY_ROUND x4: three REJECTED NEIGHBOUR_FRAGILE (neighbours positive 2/5, 1/5, 3/5; candidates tested 20 each; execution PROVISIONAL), one DATA_NOT_QUALIFIED (589 qualified bars). RESEARCH_ROUND: one DONE DATA_NOT_QUALIFIED (976 bars, 373 qualified, 3 unresolved; this is the M15 stream: 307 on Dec 10, so +66), one DEAD (below). Which discovery row belongs to which market is not labelled in result_json, so no per-market attribution is claimed here |
| D1 counters | Dec 9 1,809,629 read / 14,796 written; Dec 10 1,846,001 / 15,201; Dec 11 so far 240,171 / 1,114 (partial day) |
| Owner items | none had arrived at the time of the check (no FeedExport log, display time zone or spread summary) |

DEFECT FOUND: RESEARCH_ROUND job f6b2e7a3… (Premium Fusion M5 artifact 6f5a1eeb…, XAUUSD, BIQUOTE_AGGREGATE, 300 s, day 20798) went DEAD after 3 attempts with `PineUnsupported: strategy slippage is expressed in ticks: supply instrument metadata (mintick)`. The strategy declares `slippage=10` ticks and the runner never supplied a tick size. Failing closed was correct (nothing was guessed), but a deterministic missing-input error was retried to DEAD, which hid it from the normal result statuses. The XAUUSD data qualification gate is therefore no longer what is stopping the M5 round; the missing tick size is.
Fix (PR for this section): the runner now probes the strategy on 60 bars first and reports `INSTRUMENT_METADATA_REQUIRED` (job DONE, attempts 1, with the exact next step) instead of retrying to DEAD; it reads an owner-supplied tick size from `lab_control` key `instrument:<SYMBOL>` (JSON `{"mintick": value}`, must be a positive number) and passes it to the research round; absent or invalid means None. Nothing is guessed or inferred from data: the stored XAUUSD BIQUOTE prices are aggregates that sit on neither a 0.01 nor a 0.001 grid. The DEAD job and its error are preserved. The owner decision (tick size for the XAUUSD research profile: the original profile is named "Exness Pro Research"; only Exness XAUUSDm Standard, tick 0.001, has been observed, and 10 ticks is 0.01 USD at tick 0.001 versus 0.10 USD at tick 0.01) is recorded as the next action; no mintick has been chosen and no gate changed.

## Dec 11 midday (11:46 Manila / 03:46 UTC): native vs public feed comparison, sensitivity scenarios, result attribution
Status levels: Implemented / Automated-test verified / Owner-observed / Production-verified / Externally blocked / Fully accepted. A row can sit at only the highest level its evidence supports.

| Item | Level | Evidence |
|---|---|---|
| Native export log | Owner-observed, REPRODUCED by Quorum | received 180,921 bytes, SHA-256 7530423f…ee5d4 matched; 2,004 lines; 2,000 candles, 0 malformed/duplicate/invalid-OHLC/off-grid/misaligned; 2026-12-03T08:10Z to 2026-12-10T07:00Z; closed bars only; bar-open UTC. The private log is NOT committed to this public repository; the checksum and result are append-only evidence rows (`native_export_file_reviewed`, `native_missing_slots_confirmed`) |
| Native missing slots | Reproduced | exactly 2026-12-05 08:10, 08:15, 08:50 UTC; the public data has a candle in each, so they are native-only gaps; cause unexplained; nothing filled |
| Native vs public OHLC | Production data, scoped | 2,000 common timestamps, offset 0 min, 1,966 exact matches, 34 mismatches (1.7%), missing native 3, missing public 0, shared gaps 0. Per component candles differing: open 18, high 5, low 2, close 23. Tick differences (0.1 each): max 27, median 1; 26 of the 34 candles differ by at most 1 tick; 8 candles differ by 3 ticks or more (2026-12-05 08:05, 08:20, 08:45, 08:55, 13:45, 18:35, 19:10, 19:15). Method: 150 of 168 hours by two integer checksums per hour; the 18 differing hours row by row (216 rows, transcription re-verified against the D1 checksums). Verdict DIFFERENT (zero-offset match 98.3%): strongly related, not identical. `feed_identity` stays UNVERIFIED; the feeds are not promoted as equivalent |
| Effect of the 3 missing native slots on research eligibility | None | research uses the DERIV_PUBLIC and BIQUOTE datasets, which are complete; the native export is only a verification input. A native-based backtest would need those three slots unresolved (quality gate would not fill them) |
| Step Index verification | 2 of 5 | volume_step and account_specifications VERIFIED (demo); swap_convention_and_timezone, spread_distribution, feed_identity pending; gate CLOSED; execution PROVISIONAL |
| Premium Fusion tick-size scenarios | Implemented, automated-test verified | when a strategy needs tick size and none is supplied, the job is DONE with `INSTRUMENT_METADATA_REQUIRED` and carries SCENARIO_A (mintick 0.001, slippage 10 ticks = 0.01 price units) and SCENARIO_B (mintick 0.01, 10 ticks = 0.10) evaluated on the TRAIN window only (no holdout read, so no holdout is consumed to choose the favourable assumption). Each row carries provenance, provider, instrument, account profile (not assumed to be the Exness Standard profile), verification status UNVERIFIED_ASSUMPTION and `execution_eligible` false. No global instrument key is written; scenarios exist only in the job result. Limitation: a full research round with a scenario still needs the owner to set `instrument:XAUUSD`, which is global to the symbol, so it is not set automatically |
| Result attribution defect | FIXED, automated-test verified | discovery and research results carried no market labels (market was only in the job key and params). Every DISCOVERY_ROUND and RESEARCH_ROUND result now carries instrument, provider, timeframe_seconds, dataset, research_round_day, job_kind (and artifact_id). Past rows are not rewritten; they remain attributable through params_json and idem_key |
| NEIGHBOUR_FRAGILE (3 markets) | Analysed, thresholds unchanged | positive neighbours 2/5, 1/5, 3/5 against the required level; these are correct rejections of parameter-fragile candidates, recorded in the research ledger |
| Open API | Externally blocked | 0 OAuth states in production; Spotware approval unestablished |

## Dec 11 evening (18:31 Manila / 10:31 UTC): 24-hour spread monitor evidence
| Item | Level | Evidence |
|---|---|---|
| Log identity | Owner-observed, REPRODUCED | the first 7,873,293 bytes of the attached file hash to the stated SHA-256 285305…37533 exactly. The attached copy is 7,882,143 bytes: it also holds 8,850 bytes after the `stopped by user` line (a second monitor start at 10:29:32Z, 96 raw observations, no summaries). Those are excluded and not counted as part of the 24 h run. The private log is not committed |
| Reproduced findings | Reproduced | 88,204 raw observations; 148 summaries (147 INTERIM, 1 FINAL), sequences 1 to 148 with none missing, every histogram total equals its sample count; final: 88,348 s, 88,211 samples, all five statistics and min/max 1 pip, histogram {1 pip: 88,211}; every raw ask minus bid equals 0.1 (1 pip), none zero or negative; max reported gap 46 s, max raw gap 46.713 s (2026-12-11 09:21:36Z); 26 UTC clock hours present; the 2026-12-10 21:59Z rollover window is covered (1,200 samples between 21:50 and 22:10) |
| Seven missing initial observations | Explained | the cBot's first window starts 09:56:35Z, the exported log begins at 09:56:42.286Z: 7 seconds at one tick per second = exactly the 88,211 vs 88,204 difference. The head of the log was not exported; the cBot's own histogram is authoritative for the count |
| Five out-of-order timestamps | Explained, immaterial | reversals of 0.187, 0.094, 0.031, 0.031 and 0.109 s (10:39:41, 10:45:54, 10:45:57, 15:24:22 on Dec 10; 03:44:17 on Dec 11). Platform event ordering; no spread value affected. Also 143 duplicate millisecond timestamps (111 groups, at most 4 lines), all with distinct prices (not duplicated records) |
| `spread_distribution` | **VERIFIED, scoped observation** | the stated acceptance bar (at least 24 h of live observation) is met: 24.5 h, 88,211 samples. Scope: Deriv cTrader DEMO, Step Index, 2026-12-10T09:56Z to 2026-12-11T10:29Z. Not a broker-guaranteed fixed spread. Not observed: a weekend, the Dec 11 rollover, a high-volatility event, a live account. A week of observation remains the stronger target |
| Cost model | Unchanged | the 1 pip baseline and the 2, 3 and 5 pip stress scenarios are retained; nothing assumes the spread is fixed |
| Native vs public feed verdict | Unchanged | DIFFERENT; `feed_identity` UNVERIFIED |
| Step Index execution verification | 3 of 5 | volume_step, account_specifications, spread_distribution VERIFIED (demo, scoped); swap_convention_and_timezone and feed_identity pending; gate CLOSED; execution PROVISIONAL; no orders |
| PR #48 / #49 production behaviour | Pending | first scheduled cycle on the new code is 2026-12-12 00:22Z (08:22 Manila); not marked done |

## Dec 11 evening, continuation (18:57 Manila / 10:57 UTC): timezone, scoped instrument metadata, native/public analysis
Levels: Implemented / Automated-test verified / Owner-observed / Production-verified / Externally blocked / Fully accepted.

| Item | Level | Evidence |
|---|---|---|
| PR #50 (spread_distribution) | Accepted as merged; Automated-test verified | scoped observation only; original log (7,873,293 bytes, SHA-256 285305…37533) and the attached extended copy (7,882,143 bytes, 8,850 extra bytes from a second monitor start at 10:29:32Z) are distinguished; 1 pip baseline and 2/3/5 pip stress retained |
| cTrader display time zone | Owner-reported (screenshot image not received by Quorum) | UTC+8 at 18:56:33 on 2026-12-11; independently consistent with the owner's message time 18:57 Asia/Manila. Recorded append-only as OWNER_REPORTED_UNREVIEWED |
| Rollover reconciliation | Derived, consistent | 21:59 UTC = 05:59 at UTC+8 (matches the observed terminal swap time); summer 20:59 UTC = 04:59 next day from 2027-03-14; Percentage mode with -1/-1 rates and Swap3DaysRollover absent are compatible with the support/public formula and weekend swap-free statement |
| `swap_convention_and_timezone` | **NOT satisfied, stays PENDING** | the time-zone discrepancy is resolved. Remaining: no swap charge has ever been measured, so the formula, the 360 day-count and the rollover price are documented, not observed. Closing evidence that needs no new position: a demo-account closed-position history showing a Step Index swap amount with volume, price and time |
| Step Index verification | 3 of 5 | volume_step, account_specifications, spread_distribution VERIFIED (demo, scoped); swap_convention_and_timezone and feed_identity pending; gate CLOSED |
| Native vs public differences | Analysed; verdict DIFFERENT unchanged | of 34 mismatching candles, 26 differ by at most 1 tick (7 are the last bar of a UTC day; the rest are close/open pairs and one 45-minute alternating chain on 2026-12-07); the 8 candles with differences of 3 ticks or more are all on 2026-12-05 (08:05-08:55 around the missing slots, 13:45, 18:35, 19:10-19:15); from Dec 6 onward no difference exceeds 1 tick. Hypotheses (tick-to-bar assignment at boundaries; a native connection problem on Dec 5) are untested |
| Separately qualified native dataset | Assessed, not imported | offline `assess()` on the 2,000 native bars under a distinct provider label: QUALIFIED_TAIL_ONLY, 1,418 qualified bars (from 2026-12-05T08:55Z, two unresolved gaps), above the 1,000 minimum. The existing immutable owner-import path can carry it; providers are never mixed and feed_identity is unchanged. Not imported: private single snapshot, no collector |
| Scoped instrument metadata | Implemented, automated-test verified | PR48's global `instrument:<SYMBOL>` key is retired (ignored). Metadata is now `instrument:<SYMBOL>:<PROVIDER>:<PROFILE>` with provenance and verification status, bound to a strategy by `strategy_profile:<artifact_id>`; another provider or account profile never inherits it. Scenario A (0.001) is labelled as matching the verified Exness-MT5Real28 Standard XAUUSDm account but is NOT assigned to Premium Fusion, Exness Pro, BIQUOTE or Deriv; Scenario B (0.01) has no verified profile; both remain train-only, UNVERIFIED_ASSUMPTION, never execution eligible; no holdout is read |
| PR #48, #49, #50 production behaviour | PENDING (not production-verified) | D1 shows no discovery or research job since 2026-12-11 00:28Z (before these merges); the next cycle is 2026-12-12 00:22Z. Still expected then: INSTRUMENT_METADATA_REQUIRED with sensitivity rows for XAUUSD M5, and attributed results for all four markets |
| Friday close / weekend reopening | PENDING | not yet due (scheduled checks 2026-12-12 00:30Z and 2026-12-15 00:30Z) |
| D1 counters | Observed | 2026-12-11 so far by source: about 937,000 rows read and 6,700 written; the earlier Dec 9 gap of 550,140 rows remains unexplained |

## Dec 12 morning (08:30 Manila): production verification
| Item | Level | Evidence |
|---|---|---|
| PR #48 (blocked, not DEAD) | Production-verified | cycle 2026-12-12 00:06:39Z: INSTRUMENT_METADATA_REQUIRED, DONE, attempts 1 |
| PR #49 (market attribution) | Production-verified | all four markets' discovery and both research results are labelled |
| PR #51 (scoped metadata) | Production-verified (instructions) | blocked result carries the scoped-key instructions; no scoped metadata has been supplied |
| Scenario A/B sensitivity | DEFECT found in production, fixed in the next PR | scenarios needed qty_step; fix verified offline on the real source; production confirmation pending the next cycle |
| Friday close | Observed | XAUUSD ended 5 and US30 10 minutes before the 22:00 UTC calendar close (repeated provider evidence; calendar unchanged); BTCUSD and STEP_INDEX continuous |
| M15 qualification | In progress | 459 of 1,000 qualified bars (was 373) |
| Weekend reopening, repair behaviour, Dec 14-15 dedupe | PENDING | scheduled 2026-12-15 |

## Dec 12 (09:25 Singapore/Manila, 01:25 UTC): native snapshot import, M15 finding, status by dimension
| Item | Level | Evidence |
|---|---|---|
| Native cTrader snapshot import | Production-verified (storage) | owner-authorised. Dataset f731bd86…7a84, STEP_INDEX, provider CTRADER_DERIV_DEMO_NATIVE, M5, 2,000 bars in 8 immutable chunks, raw SHA-256 7530423f…ee5d4 (180,921 bytes) kept in the header and in an append-only evidence row. The 8 chunk lengths and 5 sample windows per chunk match the local build; the full integrity hash is checked by the runner on load. The three missing slots (2026-12-05 08:10, 08:15, 08:50 UTC) are preserved. Nothing is mixed with DERIV_PUBLIC. The raw log is not committed |
| 1,418 qualified native bars | Reproduced | assess() under the native provider label: QUALIFIED_TAIL_ONLY, qualified from 2026-12-05T08:55Z, two unresolved gaps, above the 1,000 minimum |
| Native research evaluation | Implemented, automated-test verified; production result PENDING | a one-shot DISCOVERY_ROUND keyed to the dataset id (never daily); the spent-holdout rule is scoped per provider, so one holdout look at most, then AWAITING_FRESH_HOLDOUT for a static snapshot. First run expected at the 2026-12-13 cycle. Cross-provider results will be compared as research behaviour only |
| Feed comparison / feed_identity | Unchanged | verdict DIFFERENT; feed_identity UNVERIFIED; execution gate closed |
| Friday early endings | Observed twice, identical | 2026-12-04 and 2026-12-11: XAUUSD last bar opens 21:50 UTC (11 bars from 21:00), US30 21:45 UTC (10 bars). Sunday reopen bar 23:00 UTC on 2026-11-29 and 2026-12-06 (matches the calendar). The repair attempts for the 12-04 window ended PROVIDER_HAS_NO_DATA for both markets (0 rows inserted), and `lab_calendar_evidence` holds 0 rows. Calendar unchanged; provider-specific evidence only |
| M15 qualification (STRUCTURAL FINDING) | BLOCKED unless evidence is supplied | the qualified tail starts at the Sunday reopen after the last unresolved defect (XAUUSD 2026-12-06 23:00, 459 M15 bars from 1,379 M5 bars). If each Friday's early ending is again an unresolved defect, the tail resets every week to at most about 1,400 M5 bars (about 460 M15 bars), while 1,000 M15 bars need 3,000 M5 bars (about 10.4 trading days). Waiting cannot reach the threshold under this provider behaviour. Not yet observed for 12-11: the next reopening (2026-12-14 23:00 UTC) and the 12-15 check decide it. What would unblock it, without weakening anything: PRIMARY or owner evidence of the provider's session end for these two markets recorded in `lab_calendar_evidence`, or the missing final bars from an independent source |
| US30 | In progress | 847 qualified bars, 4 unresolved defects, qualified from 2026-12-08 20:15 UTC; about 153 more bars are needed, plausible after the 12-14 reopening if no new defect appears |
| Runner and deployment | Production-verified | runner and collectors active; 251 jobs in the last day, 250 DONE and 1 DEAD (the preserved 12-11 job); no duplicate (kind, idem_key); branch protection re-read: six required checks, enforce_admins, no force-push or deletion |

### Status by dimension (2026-12-12)
| Dimension | Status |
|---|---|
| Engineering implementation | Complete for the roadmap in scope; no new features added since the freeze |
| Automated regression | Python 598+ tests and Node 264 pass; six CI checks required and green on every merge |
| Production acceptance | PR #48, #49, #51 verified live; PR #52 (qty_step) and the native evaluation pending the 2026-12-13 cycle; weekend reopening, repair behaviour and dedupe pending 2026-12-15 |
| Broker verification (Step Index) | 3 of 5: volume_step, account_specifications, spread_distribution (demo, scoped). Pending: swap_convention_and_timezone (needs a measured swap charge from existing history), feed_identity (verdict DIFFERENT) |
| Dataset qualification | Step Index public M5 and M15 QUALIFIED; BTCUSD M5 tail only (1,665 bars); XAUUSD M5 tail only (1,379); US30 not qualified (847); XAUUSD M15 not qualified (459 of 1,000, structurally blocked, see above); native Step Index snapshot 1,418 qualified |
| Strategy qualification | none: no candidate has passed every requirement. XAUUSD no candidate, US30 data not qualified, BTCUSD failed random-entry comparison, Step Index neighbour-fragile (3 of 5). Premium Fusion scenarios A/B have not yet produced metrics in production |
| External blockers | Spotware approval and OAuth authorization; Exness spread, commission, margin, sessions and file provenance; a closed demo swap record; PRIMARY or owner evidence for the provider's Friday session end |

## 2026-12-13 — native dataset first evaluation returned NO_DATA (PR #54)

- Finding (production, D1 read-only): the one-shot native DISCOVERY_ROUND (idem_key `native:f731bd86…`, created 2026-12-12 10:44:04Z, DONE, attempts 1) returned `DATA_NOT_QUALIFIED / NO_DATA / 0 qualified bars`. No candles were loaded, so **no holdout was read or consumed**.
- Verified: all eight `lab_dataset_chunks` payloads are byte-identical to the locally generated payloads; header row, counts, types and the loader's lookup are correct; the same data loads and assesses locally (2,000 bars, QUALIFIED_TAIL_ONLY, 1,418 qualified). Cause of the production failure is therefore **not yet determined**: `load_genuine_dataset` swallowed the exception.
- Fix (verified defect, observability only): a failed dataset load now records `dataset_load_error` (exception type + 160 chars) in the quality report and in the job result instead of an unexplained NO_DATA. Still fails closed; no gate, threshold or holdout rule changed.
- The native evaluation was re-keyed once (`native:<dataset_id>:r2`, then `:r3` after the chunk-0 recovery of 2026-12-13) because the first run evaluated nothing. It remains a one-shot per key; it is not repeated fresh validation.
- Status: engineering fix = merged on green CI; production confirmation = pending next runner cycle; native dataset research evaluation = pending. feed_identity UNVERIFIED, verdict DIFFERENT, execution gate CLOSED are unchanged.

## 2026-12-13 — cTrader Open API approval: acceptance status (owner reports Spotware app Active)
| Requirement | Result | Evidence |
|---|---|---|
| Six configuration names present, no values exposed | PASS (dashboard view) | 3 encrypted secrets; 3 plain "no" flags |
| Deployed code = repo | PASS | all 88 non-comment lines of cloud/ctrader.mjs found verbatim in deployed Worker |
| OAuth security | PASS in code/tests (live state echo UNVERIFIED) | one-use 5-min hashed state, `__Host-` Secure HttpOnly SameSite=Lax cookie, same-origin POST, owner Access auth, exchange refused without state; 8 Node tests pass |
| Token encryption | PASS (offline) | AES-GCM with AAD; no plaintext in sealed value; tamper rejected; vault empty in D1 |
| View-only scope | PASS (offline) | consent `scope=accounts`; permissionScope must be SCOPE_VIEW; trading scope and missing scope rejected |
| Live/trading rejected | PASS (offline) | live-only, non-Deriv, two-demo cases rejected; live never authorised; socket sends only allowlisted read messages (first message 2100) |
| Production log redaction | **FAIL / OPEN** | Workers Logs on, invocation logs persisted at 100 %: callback `code`/`state` would be stored. Flag stays "no". Owner step required |
| Demo authentication, symbol mapping, state echo | NOT TESTED | needs owner OAuth after the log setting is fixed |
| Collection | DISABLED | QUORUM_CT_COLLECTION_ENABLED=no; market row enabled=0 |

PR #52 production confirmation (Dec 13 cycle, day 20800): Premium Fusion XAUUSD M5 Scenario A (mintick 0.001, slippage 0.01) and B (0.01, 0.10) now run (no PineUnsupported); train window 827 bars; **both report 0 trades** (net 0, no fragments, no partial exits observed). The result is not yet attributable to strategy conditions versus the interpreter, so PR #55 adds `interpreter_diagnostics` (entry calls / fills / exit calls / close calls) to each scenario row; read it after the next cycle. No holdout read.

## 2026-12-13 — cTrader production log redaction: PASS (owner disabled invocation logs)
Marker-query probe through the real callback path found nothing persisted; configured Workers Logs, exports, Logpush, queues and email triggers hold no destination for request URLs (details in cloud/CTRADER-INTEGRATION.md). QUORUM_CT_LOG_REDACTION_VERIFIED may now be set to yes by the owner. Still OPEN: live `state` echo, demo authentication, genuine symbol mapping. Collection and trading remain disabled.

## 2026-12-13 — cTrader OAuth initiation blocker (PR #57)
Defect (verified by the owner in production): the documented console form-submit was blocked by the dashboard CSP `form-action 'none'`; the success redirect also pointed at `/dashboard#health`, a page with no Health section.
Fix, worker.mjs only (ctrader.mjs, its baseline copy and every CSP unchanged): a "Connect cTrader" button with a status panel in System Health of `/dashboard/classic`; same-origin fetch POST to `/api/ctrader/start` with custom header, `Sec-Fetch-Site` same-origin check, Origin check and owner Access auth as before, one-use hashed state and `__Host-` Secure HttpOnly SameSite=Lax cookie as before; the 303 is converted to JSON and the page navigates to the Spotware URL only if it has the fixed prefix; callback success now lands on `/dashboard/classic#health`. No credentials, codes or tokens appear in any response; the log-redaction settings are untouched (no logging configuration change).
Tests: 7 new Node tests (cloud/ctrader-oauth-start.test.mjs: JSON consent URL, cookie attributes, state hash only stored, origin/owner/config rejection, cross-site refusal, non-Spotware URL refusal, redirect target, CSP unchanged and no form element, button state machine and navigation); full Node suite 271/271.

## 2026-12-13 — PR #57 production deployment and consent-page verification
Deployed by the owner's dashboard editor as version 9dc4317b (previous active 38f30e94 = rollback target). Deployed code contains every non-import line of cloud/dist/worker.single.mjs (sha256 125c26b0…0558, 3,131/3,131 lines) including `ctRewrite`, `ctConnect` and `X-Quorum-CT-Start`; log and variable settings untouched.
Live check (production, owner's Chrome): `/dashboard/classic#health` shows the panel "Ready to connect" (scope VIEW ONLY, collection DISABLED, trading DISABLED); pressing Connect cTrader navigated to `https://id.ctrader.com/my/settings/openapi/grantingaccess` with `scope=accounts`, redirect `/api/ctrader/callback`, a state parameter; the genuine Spotware "Granting access" page for Quorum AI rendered. No consent was given, no credentials entered, no code or token seen.
Finding: the consent page pre-selects one Deriv **live** and two Deriv **demo** accounts. The connector fails closed unless exactly one non-live account is authorised, so the owner must untick Live and one demo (or "Select all") before Allow access.
Status: engineering = done and deployed; browser flow to consent page = verified; callback/state echo, demo authentication, symbol mapping = still NOT TESTED (owner consent required). Collection and trading disabled.

## 2026-12-13 — cTrader Open API: production authentication and native retrieval (owner authorised the demo account)
| Requirement | Result | Evidence |
|---|---|---|
| VIEW_ONLY_DEMO_VERIFIED in production | PASS | status endpoint; vault row VIEW_ONLY_DEMO_VERIFIED |
| OAuth state validated and consumed | PASS (DB state) | `quorum_ct_oauth.used=1`; callback completed |
| Encrypted token persistence | PASS | 276-char AES-GCM ciphertext, no plaintext substrings; nothing decrypted or printed |
| Authorised account | PASS | trader login ends 9956 (ctid ends 6870 — different number) |
| Step Index mapping | PASS | symbolId 2448, exactly one enabled "Step Index" |
| Earlier CT_AUTHORIZATION_NOT_COMPLETED | EXPLAINED, NOT PROVEN | single catch-all code; consistent with the three ticked accounts; logs off |
| Token expiry / refresh readiness | PARTIAL | ~30-day expiry, refresh token present; refresh path unit-tested, not yet exercised live |
| Native M5 retrieval | PASS after fix | 500 bars, no gaps/dups/off-grid; defect fixed (count/to semantics; PR #62) |
| Overlap with desktop export | 301/301 identical | |
| Overlap with Deriv public | 497/500 identical (3 one-tick diffs) | verdict DIFFERENT and feed_identity UNVERIFIED unchanged |
| Collector idempotency/gap/backfill/recovery | PASS in regression tests (6); not run in production | collection still DISABLED |
Correction: an earlier entry stated that all eight native dataset chunks were byte-identical to the local build. That was wrong: chunk 0 of dataset f731bd86… has one corrupted character in production (a `9` stored as `3` at payload offset 2009; lengths and tails match, so the length/sample checks missed it). The load's zlib/integrity check correctly refuses it (`Error -3 … incorrect data check`), which is why both native discovery rounds report NO_DATA. No holdout was read. Chunks are immutable by trigger and the dataset id is content-addressed, so it cannot be repaired by re-import; a decision is pending.
Production deployments by the owner (dashboard editor): 9dc4317b (PR #57), 71db8ce7 (probe), 3ae37578 (probe + identity), cf0f7fec (shape diagnostic), then ctrader.mjs request fix (PR #62). PR #63 only exports `collectCT` for tests (no behaviour change; optional redeploy).
Open: collection activation (owner switches), refresh exercise, native dataset chunk 0, PR #52 Scenario A/B diagnostics (PR #55 not yet run by the runner), weekend reopening (Dec 14 23:00 UTC), XAUUSD M15 459/1,000, US30 847/1,000.

## Native dataset recovery (2026-12-13) — engineering + production read-back

- Dataset `f731bd86df17cc038abd1fb102a34b4ef8b7d2ab2cc334f67b1000fd72877a84` (STEP_INDEX / CTRADER_DERIV_DEMO_NATIVE / M5, 2,000 candles, 8 chunks). Original chunk 0 row is **preserved untouched** (quarantined): stored payload (2,572 chars, sha256 `fcbbbbaa3b22055a3734ae2ee4e3d87a98241869087a96a17091f9e59a848470`) has one corrupted character at 0-based offset 2009 ('3' stored, '9' expected) and fails zlib integrity (`Error -3 incorrect data check`). Failed jobs: `d6f104cc977c312a937fddeb`, `bfc3de021f32d317fb54eb91` (no candles loaded, no holdout read). Original raw export sha256 `7530423fbf1783ddf8eedd1076bf1d4400bb1748143b99de7e2f85dcd25ee5d4` (180,921 bytes).
- Method: the immutability triggers were **not** touched. PR #64 adds revisioned, append-only `lab_dataset_chunk_recoveries`; `DatasetStore.load` uses a recovery payload only if its own sha256 holds and still verifies the content-addressed dataset id after assembly. The dataset id (and therefore holdout rights) is unchanged — no new identity was created.
- Production: recovery revision 1 for chunk 0 (expected payload sha256 `137194a6267c14cc3d8f63fbccaa11a29b674cde052845a3eddf05091943fc5b`) written derived in SQL from the stored row with only offset 2009 corrected (UPDATE on the recovery table is refused by its trigger — verified). An earlier row in `lab_dataset_chunk_supersessions` was a faulty first attempt (payload equal to the corrupt original, caught by read-back); it is retained as evidence and never read by the loader.
- Read-back: all 8 effective payloads (recovery for chunk 0 + stored chunks 1–7) match an independent rebuild from the original export by length and a polynomial fingerprint; chunk row counts sum to 2,000. Not yet independently confirmed in production: the runner's own load of the assembled dataset (dataset-id recompute) — the next native evaluation (idem `:r3`) is that test.
- Native evaluation re-keyed to `:r3` (one-shot; a re-run after recovery, not fresh validation). Quality assessment at import remains: 2 gaps, 1,418 qualified bars from 1796460900, `QUALIFIED_TAIL_ONLY`; missing slots 2026-12-05T08:10Z, 08:15Z, 08:50Z preserved.

## Native collector activation defect (2026-12-13) — found in production
- After `QUORUM_CT_COLLECTION_ENABLED=yes`, the collector failed closed with `CT_CONTIGUOUS_HISTORY_REQUIRED` (4 consecutive failures, 0 native bars stored). Live probe of the last 300 slots showed the native feed itself omits runs of slots (42-slot gap ending 1797098100 and 9-slot gap ending 1797118200, 2026-12-12/13 UTC). These are genuine provider gaps, not fetch faults.
- Fix (PR on `fix/ct-source-gaps`): store the genuine bars, never fill/interpolate, label the window `HISTORY_GAP_UNVERIFIED` (not research-ready), record a `CANDLE_GAP` event, no circuit-breaker failure. Dataset qualification is unchanged (still needs contiguous qualified bars). Test replaced accordingly.

## Native collection activation and recovered-dataset evaluation (2026-12-13, production)
- **Collector (operational, partially accepted):** after PR #66 + deployment and a reset of the circuit-breaker row (failures 4→0; reason `RESET_AFTER_GAP_FIX_PR66`), DERIV_CTRADER_DEMO STEP_INDEX M5 stored 227 genuine bars (initial window, backfill page, then closed-bar cycles). Checks: 0 off-grid epochs, 0 OHLC violations, 0 duplicates (PK), volume NULL, single identity STEP_INDEX/DERIV_CTRADER_DEMO/300, no bars under any other provider written by the collector. 124-bar overlap re-fetched independently from the provider: count and OHLC checksum equal (3,634,641.3). Windows containing real provider gaps are labelled `HISTORY_GAP_UNVERIFIED` with a `CANDLE_GAP` event; nothing filled. Only the STEP_INDEX/DERIV_CTRADER_DEMO market row is enabled for the native collector. **Operational acceptance NOT declared:** only about two hours of cycles observed; revision-conflict refusal and recovery in production not yet exercised; token refresh not yet due.
- **Recovered dataset (r3, production loader):** job `native:f731bd86…7a84:r3` DONE on runner commit 98e9e0e. The actual production loader decompressed all eight chunks (chunk 0 via recovery revision 1) and recomputed the content-addressed dataset id (any mismatch would have raised); result `REJECTED / NEIGHBOUR_FRAGILE` (20 candidates, 13 too few train trades, 4 not profitable, 2 low PF, neighbours positive 2/5, execution PROVISIONAL), no dataset_load_error. This is a **re-run after recovery, not fresh validation**; no holdout was read; the original corrupted chunk row, the faulty supersession attempt and all triggers are intact. Recovery is accepted as **production-verified**. Native Step Index research outcome: rejected, no promotion.
- **Runner:** the in-progress run was on stale commit 441a709 (scheduled runs check out the trigger-time HEAD); with no job leased it was cancelled and the next run started on 98e9e0e. Jobs are idempotent and lease-based; nothing was lost.
- **Pending:** Premium Fusion Scenario A/B `interpreter_diagnostics` (the daily RESEARCH_ROUND idem for 2026-12-13 ran before PR #55 code; next round after 00:00Z 12-14); weekend reopening (Dec 14 23:00Z); XAUUSD M15 459/1,000 and US30 847/1,000 qualified bars unchanged while markets are closed; live token refresh; swap evidence (no non-zero swap in demo history).

## Final-acceptance continuation, batches 1–2 (2026-12-13)

### Recovered native dataset — stricter read-back (production verification; recovery accepted)
- Dataset `f731bd86…7a84` identity and holdout rights unchanged (no new identity). Original corrupted chunk-0 row and the faulty `lab_dataset_chunk_supersessions` attempt preserved; recovery is revision 1 in `lab_dataset_chunk_recoveries`.
- All eight effective chunks (recovery for chunk 0 + stored chunks 1–7) equal an independent rebuild from the original export on three independent polynomial fingerprints plus length (D1 computed vs locally computed; all 8 × 3 equal). Production r3 additionally decompressed all chunks and recomputed the dataset id.
- Reproduced from the independent rebuild with the project's own `data_qualification.assess`: 2,000 candles (1796285400–1796886000); missing slots 2026-12-05T08:10Z, 08:15Z, 08:50Z preserved (gap_total 2); `QUALIFIED_TAIL_ONLY`, 1,418 qualified bars from 2026-12-05T08:55:00Z, identical at assessment times 1797040000 and 1797150000. Limitation: the fingerprints are non-cryptographic; D1 has no SHA-256, and the dataset-id recomputation in r3 is the cryptographic check.
- r3 outcome recorded as `REJECTED / NEIGHBOUR_FRAGILE` (neighbours 2/5; thresholds unchanged; no promotion). Discovery was not re-run for verification.

### Native collector — source gaps (production evidence; operational acceptance still pending)
- 42-slot gap (missing 1797085800–1797097800, 41 bars) and 9-slot gap (missing 1797115800–1797117900, 8 bars): Deriv public (DERIV_PUBLIC) holds all 49 bars for those slots; native stored 0. Re-probing the native Open API for the same ranges hours later returns only the boundary bar, so the omission persists at the provider. Classification: **native-feed source gap, cause unexplained** — not a market closure (Step Index is 24/7), not repairable from the native source, never filled or interpolated, native and public remain separate datasets (DIFFERENT verdict unchanged, feed_identity UNVERIFIED).
- Production state at 1797147307: 977 native bars (1796838900–1797146400), 0 duplicates, 0 off-grid, 0 OHLC violations, 19 `CANDLE_GAP` warning events (one per cycle while a gap sits inside the 96-bar window; they stop once the gap ages out — noted, not changed). Backfill pages extend toward the 7-day bound.
- Destructive scenarios (revision-conflict refusal, circuit-breaker recovery, sanitized errors, rate-limit backoff, idempotent rerun) are covered by isolated tests (`cloud/ctrader-collector-e2e.test.mjs`, 287 Node tests passing); none were forced in production. Production exercised so far: first window, idempotent cycles, backfill pages, gap labelling, and breaker reset after the PR #66 fix.

## Unified dashboard deployment and native qualification follow-up (2026-12-13)

### Dashboard (engineering and production verification; not an acceptance requirement)
- PR #69 (commit a5ed534) deployed as the additive `/app` preview (bundle sha256 `3e651b3a…ed4a`, 3,871 lines). PR #70 (commit b7fc6e2) deployed (bundle sha256 `6495dfaf…8588`, 3,910 lines). Rollback target for PR #70 is the PR #69 bundle; for PR #69 it is the bundle at commit 7d6ca83 (sha256 `136b1dea…86dd`). `/dashboard` remains the default; legacy routes unchanged.
- Production verification (read-only): six tabs render production data; native and public streams separate; stored and qualified counts shown separately; tab switch scrolls to top; deep links and back/forward work; historical DEAD job explained; no secrets in `/api/app/summary`; console clean.
- Resource note: Worker HTTP rows read rose about 130k during the verification window (dashboard and API loads by the verifier); background sources stayed near the daily average. Budget level NORMAL (about 1.17M of the 4M soft budget at 17:03 Manila).

### Open item: live native stream is not assessed (operational acceptance, PENDING)
- Fact: the live `DERIV_CTRADER_DEMO` M5 stream is **not** in the quality workflow. `TARGETS` in `quorum/lab_runner.py` covers XAUUSD/US30/BTCUSD (BIQUOTE_AGGREGATE) and STEP_INDEX (DERIV_PUBLIC) only, so no `lab_quality_reports` row exists for it. At 17:02 Manila the dashboard showed 1,283 stored native candles (bounded count, first epoch 1796752500) and "Assessment pending" for qualified candles. Nothing unassessed is displayed as qualified.
- Why it matters: the native feed has real source gaps (42-slot and 9-slot, present in Deriv public and absent at the provider), so an assessment would currently report UNEXPLAINED_MISSING and a clean tail of only about a hundred bars, far below the 1,000-bar minimum. That is the correct outcome, not a defect.
- Review plan (separate change, not part of the dashboard): (1) add the native stream as its own assessment target, keyed `STEP_INDEX:DERIV_CTRADER_DEMO:300`, never merged with DERIV_PUBLIC; (2) reuse the existing `data_qualification.assess` unchanged, with the 1,000-bar minimum and source-gap classes untouched; (3) isolated tests with the known gap shapes proving the verdict is not QUALIFIED while gaps are unexplained; (4) confirm the assessment reads no holdout data; (5) check D1 read cost (one extra stream per hour) against the budget; (6) owner approval before the runner target list changes. Until then the stream stays "assessment pending" and research does not use it.

## Unified dashboard: default switch and final acceptance (2026-12-13, Manila 17:14 onward)

### Changes merged (all with six green required checks)
- PR #71 (ledger), PR #73 (`eba21e6`): live native `STEP_INDEX / DERIV_CTRADER_DEMO / M5` added to `lab_runner.TARGETS` as its own hourly quality target, own dataset key `STEP_INDEX:DERIV_CTRADER_DEMO:300`. `assess()`, the 1,000 qualified-bar minimum, source-gap classes, holdout rules and DISCOVERY_MARKETS are unchanged; no research is scheduled on this stream. Isolated tests: separate target, report keyed separately and never QUALIFIED with an unexplained 50-slot hole (350 stored, 350 assessed, nothing invented), public candles do not leak into the native assessment, native not in discovery.
- PR #72 (`929d45c`): `/dashboard` serves the unified app only when `QUORUM_DEFAULT_DASHBOARD=app`; `/dashboard/home` is the previous home page; `/dashboard/classic`, `/app`, `/advisory`, `/lab`, `/api/*`, OAuth callback and auth unchanged; System tab section "Previous dashboards" links to all four legacy pages.

### Deployment (manual, Cloudflare dashboard editor)
- Bundle at `929d45c`: sha256 `b3b55b86…765d`, 3,913 lines (rebuild from main produced no diff; in-page fetch hash matched before paste; editor showed Ln 3,914). New active version `4865a07e` (previous active `b4ba93fe`, PR #70 bundle `6495dfaf…8588`, remains the rollback target). With the variable unset `/dashboard` was verified to still serve the home page.
- Variable `QUORUM_DEFAULT_DASHBOARD=app` added as a plain-text runtime variable in Production, and deployed. Rollback: delete the variable (instant, no code change).

### Production acceptance (read-only, owner session, ~17:30–17:35 Manila)
- `/dashboard` now renders the unified app with the six tabs; `/dashboard/home` (previous home) and `/dashboard/classic` return 200 with their own content; `/app`, `/advisory`, `/lab`, `/api/health`, `/api/app/summary` return 200.
- All six tabs render production content (no "unavailable" blocks), tab hash routes correct, zero JavaScript errors captured across a full tab sweep, theme toggle works, System shows Healthy with collectors and gateways.
- Native stream: 1,433 stored candles, latest candle about 14 minutes old, "Assessment pending" until the first native DATA_QUALITY job runs. Stored and qualified remain separate; nothing unassessed is shown as qualified.
- Budget level NORMAL (about 1.30M rows read of the 4M soft budget). No secrets in the summary payload.
- Not interrupted: collectors, research runner (current run started 06:35Z on commit 98e9e0e and will pick up the native target at its next restart), daily report, the Dec 14 and Dec 15 scheduled checks.

### Limitations recorded (not changed: interface frozen)
- The native assessment appears only after the research runner restarts on current main (expected by about 11:30Z); a read-only check is scheduled for 11:45Z.
- One cosmetic detail: the native "counted N s ago" label can read "-1 s ago" for a count made in the same second as the page load (clock skew between Worker and browser). Not a data error; fix only if it is confirmed to cause confusion.
- Phone-width production screenshots are emulated (Chrome window cannot go narrower than about 1,260 px); real-device testing not done.
- D1 read cost of the new assessment grows with stored native bars (bounded by `MAX_CANDLES` = 60,000, about 7 months); at present about 1.4k rows per hourly job.

### Completion levels
- Engineering / automated regression / production deployment: complete for the unified dashboard and the native assessment target.
- Operational acceptance, broker verification, dataset qualification, strategy qualification: unchanged and still pending where listed earlier; the native stream is not qualified.
- Interface status: frozen. Further changes only for a confirmed defect.

## SMC / S-R discovery family and native assessment cost check (2026-12-13)

Engineering (PR #76, merged): separate discovery family `smc-sr-v1`, 24 pre-registered Pine candidates (S/R zones with candle patterns and EMA cross, ablations, M15/H1 liquidity-sweep POI, H1-gated hybrids) for XAUUSD, US30 and BTCUSD only. Same gates as every discovery: 1,000 qualified bars, verified spread, parameter neighbours, one holdout look per round with shared multiple-testing penalty, spread and slippage stress, timing and stop-aware nulls. Existing step-discovery pool, spent holdouts and tests unchanged. No orders, no cTrader export. VWAP and volume filters not implemented (no volume in stored candles). Candidate 1 is simplified (order block approximation; conservative entry is a market entry at the structure break).
Strategy qualification: none. XAUUSD about 1,379, US30 847 and BTCUSD 38 qualified bars; most candidates are expected to fail on too few trades until deeper history exists.
Owner source material: the three video links gave no transcript to the fetch tool; the family was built from the owner's written brief.

Native assessment D1 cost (12:15Z check, estimate, not a measured rows_read delta): the hourly native assessment loads about one row per stored native bar, 2,045 bars at bucket 499212, so about 49k rows/day (about 1.2% of the 4,000,000 soft budget). Native history grows about 288 bars/day. Projected daily share: 10% at about 16.7k bars (about 51 days), 25% at about 41.7k bars (about 138 days), 36% at the 60,000-bar cap (about 200 days). Not yet a defect; incremental assessment remains the recommended fix before about day 50.
Separation: the live native feed (DERIV_CTRADER_DEMO) is assessed separately from the public Step Index feed; the only dataset in lab_datasets is the owner-imported native snapshot, and no DISCOVERY_ROUND has run on the live native feed.

## Operational verification and consolidated roadmap audit (2026-12-16 ~01:00Z)

Daily report (item 6): lab_outbox holds 8 DAILY_RESEARCH_REPORT rows, one per UTC day, all DELIVERED, each with a distinct dedupe key; Dec 13, 14, 15 and 16 each have exactly one. No duplicates.
Qualified bars (M5, latest assessment): XAUUSD 1,952 of 3,446 (QUALIFIED_TAIL_ONLY, 3 unresolved); US30 573 of 3,447 (NOT_QUALIFIED, 5 unresolved); BTCUSD 783 of 3,920 (NOT_QUALIFIED, 3 unresolved); STEP_INDEX public 5,732 of 5,732 (QUALIFIED); STEP_INDEX native cTrader 878 of 2,768 (NOT_QUALIFIED, 2 unresolved).
Runner and collectors: lab-runner heartbeat was PAUSED_BUDGET at the check (a D1 quota backoff; Quorum's own reads were 478,602 on the day, so the cause is not shown by Quorum's own counters and is unverified); cloud-market-collector was PROVIDER_COOLDOWN; github-deriv collector ONLINE. Reads per UTC day, Dec 11-15: 2.18M, 1.85M, 2.59M, 2.86M, 2.11M.
Strategy qualification: none. SMC/S-R family (smc-sr-v1) ran Dec 13-16; XAUUSD candidates were rejected for too few trades; US30 and BTCUSD were not qualified.

Completion levels, kept separate:
- Engineering: unified dashboard, native cTrader assessment target, SMC/S-R family (PR #76), ledger updates; daily plain-language report PR #78 open.
- Automated regression: python and node suites green at last merge.
- Production: dashboard default deployed and verified; SMC family reaches the runner on next cycle.
- Operational acceptance: daily report once per day verified; weekend observation recorded (one weekend only).
- Broker verification: not complete. Exness Pro Research strategy waits for the owner's tick size; Premium Fusion metadata unverified.
- Dataset qualification: STEP_INDEX public only. XAUUSD tail only; US30, BTCUSD and native Step Index below 1,000.
- Strategy qualification: none.
External blockers and owner actions: supply tick size/profile for the XAUUSD strategy; decide on deeper XAUUSD/US30/BTCUSD history import; confirm whether the D1 quota is shared with other applications; merge decision for PR #78. Open recommendations: incremental quality assessment before native cost passes about 10% of budget (about day 50), runner restart on main change, gap watcher, GitHub secret scanning, license choice, stale branch cleanup.

## FINAL COMPLETION AUDIT, 2026-12-16 (evidence read from production D1 about 05:00-05:30Z, 13:00-13:30 Manila)

Trading and automated order placement remain disabled. Nothing below promotes a strategy or reuses a spent holdout.

### Batch 1: operational acceptance
| Item | Result | Evidence |
|---|---|---|
| Scheduled checks Dec 13-15 | All four executed; none had to be redone | Dec 13 12:15Z native cost check, Dec 14 00:45Z Premium Fusion diagnostics, Dec 15 00:30Z reopening, Dec 15 03:00Z audit (results in earlier sections of this ledger) |
| Collectors | github-deriv ONLINE, github-news ONLINE, cloud-market-collector heartbeats current, cloud-history-backfill HISTORY_TARGET_REACHED | quorum_workers heartbeats within 10 min. worker-news-collector shows FAILED_HTTP_429 since about Dec 9 (stale; the GitHub news collector replaced it, so this is a stale record, not an outage). USTEC and DE30 stopped by design |
| Native cTrader dataset | NOT_QUALIFIED: 909 qualified of 2,799 stored, 2 unresolved gaps; collector healthy, +288 bars/day | lab_quality_reports bucket 499275 |
| Native vs public separation | Separate dataset keys; native not used by any daily discovery round | only discovery on native data was the owner snapshot (3 rounds, 20 candidates, NEIGHBOUR_FRAGILE 2/5) |
| Reopening and calendar | Observed one weekend; NY17-v1 left unchanged and not accepted on one weekend | AUDIT_LEDGER 2026-12-12..14 section |
| Runner reliability | WORKING AS DESIGNED, BUT RATE-LIMITED BY ITS OWN BUDGET: lab-runner reports PAUSED_BUDGET most of each UTC day | lab_jobs.DAILY_ROW_BUDGET is 1,000,000 rows/day; github-lab-runner used about 1.01M on Dec 15 and 0.81M reads by about 05:00Z on Dec 16; pending DATA_QUALITY/ALERT_CHECK jobs wait until 00:00Z. See defect list |
| D1 consumption | Quorum total reads Dec 11-15: 2.18M, 1.85M, 2.59M, 2.86M, 2.11M (about 37-57% of the 5M free allowance, shared by the whole account) | quorum_read_budget. Native assessment adds an estimated 49k rows/day now, 10% of the soft budget at about day 51, 25% at about day 138 (estimate from stored bar count, not a measured delta) |
| Daily email | One DELIVERED row per UTC day, distinct dedupe keys, 9 outbox rows total, none duplicated or failed | lab_outbox. Plain-language layout (PR #78) merged Dec 16; first use expected on the next report |
| Premium Fusion A/B diagnostics | NOT AVAILABLE: no interpreter diagnostics exist because neither scenario has run | M5 (Exness Pro Research): INSTRUMENT_METADATA_REQUIRED, blocked until the owner records tick size; M15: DATA_NOT_QUALIFIED, 661 of 1,000 qualified. Zero-trade cause cannot be traced without a run. No interpreter defect confirmed |
| Security and holdout protections | Holdouts intact: rl_holdouts has 2 spent rows (BTCUSD, Step Index public), append-only; qualification threshold 1,000; Access enforced; branch protection with six required checks | no weakening in PRs #70-#79 |

### Batch 2: strategy discovery (step-discovery-v1 and smc-sr-v1 combined; cumulative from first round)
| Market | Stored / qualified (M5) | Candidates tested | Passed training screen | Passed holdout | Stress / robustness | Most promising | Main rejection reasons | Demo eligible | Next activity |
|---|---|---|---|---|---|---|---|---|---|
| XAUUSD | 3,478 / 1,984 (tail only; M15 1,264 / 661) | 84 (60 step + 24 SMC) | 1 (step), 0 (SMC) | 0 holdout looks | not reached | none; best neighbour agreement 3/5 | too few train trades (most), train not profitable | NO | next daily round after runner budget resets (00:00Z) |
| US30 | 3,478 / 604 | 0 (data not qualified) | n/a | n/a | n/a | none | DATA_NOT_QUALIFIED (needs 1,000) | NO | same |
| BTCUSD | 3,951 / 814 | 60 (SMC family blocked on data) | 3 | 1 look, rejected | holdout net +2.95%, PF 1.43, neighbours 4/5, but p=0.47 (random entry) and 0.55 (stop-aware): not distinguishable from chance | one trend-style candidate, only exploratory | NOT_BETTER_THAN_RANDOM_ENTRY | NO | same |
| Step Index (public) | 5,763 / 5,763 | 60 step-family (cap reached; FAMILY_EXHAUSTED) | 12 (counts repeat across rounds) | 1 look, rejected | holdout net negative; fails 2-pip spread and adverse-slippage stress; random-entry p about 0.80 | none | NEIGHBOUR_FRAGILE, HOLDOUT_NOT_POSITIVE | NO (execution assumptions provisional) | no new candidates until the family is extended or a fresh holdout accrues |
| Step Index (native cTrader) | 2,799 / 909 | 20 on the owner snapshot only | 1 | 0 | n/a | none | NEIGHBOUR_FRAGILE 2/5 | NO | waits for 1,000 qualified |
Premium Fusion: Quorum has discovered NO improvement to the uploaded strategy, because no baseline or scenario has been evaluated (blocked as above). Experiment counts: 224 training records, 2 holdout records, 224 rejections.

### Batch 3: roadmap classification (summary; detail in the earlier tables of this ledger)
Completed and verified: Access-protected Worker, D1, trading disabled; unified dashboard accepted and frozen; qualification (gap, duplicate, OHLC, staleness) and defect preservation; separate native and public datasets; native cTrader collection and read-back; Step Index cTrader parity (candles 1,152/1,152, signals 859/859); daily report once per UTC day (9 delivered); branch protection and six required checks; discovery holdout one-use and multiple-testing control (2 spent holdouts preserved); SMC/S-R family live in production (rounds ran Dec 13-16).
Implemented, awaiting operational evidence: runner restart and crash recovery, leases and fencing under failure, quota recovery path (budget pause and resume works daily, deliberate failure injection not done), paper engine (0 watches, needs a qualified candidate), Friday close and calendar acceptance (one weekend seen), plain-language report first delivery.
Ongoing autonomous research: daily discovery rounds on XAUUSD, US30, BTCUSD, Step Index; v12 variant workers; native assessment hourly.
External dependency: more clean history for XAUUSD M15, US30, BTCUSD (data accrues daily; gaps reset it); Exness account evidence (spread, commission, margin, sessions, provenance); Deriv swap record; Biquote gaps; TradingView trade list for Premium Fusion parity.
Confirmed implementation defect: none in strategy, qualification or security logic. Operational: runner daily budget (1M rows) is exhausted by about 03-05Z each day, delaying qualification refresh and discovery until 00:00Z. Cosmetic: stale worker-news-collector row is shown as "Needs a look" in every daily report.
Owner action required: record tick size and profile for the Premium Fusion XAUUSD M5 strategy; decide the runner budget (see below); decide on a deeper-history import for XAUUSD, US30, BTCUSD; Exness and Step Index verification items; license choice and GitHub secret scanning.

### Batch 4: defects
No independently achievable defect was fixed in this audit. The runner budget is a safety limit that protects the shared free allowance (Quorum used 1.9-2.9M of 5M/day); raising it, or the larger fix of assessing quality incrementally, changes qualification code or a safety limit and is left to the owner. The stale news-collector record is a status row; clearing it is a data edit, not a code defect.

### Batch 5: readiness decision
Application readiness: READY TO RUN UNATTENDED as a research application, with one known operating limit: the runner pauses on its own budget most days, so qualification and discovery refresh once per day, not hourly. It collects data, qualifies it, tests candidates under the full gates, reports daily and keeps trading disabled. It still needs the owner for the items above. Strategy profitability: NOT ESTABLISHED. Demo eligibility: NONE.

## 2026-12-16 operational optimization and research acceleration

Trading and automated order placement remain disabled. The 1,000,000-row runner cap, qualification thresholds, holdout protections, candidate-family caps and the frozen dashboard are unchanged.

### Batch 2: runner efficiency (measured)
Profile (quorum_query_profile, runner and workers): the dominant read is the full stream reload `SELECT epoch,open,high,low,close FROM quorum_candles ... ORDER BY epoch DESC LIMIT ?`: 1,057,723 rows in 563 calls on Dec 14 and 417,574 rows in 339 calls on Dec 15, plus a second range-load signature (159,338 rows Dec 15). Hourly DATA_QUALITY jobs (33-34 per stream per 36 h, seven streams) each reloaded the whole stream although only about 12 bars had been added since the previous job. No qualification or research calculation was repeated in error; the repeated work was the reload.
Change (code, tests): `load_candles` keeps an in-process cache per backend and stream. Stored bars are immutable (INSERT OR IGNORE; no UPDATE or DELETE of quorum_candles exists), so a later read fetches only bars newer than the last one held, and the cache is rebuilt in full every 6 hours so a later historical repair is picked up within that bound; until then a repaired gap still shows as a gap (fail-closed direction). Returned candles are identical to a full read taken at the same moment (tests compare against a fresh full read at every step).
Measured before and after (test harness, 2,500-bar window, six hourly loads with 12 new bars each): 15,000 rows read before, 2,560 after, 83% fewer. Production effect is a prediction until measured: each runner process still does one full read per stream, and the runner restarts about five times a day, so the expected candle-load saving is roughly 0.3-0.4M of the 1.0M rows/day. Verification step: compare github-lab-runner rows_read for the first full UTC day after deploy with 1,007,238 (Dec 15) and the time at which PAUSED_BUDGET starts.
Not changed: quality assessment still runs hourly on the loaded bars (reads are reduced, calculations are the same); incremental assessment of the gap classification was NOT attempted because it would change qualification code.

### Batch 3: Premium Fusion verification
Registered artifacts: 6f5a1eeb… (M5, XAUUSD, BIQUOTE_AGGREGATE) and e6d315d1… (M15, same source). Strategy name: "XAUUSD Premium Fusion v1.05 | Exness Pro Research". Verified profile on file: XAUUSDm@Exness-MT5Real28/Standard (tick size 0.001, contract 100, volume 0.01-200 step 0.01, server UTC+0). It is a different account type and symbol from the Pro research strategy and is NOT assigned to either artifact.
Zero-trade diagnosis (Dec 14 request), from the Dec 16 train-only scenarios: bars 1,189; entry_calls 1, entry_fills 1; exit_calls 2,266; close_calls 0. One long entry fills early and is never closed. Cause, traced to the original source and the interpreter: the strategy sizes at a fixed 0.01 and exits 75% (TP1) and the remainder (runner). 75% of 0.01 is 0.0075, and the scenarios assume a quantity step of 0.01; the interpreter floors exit quantity to the step (as TradingView rounds), so both exit orders reserve zero quantity and can never fill. This follows from the scenario assumption (UNVERIFIED_ASSUMPTION), not from market conditions. It is not an interpreter defect in fills or conditions; the only gap was that the report did not show the cause. Fix (observability only, trades unchanged): a `zero_qty_exit_bars` counter in the interpreter diagnostics, with tests. Scenarios A and B stay train-only, unverified and non-eligible; no scenario was promoted.
Missing per artifact (both): account profile binding (lab_control strategy_profile:<artifact_id>); the tick size of that profile (instrument:XAUUSD:BIQUOTE_AGGREGATE:<profile>) with provenance and verification status; the real order quantity step and what TradingView quantity 0.01 corresponds to (it is not an MT5 lot); commission, spread distribution, sessions and feed identity for that profile; the TradingView trade list and chart candles for parity. M15 additionally needs 1,000 qualified bars (661 on Dec 16); that is data, not metadata.
Owner checklist (no repeat of completed work; nothing opens a trade): 1) Say which account the research should represent: Exness Pro or the verified Standard account. 2) In MT5 on that account run the existing read-only QuorumSymbolSpec script on its XAUUSD symbol and send the log. 3) Tell me the quantity step you want modelled, or confirm 0.01 lots is the intended size. 4) Optional, for parity: TradingView List of trades CSV and chart candles for the same period, with chart feed and timezone. Quorum then records each as separate append-only evidence.

### Batch 4: remaining broker verification (consolidated)
Reused, not to be repeated: Step Index volume_step, account_specifications and 24 h spread distribution (verified, demo, scoped); cTrader candle and signal parity; rollover and swap formula (Deriv docs and support, consistent); Exness XAUUSDm Standard core contract, rollover and server time.
Still open, Step Index: swap_convention_and_timezone (needs a real swap charge from an existing closed-position history; do not open trades); feed_identity (verdict DIFFERENT, stays UNVERIFIED; native and public remain separate); ctrader_execution_parity and ctrader_sl_tp_numeric_parity (owner cBot run logs); public_api_ctrader_feed_equivalence and symbol identifier (Deriv support). Can be obtained automatically: the authenticated cTrader Open API read-only symbol data (tick size, swap rates, trading schedule) for the native feed; not a substitute for a charged-swap record.
Still open, Exness Standard XAUUSDm: commission, margin and leverage, spread distribution, trade and quote sessions, historical feed identity, uploaded file provenance, swap-rate equivalence with the Pro symbol. Obtainable from Exness official documentation or account terms for the matching account type; the owner should only be asked if the official pages do not state them.

### Batch 1: historical data (investigation; nothing imported)
Existing mechanism: manual, owner-confirmed GitHub workflow `tick-import.yml` (XAUUSD only, at most 6 consecutive finished months per run, candles only kept, provider EXNESS_TICKS_<bid|ask|mid>, no calendar assigned). Exness's tick-history page presents the archive as public bid/ask history for checking pricing and testing ideas; the confirmation phrase is the owner's act, so it was not typed on the owner's behalf. Earlier verification (2026-12-08): XAUUSD archive present 2018-01 to current; US30 from 2021-01; BTCUSD file seen only for 2026-11 (depth unverified). Coinbase Exchange candles: 300 candles per request, granularities include 5 and 15 minutes, history depth not stated by the vendor, gaps where no ticks occurred.
Finding that limits the value of a deep import: imported datasets carry no session calendar, so every weekend and daily-break gap is an unexplained defect and qualification would reach only the stretch after the last unexplained gap. Months of history do not become qualified research data until a provider session calendar with evidence exists for that feed. Exness and Biquote data must stay separate datasets.
Needs the owner: run tick-import.yml for XAUUSD (two runs of six months for 12 months, price convention chosen by the owner); decide whether US30 and BTCUSD should be added to the import allowlist and the 6-month limit raised (a small change, not made); approve work on a calendar for the Exness feed. A static imported dataset gets one discovery round (like the native snapshot), not daily rounds.

### Batch 5: housekeeping
News collector: github-news-collector ONLINE, heartbeat within about 3 minutes; github-news wrote 60 rows and read 82 on Dec 16. The Worker news collector record (FAILED_HTTP_429, last heartbeat about Dec 9) is retained as failure evidence. The daily report now treats a collector record silent for more than 48 hours as an old record ("kept as history; not a current outage") instead of listing it as needing a look, and no longer flags a collector merely because its status text is a working phase (for example a v12 variant or provider cooldown).
Repository security: the repository is public with no license (proprietary by default, unchanged). Secret scanning, push protection, non-provider patterns and Dependabot security updates are all disabled. For public repositories GitHub offers secret scanning and push protection at no cost; enabling them is a repository admin setting for the owner (Settings, Code security). They were not enabled here.

## 2026-12-18 pre-merge corrections, evidence registration, exposure audit

Trading and automated order placement remain disabled. Nothing below activates a paid service, changes repository visibility, or touches the 1,000,000-row cap, the dashboard, qualification gates or spent holdouts.

### A. Incremental candle loading (PR #81)
Each warm read now also re-reads the last 24 bars (CANDLE_TAIL_OVERLAP) and replaces cached copies by timestamp, so a late-arriving or revised recent bar is picked up on the next read and duplicates cannot occur. Tests cover: late bar, revised bar, duplicate timestamps, restart (cold read equals warm read), provider/symbol isolation, incremental equals full read at every step, and rebuild after 6 h. Stored bars are never updated or deleted by the system (INSERT OR IGNORE only), so a historical revision can only come from an owner/repair insert; a bar backfilled deeper than the 24-bar overlap becomes visible at the next 6-hourly full rebuild, and until then the gap stays visible (fail-closed). Qualification can therefore lag a deep backfill by up to 6 h, never report cleaner data than exists. Measured in the harness: 15,000 rows (6 full reads) versus 2,680 (82% fewer). Production measurement of the first full UTC day after deploy is still to be done and will separate github-lab-runner rows from total account D1 usage.

### B/C. Evidence registered (lab_instrument_evidence, 61 rows, append-only, source-dated 2026-12-18)
Separate profiles: XAUUSD@TradingView-DERIV/research (tick 0.01, point value 1; M15 properties incl. default quantity 0.4, initial capital 100,000, slippage 10 ticks = 0.10 price units only if the properties apply to DERIV:XAUUSD); XAUUSDm Exness Standard intended execution profile plus account benefits (swap-free Qualified, instrument coverage and history UNVERIFIED) and dated swap/session observations; US30m and BTCUSDm Exness Standard core specs; Step Index DerivBVI MT5 Real core specs and Demo match. Not registered as verified: MT5 Step Index tick-value "0" readings (superseded by the diagnostic, history kept), actual swap charges, feed identity, commission, historical spread distributions.
Premium Fusion: every input in the owner's capture (UT 10/1.5, EMA 21/55, H1 EMA 50, ADX 18, RSI 14, stop 1.5, TP1 1.3 ATR at 75%, trailing Immediately/3.5, breakeven on, breakout block 50/1.8/1.5/3.5/12/0.55/8/2.0, optional filters off) equals the defaults in the registered M15 artifact e6d315d1 (source hash 9bf23fa6… unchanged). The strategy() declaration says default_qty_value=0.01 and initial_capital=1000; the owner's chart Properties show 0.4 and 100,000, so TradingView's run used the Properties values, not the script's. The interpreter and train-only scenarios used the script's 0.01: an actual mismatch to the owner's M15 setup. At 0.4 the 75%/25% exits are 0.3 and 0.1, which are multiples of 0.01 and do not round to zero, so the zero-quantity-exit finding is specific to the 0.01 scenarios and must not be read as the explanation of every zero-trade result. A scenario using the verified Deriv M15 properties (qty 0.4, tick 0.01) is possible once qualified DERIV:XAUUSD-matched candles exist; none are stored. TradingView quantity is not equated to MT5 lots; Exness volume step 0.01 lot is recorded separately. M5 artifact 6f5a1eeb receives none of this.
Still missing for source-matched research: a candle dataset whose feed matches DERIV:XAUUSD (the stored XAUUSD data is BIQUOTE_AGGREGATE) or matched Exness history with provenance and session calendar (local only); commission and spread for Exness Standard; what TradingView quantity 0.4 means in Exness lots (a modelling decision for the owner); weekday session endpoints; the M5 chart properties.

### D. Historical data compliance
Exness advice (local analysis only) supersedes the import plan: the tick-import workflow is disabled (`if: false`) and the importer refuses to run without an explicit written-permission environment flag; no Exness or US30/BTCUSD cloud import was started or expanded. Audit of copies: D1 holds no Exness or MT5 candle datasets (only the Step Index cTrader demo snapshot and the Quorum collector streams); the repository history has no CSV, archive or database files; two ~300 KB JSON test fixtures (cloud/fixtures/fusion_real*.json) hold about 1,000 XAUUSD M15 bars each of unrecorded origin. Copies outside the repository: this AI workspace holds earlier owner uploads (MT5 CSV exports from 2026-12-02/03, e.g. a Step Index M5 copy and an M15 history study under research/, gitignored and never committed). The eight Dec 18 files were not uploaded to this session; the owner reports a preliminary validation in another AI service, which is the owner's own channel to assess against the Exness advice. Proposed remediation (owner approval needed): delete the workspace copies, keep originals locally, replace the two fixtures with synthetic bars.

### E. Repository exposure audit (read-only; values redacted)
Visibility confirmed PUBLIC. History (331 commits, all refs): no matches for AWS, GitHub, Slack, Telegram, JWT, private-key or generic long-secret patterns; no .env, key, database, spreadsheet or archive files; no files over 500 KB; no Cloudflare account or database id in source. docs/ACCESS_SERVICE_TOKEN.md is documentation only. Public but sensitive-by-nature content: a Python re-implementation of the Premium Fusion v1.05 rules (quorum/agents/ported.py, cloud/rules.mjs), the two owner US30 rule fixtures (.pine, written from the owner's rule text), and the strategy research results; the original Pine source and the owner's private data are not in the repository. Making the repository private would remove that exposure but, on GitHub Free, changes Actions minutes, branch-protection enforcement and secret protection (previously assessed); visibility was not changed and awaits the owner. Native Secret Protection and push protection are enabled by the owner, so no extra Gitleaks workflow was added; Dependabot now has a weekly, grouped, two-PR GitHub Actions config (never auto-merged).

### F. Local Windows feasibility
Local acceptance procedures already exist (docs/LOCAL_ACCEPTANCE.md). Remaining design work (a local-only CSV loader for MT5 exports with broker-specific cost models and a local report, reusing quality, discovery, holdout and Pine modules) was not started in this change; it is the next milestone and uses synthetic fixtures only.

## 2026-12-18 security acceptance, cleanup status, fixtures, local engine
Owner-confirmed GitHub results (2026-12-18): secret scanning 0 open / 0 closed alerts; Dependabot 0 open / 0 closed; Secret Protection, push protection, dependency graph, Dependabot security updates and grouped security updates enabled; GitHub Free retained; zero-dollar budgets retained; repository public temporarily. Zero alerts is not treated as proof of no historical exposure; the independent history audit above stands (no secret patterns, no data files, no large blobs in 331 commits).

Cleanup status. Inventory of restricted copies in the AI workspace: 16 MT5-format candle CSVs among the Dec 2-3 uploads (USA30, USATECH, DEU, BTCUSD, XAGUSD, XAUUSD M1/M5/M15 and a Deriv Step Index M5), and 9 copies under research/offline-study-2026-12/data (gitignored, never committed). Not deleted: the deletion command was blocked by the session's safety classifier, so nothing was removed and no retry by another route was made. The owner's local originals are not touched by any workspace action. Kept: the .ex5 EAs, the economic-calendar CSV, the log file, three small third-party daily-price exports (investing.com format, not MT5), all Pine sources, manifests and the study scripts. Derived artifacts: research/offline-study results*.json hold summary statistics (no candle series) and are tracked in the public repository; they derive from restricted files and are listed for the owner's decision.

Fixtures. cloud/fixtures/fusion_real.json and fusion_real2.json were replaced with deterministic synthetic OHLC (cloud/fixtures/make_synthetic_fusion.py; seeded generator; impossible 2001/2002 start dates; provenance field in the file). Expected signals are regenerated from the Python engine and the JavaScript parity, plan and rule-runner tests pass (7/7). Coverage note: the synthetic data exercises trend entries (118 and 135 signals, long and short, warm-up, plan sides, runner state) but produces no breakout-source signal, whereas the replaced files had 3; breakout logic is covered only by whatever other tests exercise it. Replacing the files does not remove the previous versions from Git history; history removal was not assessed for approval and no rewrite or force-push was made. Four other fixtures also hold real-looking candles of unrecorded origin (all_day_long_real, weekly_dip_real, stepq_real, stepq_real2) and are listed for the owner's decision.

Proprietary inventory (public repo, tracked): Premium Fusion port (quorum/agents/ported.py, cloud/rules.mjs, cloud/xau-v105-rules.mjs), Step Q port (cloud/stepq.mjs), the two owner US30 rule sets (cloud/us30.mjs and tests/fixtures/*.pine), the SMC/discovery family code, and 23 files under research/ (study scripts, market profiles, result summaries). Minimum remediation with no paid service: (1) keep rule logic in D1 (already where strategies are stored) and load it at run time instead of committing it; (2) move research/ and the strategy ports to a private repository (GitHub Free allows private repos; only code is stored, no Actions needed); (3) leave generic infrastructure public or make the repository private later once the Actions allowance is decided. Nothing was moved, published or changed.

Runner production measurement (not yet possible). Baselines (quorum_read_budget): github-lab-runner Dec 14 1,006,021; Dec 15 1,007,238; Dec 16 1,019,443; Dec 17 1,021,782. The runner started at 01:48Z on the pre-cache commit, so Dec 18 is mixed and Dec 19 is the first complete cached day. Separate figures: Quorum total (runner + worker-scheduled ~1.0M + deriv collector ~0.09M + news) was about 2.1M/day on Dec 15-17, against a 5M/day account-wide free allowance shared with other applications; the cap on the runner is its own and unchanged. Deep-revision safety: stored bars are never updated; a deeper backfill reaches qualification and holdout evaluation at the next 6 h rebuild at the latest, and until then the older (fewer-bar, gap-visible) data is what is evaluated, which can only withhold qualification, not grant it. A job that evaluates a holdout re-reads full history only through the cached window; holdout spent markers are in the ledger, not the cache.

Local Windows research engine (quorum/local_research.py, tests/test_local_research.py, docs/LOCAL_WINDOWS_RESEARCH.md): MT5 CSV loader (tab or comma; conflicting duplicates, bad OHLC and out-of-order rows refused), provenance hash, owner-declared server offset, session-aware qualification (explained vs unexplained gaps, 1,000-bar tail minimum, never filled), profile-based cost scenarios (1x, 2x, 3x), discovery via the existing discovery_round with a local sqlite holdout ledger, train-only Pine evaluation with interpreter diagnostics, plain-file reports. No network imports (tested). Not built: local parameter optimisation of Premium Fusion inputs and a local random-entry control beyond those inside discovery rounds. Tested with synthetic files only.

## 2026-12-18 cleanup completed, fixtures completed, local holdout memory
Cleanup: the 25 approved CSV copies were deleted from this AI workspace (13 + 3 candle files among the Dec 2-3 uploads, 9 under research/offline-study-2026-12/data); the first attempt had been blocked by the session's safety classifier and was repeated only after the owner's exact approval, by explicit file names, each checked to be a candle CSV first. Nothing else was deleted. Kept: EAs, calendar CSV, log, three small third-party daily-price exports, Pine sources, manifests, scripts, result summaries. Copies outside this workspace (the owner's own other AI service, GitHub history) are outside Quorum's control; GitHub history holds the earlier fixture versions until a separately approved rewrite.
Fixtures: all six candle fixtures are now seeded synthetic data with a SYNTHETIC provenance field and impossible dates (2001-2003 era): fusion_real, fusion_real2, stepq_real, stepq_real2, weekly_dip_real, all_day_long_real, regenerated by cloud/fixtures/make_synthetic_fusion.py and make_synthetic_rules.py (the old generators that needed real CSVs were removed). Fusion breakout coverage is restored (fusion_real2: 15 BREAKOUT signals, both sides, plus 69 TREND), with a JavaScript test of the breakout stop multiple and plan sides. Parity tests were not weakened; all JavaScript parity tests pass. tests/test_synthetic_fixtures.py checks provenance labels, impossible dates, exact regeneration, breakout presence, and that no production module reads the fixture folder; production datasets only accept real-provider streams and FIXTURE_ symbols are kept out of discovery. Partial exits, stop losses and trailing are covered by the existing walk and interpreter tests and by the plan-side assertions; no new real-data tests were added.
Local engine additions: research-pine command (existing research_round: input optimisation, bounded mutations, neighbour robustness, one-use holdout, random-entry, double-cost stress), canonical ledger key so renaming files or profile labels cannot reopen a spent holdout, bar fingerprints so relabelling the symbol is refused, durable sqlite memory that survives restarts (tested: restart, renamed labels, repeated import, symbol relabel). A spent holdout needs 200 fresh bars. Premium Fusion input optimisation reuses pine_lab.optimize_inputs inside research_round.
Strategy-source access: every /api/lab/* route requires the owner's Cloudflare Access token (automation tokens are accepted only for three outbox/report paths); /api/strategy/* and /api/home require the owner token. Not verified against the live deployment (this session's network allowlist blocked the Worker host), so the verification is by code review and the existing tests only. Note: cloud/strategies.mjs embeds Pine text for the built-in US30 rules and is public in the repository.
Worker reads: the query profile table records the Python runner only; the Worker's ~1.0M reads/day cannot be attributed to operations from it. No change was made; the next step would be per-operation counters in the Worker's own budget log. December 17 runner top reads: full stream reload 459,339 rows (361 calls), range reload 151,966 (105), window reads 94,928 (698). December 19 measurement is pending (first complete UTC day).

## 2026-12-18 PR #83 merged; final acceptance items
PR #83 was squash-merged (d24691b) after all six required checks passed on the final commit. Recorded as completed: 25 approved restricted CSV copies deleted from the AI workspace (owner's local originals preserved; other copies outside this workspace are outside Quorum's control); all six candle fixtures replaced with deterministic synthetic data; Fusion breakout coverage restored; 642 Python tests and 299 JavaScript tests passed on the merged change; local bounded Pine research implemented (research-pine, existing research_round); persistent holdout protections tested (restart, renamed files, renamed labels, repeated imports, overlapping windows, symbol relabelling); random-entry control and double-cost stress run inside the existing rounds.

Correction to earlier runner-efficiency attribution. The query-profile table (quorum_query_profile) is written only by the Cloudflare Worker, not by the Python runner. The large profiled reads (December 17: full-window candle read 459,339 rows in 361 calls; range read 151,966 rows; window reads 94,928 rows) are the Worker's own rule evaluation (cloud/rule-runner.mjs, one window of up to the rule's bar count per new candle per rule), not the runner's candle reload. The incremental cache merged in PR #81 therefore applies to the Python runner's own reloads, whose consumption was never profiled; its saving is measured only in the test harness (15,000 to 2,680 rows) and no production saving may be claimed until December 19 is measured, with the Worker's profile read separately. The earlier statements in this ledger that tied the profiled reload to the runner should be read with this correction.

Worker read attribution (implemented, bounded, not yet deployed or measured). Per-category counters (operation, table, shape, e.g. select:quorum_candles:newest_window) tagged by source (http or scheduled); parameters, candle contents and personal data are never recorded; at most 60 categories in memory, 10 written per hour, in the existing quorum_query_profile table as CAT|source|category rows (no schema change; a missing table is ignored). Expected cost about 240 small writes a day against roughly 1.0M reads. Findings so far without new data: the rule evaluator already skips unchanged data, and on each new closed candle reads the rule's whole window again because its indicators are recursive; that is the repeated full-history read. No optimisation is proposed or made until the counters confirm which categories dominate; budgets are unchanged.

Local Windows engine ready for owner installation: docs/LOCAL_WINDOWS_RESEARCH.md now lists the software, folder layout, install, a made-up-data self test with the network blocked inside the program (also tested), CSV qualification, Pine evaluation, bounded research-pine, reports and holdout memory. Acceptance tests: offline smoke run in a subprocess plus a proof that the block really blocks connections; holdout reuse refused for restart, renamed file, renamed label, repeated import, overlapping windows and relabelled symbol. Not claimed: operation on the owner's Windows machine (not run there).

Proprietary protection: docs/PROPRIETARY_SEPARATION_PLAN.md holds the exact inventory, dependency map and ordered plan (cloud/strategies.mjs first). Nothing was moved or published; no history rewrite; visibility unchanged. Live authenticated access check: not possible from this session (the Worker host is outside its network allowlist); code review shows owner authentication on all lab and strategy routes.

## 2026-12-18 owner decisions after PR #84
- PR #84 merged as 278318a (six required checks green on 153e802). Deployed to production on 2026-12-18 05:44:29 UTC (13:44 Manila) by the owner's connected agent, verified from that agent's report, not by this session: source commit 278318a20ffa64b1608a8d38ced24b0221923c00; Worker quorum-ai version 78, version ID dc29e8ec-4ee8-4687-9cad-5bc419bcada7, deployment ID 4ea51b12-2aa9-4aa8-b7fa-3f83221181a4, 100% traffic; previous rollback version 60265a6a-a3be-4ff1-bb81-fdb3fee403dc; all 11 bindings and the logging configuration preserved; D1 Time Travel bookmark 000000c2-000009a8-00005145-51845c5e6ee400a612e3e5ee0a1c1cd5; bundle SHA-256 e3aa39d6b9060e1ada3a0c5249f68b930e66fd4e22826a96b13fd9f6ff247857. The package included four modules (worker.single.mjs, ctrader.mjs, research-v12.mjs, v12-acceptance.mjs). No production saving is claimed; the first complete measurement window is 2026-12-19 00:00 UTC to 2026-12-20 00:00 UTC.
- Separation architecture approved in principle, no migration approved: fail-closed private modules, non-production stubs, equivalent tests for private code, deploy credentials unavailable to untrusted pull requests, no private bundle in the public repository, no restricted data or derived results to another service without permission (docs/PROPRIETARY_SEPARATION_PLAN.md sections 5-9).
- Premium Fusion profiles: primary research timeframe M15; intended execution profile Exness Standard XAUUSDm; DERIV:XAUUSD TradingView M15 properties preserved separately (initial capital 100,000 USD, default quantity 0.4, slippage 10 ticks, tick 0.01); M5 kept separate; TradingView quantity is not Exness lots. A 0.04-lot scenario may be tested only to check exact 75%/25% partial exits (0.03 and 0.01 at step 0.01); it is not an approved position size. Exness data local only; Deriv files unprocessed; costs and session endpoints are explicit owner-evidence assumptions, none fabricated.

## 2026-12-18 online-first decision, merges and deployment
Owner decision: the autonomous online Quorum AI application is the priority. Offline/local research is ON HOLD: the engine, tests and documentation are preserved, the Windows smoke test is removed from the mandatory owner acceptance checklist, and local research is an optional capability awaiting owner acceptance (not a completed test). Python 3.12.10 is installed on the owner's computer for possible future use. No further offline development unless requested.

Verified merges and deployment (verified by the owner's connected agent; the HTTP records below were read by this session):
- PR #85 squash-merged 43c5c83c13e469d1c625e7bd5105ffd6e31c6fa2 (separation plan revisions, ledger).
- PR #86 squash-merged 307a577bf41c0505b27805b3ab371dc42c92757c (HTTP category counters flush), deployed as Worker version 79, version ID 3479500a-06b6-4280-9163-d939dae8267e, deployment ID d6b353ed-8981-4189-9502-2d1b27cc410f, 2026-12-18 07:33:31 UTC, 100% traffic, four module SHA-256 checks passed, all 11 bindings preserved, runtime configuration unchanged. Rollback version dc29e8ec-4ee8-4687-9cad-5bc419bcada7 (version 78). D1 Time Travel bookmark 000000c3-00000242-00005145-7fea56e595ac9fcf0c035133c8d5a789.
- PR #87 (runner counters by job category) is open with corrections for ambiguous-success double counting (writes are at-most-once, never retried), bounded pending buckets and a failure cut-off; not merged.

Verified after version 79: `quorum_query_profile` holds 12 `CAT|http|…` rows (for example select:lab_jobs, select:quorum_candles:count, select:lab_quality_reports), each only a category label, call count, row count and timestamp. They are partial and best effort (top 10 per flush, lost on instance eviction), so they rank categories but do not reconcile with the `worker-http` total.

Measurement caveats for 2026-12-19 00:00 UTC to 2026-12-20 00:00 UTC: complete for the account, Worker and runner totals in `quorum_read_budget` and for the scheduled categories (live before the window). HTTP categories are complete from 07:33 UTC on Dec 18 but best effort. Runner per-job-category counters exist only after PR #87 is merged and a runner run starts; if that is after 00:00 UTC on Dec 19 they are incomplete for Dec 19 and the next complete UTC day is their first full-day comparison. No production saving is claimed.

Work separation:
- Mandatory online requirements (open): merge and observe PR #87; maintenance-backlog starvation (see docs/RUNNER_BUDGET_INVESTIGATION_2026-12-18.md) resolved only after measurement; production acceptance checks (dashboard, owner authentication, collectors, cTrader read-only, runner reliability, discovery scheduling, Strategy Evolution Lab, daily report delivery and deduplication, discovery alert eligibility, budget enforcement, failure recovery, disabled trading) completed together with the owner's connected agent; online acceptance is not declared complete until they pass.
- Optional offline capabilities: local Windows research engine (implemented and tested in CI; not accepted by the owner; on hold).
- External provider dependencies: authorized, properly identified online data for Premium Fusion M15 (DERIV:XAUUSD matched data or another verified source) and for Step Index; Deriv permission for exported historical files (unprocessed); Exness restricted exports are not to be uploaded to cloud or AI services.
- Essential owner actions: decisions on the proprietary separation sequence; Premium Fusion cost and session evidence for any online dataset; the GitHub private Actions allowance figure.

## 2026-12-18 PR #87 and #88 merged
PR #87 squash-merged 1ee44ce92ec46938db2ee1c5da9882450d933161 (runner counters by job category, at-most-once writes, bounded pending buckets) and PR #88 squash-merged 504bfc0626ea277f04d8e2209f4ede0edbe350d4 (ledger, starvation analysis), both verified by the owner's connected agent with six green checks; Worker version 79 remains active at 100%. The runner table `quorum_runner_profile` did not exist in production at 08:20 UTC (the runner creates it at its next start; a restart run was queued by GitHub at 07:19 UTC and had not started). The Dec 19 per-job-category runner counters are therefore complete only if that run starts before 00:00 UTC on Dec 19; otherwise Dec 20 to Dec 21 is the first complete day for them. Proposals added (not implemented): docs/SCHEDULING_PROPOSAL.md (protected capacity shares, borrowing, superseded-not-deleted maintenance), docs/ONLINE_DATA_SOURCE_REVIEW_2026-12-18.md, and the separation verification checklist and sequence.

## 2026-12-18 runner status and verification evidence (PR #89 merged d9f383922bea7a0dad7881b888ccfa66e2c08780)
CI-verified (GitHub checks, owner agent): PRs #85 to #89 merged with six green checks each; Worker version 79 deployment verified by the owner's connected agent.
Production-verified by this session through read-only D1 queries: 12 `CAT|http|…` rows after version 79; scheduled category rows; budget rows by source. Not yet verified in production: runner per-category counters (table `quorum_runner_profile` absent at 08:55 UTC).
Runner status at 08:54 UTC: the run that started the active research process (id 50204238771, checkout of commit 480ffc3, created 01:48 UTC, its research job began 04:24:37 UTC) is still running and idle on the daily budget; its loop and job timeout end it at about 09:14 UTC (loop) and no later than 09:44 UTC. A scheduled run (id 50247158349, source commit 278318a, created 07:19 UTC) is pending behind it in the single-run concurrency group; 278318a does not contain PR #87, so that run alone would not create the diagnostics table. The runner's own restart job dispatches a new run from the head of `main` (d9f3839, which includes PR #87) about four minutes after the research job ends, and that newer pending run replaces the older pending one, as the two cancelled runs at 04:24 and 04:25 UTC show. No manual start was made. The expected first run with the table is therefore at about 09:20 UTC; this is to be confirmed, not assumed.


## 2026-12-23 final completion execution (Batches 1, 2, 8)

Baseline: public main e2ca514 (PR #107, US30 stretch-fade paper test, merged 17:51 Manila). Production Worker modified 09:52:24Z (17:52 Manila), one minute after that merge: the deployed version must be recorded by the deployer; the earlier rollback target 219809bf predates #107.

Batch 2 (read efficiency), IMPLEMENTED, tested locally, NOT DEPLOYED:
- Route and caller-class diagnostics (`ROUTE|route|caller` rows in `quorum_query_profile`; allow-listed routes, header-presence classes only; no identities, tokens or parameters).
- Lab and app summaries: live job statuses by index, lifetime DONE total cached 600 s; latest rounds read per kind from the end of a new additive index `lab_jobs_kind_updated` (created idempotently by the runner; rollback `DROP INDEX`); latest quality report read per enabled dataset by primary-key seek (also fixes a display defect: datasets whose newest report was not in the globally newest bucket were omitted).
- Latent defect fixed: the native stored-count cache keyed on a per-request wrapper and returned `hit.v` (undefined) on a hit; it now keys on the raw handle and returns the cached value.
- Classic dashboard page polls politely (hidden tab, no overlapping loads, exponential back-off on failure).
- Savings are NOT yet measured in production. Verification plan: after deployment compare `ROUTE|` rows and `quorum_read_budget` on a comparable workload; synthetic tests only prove identical output and fewer rows per call.

Batch 8 (alert path), IMPLEMENTED, tested locally, NOT DEPLOYED:
- `rl_alerts` creation is explicit and idempotent (`research_alerts.ensure_schema`), run by every alert check; a failure raises `AlertPathError`, the job fails visibly after the daily report and mail delivery still run.
- Owner policy enforced in code: VERIFIED_RESEARCH_DISCOVERY is recorded, not sent; DEMO_REVIEW_ELIGIBLE needs verified execution evidence for its instrument (all instruments now fail closed when unverified or unresolved) and a complete manual demo package (`quorum/demo_package.py`), otherwise it is blocked and counted in the job result.
- Isolated synthetic drill (`tests/test_alert_pipeline.py`) covers schema, failure visibility, policy, package completeness, dedupe, retry and dead-letter, and email rendering; it cannot send mail or create production evidence.
- Test changes that encode the old policy were updated deliberately (documented in the PR); no test was deleted or skipped.

## 2026-12-28 — Master Directive V2 execution (checkpoint 1)
Baseline: public main 41d1584 (includes #101-#111); private branch prep/private-package 2a1678c (private main still the initial commit 98d3594); production version per ChatGPT 43b343b6 (not verified by me). Open: #82 (untouched), #109, #112, #113.

| Item | Class | Evidence | Where |
|---|---|---|---|
| Batch 2 read diagnostics, hot-query fixes, polite polling | IMPLEMENTED BUT UNVERIFIED (production effect unmeasured) | #109, JS/py tests, synthetic read counts | PR #109 |
| Batch 2 query-cost regression guard (no candle self-join, bounded reads) | IMPLEMENTED BUT UNVERIFIED | `cloud/query-cost-guard.test.mjs` | PR #113 |
| Batch 10 explicit alert schema, owner-notification policy, demo package | IMPLEMENTED BUT UNVERIFIED | `tests/test_alert_pipeline.py` | PR #109 |
| Batch 9 eligibility withdrawal (REVIEW_ELIGIBLE -> SUSPENDED) | IMPLEMENTED BUT UNVERIFIED | `tests/test_pine_paper.py` (new test) | PR #113 |
| Batch 4 six paper tests: integrity review | PARTIAL | 3 defects fixed (isLive, lifetime stats, durable errors), 5 behaviours characterised, 2 by code review only | PR #113, docs/SEMANTIC_CHANGE_REGISTER.md |
| Batch 13 restricted-derived text removed from current tree | IMPLEMENTED BUT UNVERIFIED (owner review) | grep clean of the figures; JS 366/366, py 834 OK | PR #112 |
| Batch 13 history exposure, `advisory-evidence.sql` / D1 rows | EXTERNALLY BLOCKED (owner/legal decision) | docs/DATA_RIGHTS_NOTE.md | - |
| Batch 8 semantic changes to frozen strategies | AWAITING OWNER APPROVAL | none activated | register |
| Batches 3, 5, 6, 7(Lab E2E), 11, 12 (health, failure injection), 14, 15, 17 operating guide refresh | MISSING for this execution | see continuation checkpoint in the report | - |

## 2026-12-28 checkpoint 2 (branch batch7/eligibility-withdrawal, tested commit 92b4348)
| Item | Status | Evidence |
|---|---|---|
| Full Python suite | 908 tests OK (1 skipped) | run on 92b4348 |
| Full JavaScript suite | 420/420 | `node --test cloud/*.test.mjs cloud/collector/*.test.mjs` on 92b4348 |
| Semantic fingerprint `sfp-1` wired into the research lineage | Done | tests/test_duplicate_hypotheses.py (20) |
| Stale concurrent write reopening a closed paper trade | Defect found and fixed | interleaved test failed first, passes after |
| Withdrawn eligibility counted as demo-eligible on the dashboard | Defect found and fixed | cloud/lab.test.mjs |
| Lab lifecycle acceptance (immutability, mutations, comparison, withdrawal, retirement, interrupted recovery) | Done | tests/test_lab_lifecycle.py |
| Private runtime execution / removal continuity / isolation | Done | tests/test_private_runtime.py (14) |
| Gold, US30 gap deterioration | Cause established; evidence rows NOT applied (owner decision) | docs/GOLD_QUALIFICATION_DETERIORATION.md |
| GitHub Free environments | Verified: public repos only | private repo PRIVATE_RUNNER_INTEGRATION.md |
| Not done yet | Release rebuild on final main, workerd validation, rollback rehearsal, leak scan, cross-engine registry, vta in removal tooling, 19-row provenance classification | all wait for merges or owner decisions |

## 2026-12-28 checkpoint 3 (branch batch7/eligibility-withdrawal; exact tested commit recorded below when the full run completes)
Status vocabulary: VERIFIED (test evidence on a named commit) / IMPLEMENTED-UNVERIFIED / PARTIAL / DEFECTIVE / MISSING / EXTERNAL / AWAITING-OBSERVATION.

| Item | Status | Evidence |
|---|---|---|
| Shared hypothesis registry (identity, reservations, claims) enforced at experiment registration, holdout access, promotion, discovery look count | VERIFIED | `tests/test_governance.py` (18), `cloud/governance.test.mjs`, `tests/test_governance_migration.py` |
| Governance fails closed when tables are missing (Worker promotion refused, dashboard banner, collection untouched) | VERIFIED | `cloud/governance.test.mjs` unmigrated test; app banner |
| Additive migration: ordering, interruption/resume, idempotence, rollback (drop restores old schema) | VERIFIED in isolation | `tests/test_governance_migration.py` (8). NOT applied to production (owner approval) |
| Multiple-testing control qp-2 at the Lab holdout gate (Sidak over cross-engine family, sign-flip test, versioned, read-only reassessment) | VERIFIED (synthetic) | `tests/test_multiple_testing.py` (7) incl. family-wise error demonstration |
| Lab acceptance through the real runner incl. complete package | VERIFIED | `tests/test_lab_acceptance.py` (3). Found and fixed: passed challengers were not stored (package lacked rules) |
| Dashboard: lineage, governance banner, MTF integrity warnings | VERIFIED for these elements; full tab-by-tab audit PARTIAL | `cloud/lab.test.mjs`; remaining tabs not re-audited in this pass |
| Paper integrity: 9 investigations | 4 reproducible by test (1,2,4,9 per register), rest code-review; no semantic change activated | `docs/PAPER_EXECUTION_EVIDENCE.md` |
| Failure injection: registry unavailable/corrupt, missing schema, interrupted claims, private package missing, quiet crash | VERIFIED | matrix + tests |
| Private package expanded inventory, leak audit of vta files | PARTIAL: inventory and audit tool run; removal tooling regeneration waits for final merged main | private repo docs |
| Private runner GitHub Free analysis and activation procedure | DONE as analysis; activation EXTERNAL (owner decisions) | private `PRIVATE_RUNNER_INTEGRATION.md`, workflow lint |
| Advisory-evidence provenance (19 rows) | CLASSIFIED provisionally; 3 rows need owner evidence | private `ADVISORY_EVIDENCE_PROVENANCE.md` |
| Gold qualification (calendar evidence) | EXTERNAL: no PRIMARY closure/reopen times; SQL unapplied | `docs/GOLD_QUALIFICATION_DETERIORATION.md` |
| Final integrated release (merged main, workerd, rollback rehearsal, production migration, 14-day observation) | MISSING/EXTERNAL until PRs merge and the owner approves | - |

Test evidence for checkpoint 3: full Python suite 945 tests OK (1 skipped) on tree 86f9464; after it only `quorum/lab_runner.py` (quiet crash hook) and one test changed, verified by the focused run (`test_private_runtime`, `test_lab_acceptance`). Full JavaScript suite 429/429 on the same JS tree. This is NOT final integrated acceptance: that must be rerun on the merged main.

## 2026-12-28 checkpoint 4 (qp-3)
- Scientific policy: qp-2 measured anti-conservative under serial dependence (13.7% to 22.3% false positives at nominal 5%) and replaced by qp-3 (autocorrelation-adjusted effective-n t-test + Bonferroni over cross-engine looks); measured size <= 3.7% in all simulated scenarios; alternatives measured and not adopted; limits documented in `quorum/governance.py`. Status: VERIFIED by simulation on synthetic dependent data; real-data validity AWAITING OBSERVATION; promotion blockers remain where the documented limits apply.
- Advisory evidence: 19 unique rows reconciled (15 restricted-derived, 3 uncertain, 1 owner-created); the earlier 14 was an arithmetic slip (private repo `docs/ADVISORY_EVIDENCE_PROVENANCE.md`).
- Paper integrity: all 9 investigations have reproducing tests; classification recorded; no suspicion remains code-review-only.
- Private workflow draft: actions pinned to commit SHAs resolved 2026-12-28 (re-verify at activation).
- Tested: full Python 950 tests OK (1 skipped) on tree 35ea702; full JavaScript 430/430 after the dashboard commit (tree = branch head minus docs). Not final integrated acceptance.

## 2026-12-29 checkpoint 5: reconciliation with actual test evidence
Exact tested commit: `2f241fa` (branch batch7/eligibility-withdrawal). Full Python suite: 961 tests OK (1 skipped). Full JavaScript suite: 431/431. Failure-injection subset re-executed on this tree: 12 Python (quota backoff, budget exhaustion, outbox dedupe/retry/dead letter, retry backoff and dead letter, crashed-runner recovery, mid-round crash, lease-expiry restart, stale and superseded workers, unknown state, unqualified data) OK; 68 JavaScript (gateway, Deriv backoff/429, gap repair, paper integrity, collectors, governance) OK. This is NOT final integrated acceptance (merged main, workerd, rollback rehearsal, leak scans on the final release are still to run).

| Item | Status |
|---|---|
| qp-3 (effective-n t + Bonferroni) | VERIFIED by simulation on synthetic dependent data; real-data behaviour AWAITING OBSERVATION |
| qp-3 documented limits as blockers (SMALL_SAMPLE, NEGATIVE_SKEW, HIGHER_ORDER_DEPENDENCE) | VERIFIED (`tests/test_multiple_testing.py`, 17 tests); outside-Quorum exploration is a human gate (cannot be machine-checked) |
| Frozen paper-strategy defects cannot reach qualification | VERIFIED structurally (`tests/test_vta_isolation.py`, 8 tests: no read/write path between rule/VTA tables and qualification, governance, lab or alert code; summaries never promotable; unreliable flags exist) |
| Dashboard tab-by-tab audit | DONE as source and data-contract audit (`docs/DASHBOARD_ACCEPTANCE_AUDIT.md`); 3 presentation gaps fixed; authenticated visual pass is the owner's (PARTIAL until then) |
| Failure injection: provider outage, 429, quota, notification failure, interrupted/duplicate/expired lease, corrupted state, registry and schema failures, private package missing | VERIFIED by executed tests listed above; live-provider injection and GitHub workflow disablement cannot be simulated (EXTERNAL) |
| Private runner security | DECISION DOCUMENT prepared (private repo `PRIVATE_RUNNER_SECURITY_DECISION.md`); activation EXTERNAL: owner chooses option B (drain mode, cost unmeasured) or A (residual risks); no credential provisioned |
| 19 advisory-evidence classifications | PRESERVED unchanged (15 / 3 / 1) |
| Calendar SQL | UNAPPLIED |
| Frozen strategy semantics | UNCHANGED (no rule, indicator, risk or execution change; all changes are governance, flags, display) |
| PR integration, final release, workerd, rollback rehearsal, production migration, 14-day acceptance | MISSING / EXTERNAL until ChatGPT merges #109 and #112 and the owner authorises the cutover steps |

## 2026-12-29 checkpoint 6: Option B drain-mode runner prepared (inactive)
Owner decision 2026-12-29 04:24 Manila (2026-12-28 20:24 UTC): private-repo scheduled drain runner, two-hour interval, implementation and isolated testing only.

| Item | Status |
|---|---|
| Bounded drain invocation (time, jobs), clean exit, durable run record, fenced exactly-once resume | IMPLEMENTED and VERIFIED in isolation (`tests/test_drain_runner.py`, 11 tests) |
| Concurrency guard, monthly self-limit (cap 1200 estimated minutes), no research when run history is unavailable | IMPLEMENTED and VERIFIED in isolation |
| Stop reasons: governance unavailable, D1 budget, crash/interrupted, private package unavailable | IMPLEMENTED and VERIFIED end to end through `main()` (exit 3, one PRIVATE_UNAVAILABLE record, nothing claimed) |
| Dashboard classification (`runnerHealth`, 9 states plus legacy fallback; silent schedule never healthy) | IMPLEMENTED and VERIFIED (6 JS tests); real-data behaviour AWAITING OBSERVATION |
| Private-repo workflow example (inert, pinned SHAs, least privilege, no artifacts/cache) | PREPARED; lint 11 tests in the private repo; NOT ACTIVE |
| Actual account allowance, billed minutes, unattended reliability, GitHub schedule delay | UNVERIFIED / EXTERNAL; measured only by the separately authorized 7-day trial |
| Activation, credentials, trial, deployment, migration | NOT DONE (owner-only); procedure in private `docs/DRAIN_RUNNER_ACTIVATION.md` |
Existing market-data collection and Worker paper-observation schedules are unchanged. Frozen semantics, qp-3, the 19 classifications and the unapplied calendar SQL are unchanged.

### Checkpoint 6 addendum: drain-runner verification gaps (2026-12-29)
| Gap | Result |
|---|---|
| Private-package-unavailable, end to end | VERIFIED (`tests/test_drain_runner.py::Gaps`) |
| Heartbeat and duplicate protection over a 40-minute run | VERIFIED with a simulated clock: heartbeat gaps stay under the 1200 s stale threshold and a duplicate invocation at every job boundary is refused (ALREADY_RUNNING). Limit: a single job cannot renew mid-execution, so the invariants STALE_AFTER 1200 > job limit 600 + heartbeat 300 and lease 900 > job limit 600 are asserted instead |
| Stale-run recovery | VERIFIED: a killed run is reaped by the next run (INTERRUPTED/STALE_HEARTBEAT), its minutes counted at the worst case, its held job resumed once after lease expiry (attempts 2, one DONE) |
| Monthly cap vs next invocation and overhead | FIXED and VERIFIED: the earlier cap checked only past usage and billed minutes ignored workflow overhead. Now billed = ceil((loop + 90 s overhead)/60), a run starts only if past estimate + its own worst case (47 min at LOOP_MINUTES 35) fits, and unfinished runs count at the worst case. Loop bound lowered 40 to 35 so loop + one job + overhead (46.5 min) fits the 50-minute hard timeout |
| GitHub billing controls | PRESERVED as a separate MANDATORY activation gate (private `docs/DRAIN_RUNNER_ACTIVATION.md`, lint-enforced); the runner's cap is explicitly not a billing control |

## 2026-12-29 checkpoint 7: independent code review corrections (findings 1-7)
Exact files and regression evidence are in `docs/REVIEW_FINDINGS_2026-12-29.md`. Commit 36618ed on `batch7/eligibility-withdrawal`. Reconciliation with #109/#112 and full CI remain pending their merge.

## 2026-12-29 checkpoint 8: final-1 release evidence and cutover package (docs only)
Public main `3d425b5`; private build `c477d1b`; bundle `96996b39…e987`; manifest pin `9b8890c3…7602`. Evidence: `docs/RELEASE_EVIDENCE_final-1.md`. Procedures: `docs/FINAL_CUTOVER_PACKAGE.md`, `docs/PROPRIETARY_REMOVAL_APPROVAL_PACKAGE.md`.

| Item | Status |
|---|---|
| Post-merge regression on `3d425b5` (Python 1003 OK / JS 447) | VERIFIED (build workspace) |
| Real workerd, Windows, Wrangler 4.177.0: 24 passed, 0 failed | VERIFIED (owner-executed) |
| Isolated upload rehearsal: remote SHA-256 equals local, 11 ms startup, temporary Worker deleted and absence verified | VERIFIED (owner, ChatGPT) |
| Production `43b343b6-…` unchanged, 100% traffic | VERIFIED (ChatGPT) |
| Rollback rehearsal (isolated) | VERIFIED |
| Production rollback scope, configuration-preserving deployment method, migration verification, credential and $0 billing checklist, dashboard acceptance, 7-day trial (20% billing tolerance) and 14-day acceptance | PREPARED, NOT EXECUTED |
| Proprietary removal approval package | PREPARED, NOT EXECUTED |
| Governance migration, deployment, credentials, schedule, trial, authenticated dashboard check, 14-day acceptance | OWNER-ONLY, NOT DONE |
| Gates (G1 migration and deployment, G2 post-deployment acceptance, G3 trial GO, G4 trial acceptance, G5 14-day acceptance, G6 removal) | defined in `FINAL_CUTOVER_PACKAGE.md` section 0; none satisfied yet |
| Seven-day trial authorization request | PREPARED (`TRIAL_AUTHORIZATION_REQUEST.md`); trial NOT approved, NOT started |
| Production recommendation | NO-GO until G1 prerequisites are met |

## 2026-12-29 checkpoint 9: governance migration resolved, deployment method decided, readiness classification
Production inspected read-only (2026-12-29): none of `rl_identity`, `rl_reservations`, `rl_exp_claims` exists. Defect found and fixed in PR #115: `cloud/governance-schema.sql` created only `rl_identity` and its index (no append-only triggers, no runner tables), contradicting the Python ledger and the governance map. Governance map corrected (UNMIGRATED refuses promotion; qp-3 section added). Bundle and manifest unchanged (the SQL is not bundled).

| Item | Classification |
|---|---|
| Release identity final-1 (bundle `96996b39…e987`, manifest `9b8890c3…7602`, public `3d425b5`, private build `c477d1b`) | VERIFIED COMPLETE (hashes also checked by ChatGPT) |
| Regression and runtime: Python 1003, JS 447, private 53 / 22, Node runtime 33, Windows workerd 24/0 | VERIFIED COMPLETE (re-executed 2026-12-29 in the build workspace; workerd and upload rehearsal executed by the owner) |
| Seven review corrections, frozen semantics, qp-3, notification eligibility and withdrawal, data-rights guard, drain runner, read-budget protections, dashboard unavailable-data handling | VERIFIED COMPLETE (covered by the full suites above) |
| Governance migration SQL (complete additive set), isolated migration, interruption, idempotency, fail-closed tests | VERIFIED COMPLETE in isolation and on a throwaway real D1 database (14 objects, idempotent, triggers fire, old rows intact; database deleted); PR #115 awaiting merge. Wrangler `d1 execute --file` path and production application: AWAITING OWNER AUTHORIZATION (T1, G1) |
| Configuration-preserving deployment method | IMPLEMENTED BUT UNVERIFIED (script tested against a local mock only; Cloudflare behaviour proven only by test T1 and the before/after snapshot) |
| Rollback and recovery procedure (version, configuration, database, schema kept distinct; Time Travel limits documented) | PARTIAL: documented; version rollback and snapshot comparison are not rehearsed on Cloudflare (owner T1 covers the snapshot and upload path) |
| Production snapshot of bindings, secrets (names), cron, routes, Access | MISSING (needs owner checkpoint 1; the connector cannot read them) |
| Authenticated dashboard acceptance | AWAITING OWNER AUTHORIZATION (after deployment) |
| Credentials, $0 billing evidence, private runner activation, 7-day trial | AWAITING OWNER AUTHORIZATION |
| 14-day operational acceptance | AWAITING GENUINE OBSERVATION |
| Gold parity, calendar evidence, terminal evidence re-recording | EXTERNALLY BLOCKED |
| Proprietary source removal | AWAITING OWNER AUTHORIZATION (prepared, not executed) |
