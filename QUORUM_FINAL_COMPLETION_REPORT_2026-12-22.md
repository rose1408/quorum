# Quorum AI: consolidated completion report (Tue 2026-12-22, Manila / UTC stated per item)

Advisory and paper-only. No order placement exists or was enabled. No merge, deployment, budget change, restricted import, holdout reset or trading activation was performed by me. PR #82 untouched.

## 1. Pull requests awaiting ChatGPT review (not merged)

| PR | Final head | Changed | Tests | Required CI | Status |
|---|---|---|---|---|---|
| #95 early exhaustion (Step Index, both families) | `9b273d3a61718057d6d4b3533400763728195e5a` | step_discovery.py, lab_runner.py, tests/test_exhaustion_precheck.py, docs/STEP_INDEX_REGIME_FAMILY.md | 720 pass, 1 skipped | 6 of 6 passed | IMPLEMENTED, AWAITING REVIEW |
| #96 email collector wording | `fc6bc1f3a2d90774a625e79c97428527262091b3` | daily_report.py, tests/test_daily_report.py | 714 pass, 1 skipped | 6 of 6 passed | IMPLEMENTED, AWAITING REVIEW |
| #97 US30 weekly-dip incremental | `a28639402574a65ac9e27a3fdbcbee23483d1b1a` | cloud/us30.mjs, cloud/rule-runner.mjs, cloud/us30-incremental.test.mjs, cloud/dist/worker.single.mjs | 344 JS pass (32 in the new file) | 3 of 6 passed at time of writing (source-history, parser-tests, Ubuntu 3.12); three test jobs still running | IMPLEMENTED, AWAITING REVIEW |

Production impact and rollback: #95 and #96 change only the Python runner and the daily email; they take effect when the runner next restarts onto main (normal process, no forced restart). Rollback is reverting the squash commit. #97 changes only the Worker bundle and takes effect on Worker deployment; rollback is redeploying v79.

### #95 details
- `D1QuotaError` and `StaleFence` propagate out of the pre-check, so quota enforcement and fencing are intact. Any other pre-check error fails closed to "unavailable" and the normal path runs.
- Candidate identity comes from one shared helper used by both `discovery_round` and the pre-check. A test confirms it matches a real round's ledger ids, and the original family's 60 identities match the historic construction.
- Measured on production (read-only): the two exhausted-family jobs cost 45,130 and 24,923 rows per run today (163 and 133 calls). The pre-check costs about 526 rows (a single indexed query) per family. Expected effect is about 70k rows/day down to about 1k on those two jobs. Not claimed as realised savings until it is deployed and measured.

### #96 details
- Derived-chart wording needs explicit evidence from the chart's own quality report: the exact method string for this source and target (`M5_TO_M15_ALL_CONSTITUENTS_REQUIRED` for M5 to M15), an integer 0 for interpolated bars (absent, null, false, "0", 0.0 and non-zero all rejected), a target that is a longer whole multiple of the source, no collector row and no stored bars of its own.
- Missing or malformed evidence gives the plain wording "No independent collector and no stored candles exist for this chart, and no verified aggregation from another chart is on record", plus an attention item.
- Qualification shortfalls, a stalled 5-minute source and failing collectors are still shown.
- Production evidence for STEP_INDEX DERIV_PUBLIC M15 is valid: method `M5_TO_M15_ALL_CONSTITUENTS_REQUIRED`, interpolated 0, 2,486 qualified bars.

### #97 details and the verification you asked for
- The first evaluation of every entry window runs the unchanged full path. Later evaluations in the same window read only the window candles, 31 context candles and the last completed daily closes (a single `db.batch` of 45 statements). Anything unexpected returns to the unchanged full path.
- **Daily closes cannot extend beyond the full-window semantics.** The average uses the 25 most recent completed days. A day slot holds at most 288 five-minute rows because the Worker's writers reject off-grid epochs. So 26 slots are at most 7,488 rows, inside the 9,000-row window. The code now also re-checks that every row read sits on the timeframe grid and falls back to the full path otherwise (tested with off-grid duplicates and a 400-row slot).
- **Defect found and fixed during this verification.** If a week-long data hole left candles from the previous entry window directly before the current window, the full path's "an earlier candle already closed below the average" scan would walk further back than the 31 context candles read. The incremental path now falls back to the full path when the candle just before the window closes inside an entry window. A test fails without that guard and passes with it.
- **Sparse history and gaps.** Timeframe inference uses only the 31 candles ending at each candle, all of which are present in the data read. Tests with 55% of older candles removed, with only every 40th older candle kept, and with days holding a single candle produce identical signals and state to the full path.
- **Free-tier limit.** Cloudflare's D1 limits page says 50 queries per invocation on Free and that a `db.batch()` counts as one query, with 100 bound parameters and a 100 KB statement limit and no explicit statement cap per batch. The 45-statement batch (5 parameters each) is one query. The incremental path uses about 6 queries per evaluation. The Workers subrequest page itself could not be fetched, so that part rests on the D1 page.
- **Failed or incomplete batch answers.** Undefined, null, too short, too long, an element missing, null, with `success:false`, with non-array results, with a NaN close, with an off-grid row, and a thrown error all fall back to the full path. Each case is tested and the outcomes match the full path.
- **Unchanged behaviour.** Recorded signals, signal labels, qualification and last-signal epoch are identical to the full path at every step in the replays (normal weeks, three DST opens, a holiday, scattered missing candles, a revised earlier day inside and outside the average, a late backfill, a restart, too few days, the long-history seed table). No order-placing code is touched.
- **Display-only telemetry.** `bars` and `gap_count` on `quorum_rule_state` are measurements taken when the window opens (the full evaluation) and refresh at the next window open. This is stated in the code comment and the PR body.
- **Measured (synthetic replay, 336 evaluations):** 2,583,671 rows read by the full path against 68,730 incremental (97.3% fewer). Real production effect is not claimed until deployment and a Monday-to-Monday comparison (Dec 28 against Dec 21).
- **Worker bundle after #97 on current main:** `cloud/worker.mjs` SHA-256 `354111818e2e199d6a4275e557de2d26eb0140681a5c044b82a7c39bfa0e5697` (unchanged); `cloud/dist/worker.single.mjs` SHA-256 `851257023afeeab840f27da844a563bf476a8c75c02a7da86b2019db4f8a2c50`, 427,965 bytes. Recompute from the merge commit before deploying.

## 2. Database review (evidence-backed)

Runner jobs today (Dec 22 from 00:00 UTC, completed jobs with cost diagnostics): DATA_QUALITY 25 jobs 102,800 rows (largest 16,158); DISCOVERY_ROUND 8 jobs 77,543 (largest 45,130); ALERT_CHECK 4 jobs 14,800 (one 14,788-row scan after a runner start, then 4 rows each); RESEARCH_ROUND 2,492; AGGREGATION_CHECK 52.

- Largest avoidable item: exhausted-family discovery. Addressed by #95.
- Monday Worker spike (Dec 14 1,759,756; Dec 21 2,176,286 rows against about 1.01M on a normal weekday): US30 weekly-dip re-reading 9,000 candles on every new candle during the Monday window. Addressed by #97. Alternatives checked: exact range narrowing saves about 20% only; once-per-day cached closes was rejected by you; revision-aware caching is replaced by reading the closes live in the same batch.
- Data-quality jobs already use a cache (108 hits, 38 misses on Dec 21). I found no further safe change that preserves every gate, so I made none.
- The 14,788-row alert scan happens once per runner start. Left unchanged because the cost is bounded and it is not recurring.
- No savings are claimed. Comparable evidence is Monday to Monday only: Dec 21 baseline (runner 636,078 rows, Worker-scheduled 2,176,286) against Dec 28.

## 3. Dashboard and online production acceptance

| Item | Result |
|---|---|
| Dashboard owner-only access | VERIFIED today: the dashboard URL redirects to the Cloudflare Access login, and the API home path also redirects to Access. No data returned to an unauthenticated client. |
| Six tabs render production data, no JavaScript errors, theme toggle | Verified earlier (docs/COMPLETION_LEDGER.md). The Worker is unchanged since (v79). **Not re-verified today: the browser I can use has no Access session and I will not enter credentials.** OWNER-SESSION CHECK REQUIRED (a one-look confirmation). |
| cTrader Step Index demo collector | ONLINE, 0 failures; consent requests only the `accounts` scope; trading-scope grants and live accounts rejected in code; no order-placement code in source or the deployed bundle; `trading_enabled`/`orders_enabled` false in every payload. COMPLETE AND VERIFIED |
| Alert eligibility | All 254 training artifacts REJECTED; no alert table yet; outbox holds 13 daily reports and 1 test notification, all delivered on attempt 1. COMPLETE AND VERIFIED |
| Runner restart and cost diagnostics | Runner restarted normally onto main 2662ae5; `cost_diag` available in production. COMPLETE AND VERIFIED |
| Daily email (Dec 22 08:55 Manila = 00:55 UTC) | Delivered once, attempt 1, new layout. Wording defect on M15 fixed in #96. |
| Ledger preservation | Holdouts 2 (Step Index 1), rejections 254, all 90 Step Index candidates preserved. VERIFIED |
| Budgets and gates | Unchanged: 1,000,000 daily runner row cap, 1,000 qualified-bar minimum, neighbour checks, holdout protection. |

## 4. Research status

- **Step Index:** both families (60 and 30 candidates) exhausted, all REJECTED, one holdout spent. M5 7,462 qualified bars; M15 2,486 (derived from M5 with verified aggregation); cTrader demo M5 2,608 with 2 unexplained gaps. No strategy is ready. A further family needs your decision (not built, per your instruction).
- **XAUUSD:** M5 703 of 1,000 qualified, 3 no-data gaps, 1 unexplained; M15 1,019 qualified, not qualified for other reasons per the report. No strategy is ready.
- **US30:** M5 298 of 1,000, 6 no-data gaps, 1 unexplained. No strategy is ready. The two rule sets run advisory only.
- **BTCUSD:** M5 1,315 qualified, 4 no-data gaps. No strategy is ready.

## 5. External blockers and owner decisions (stated once)

| Market / timeframe | Missing | Done | Authorization needed | Research can continue? |
|---|---|---|---|---|
| XAUUSD M15, BTCUSD M5 (Biquote) | PROVIDER_HAS_NO_DATA gaps and an unresolved DATA_REVISION_CONFLICT | Repair attempts, gap classification, evidence in docs/RESEARCH_BLOCKER_EVIDENCE_2026-12-20.md | An authorized second data source (none found) | Yes on other qualified streams; these streams stay unqualified |
| US30 and XAUUSD on Deriv public | HTTP 429 (last Dec 2) | Back-off in place | None unless you want a different feed | Yes |
| Deriv exported files | Data-use authorization | Not processed, per your instruction | Your data-use authorization | Yes without them |
| Exness restricted exports | Cloud/AI use not permitted | Not uploaded | None; they stay out | Yes |
| Step Index further research | A new family or new data | Both families exhausted, preserved | Your decision | Existing history preserved |
| Worker deployment (#92 plus #97) | Cloudflare write access for me | Read-only comparison: deployed v79 equals the pre-#92 bundle; #92 code is not live | ChatGPT retains deployment | Not a research blocker |
| Proprietary separation | Your approval | Proposal complete | Your approval (below) | Yes |

## 6. Proprietary separation preparation (nothing migrated)

`docs/PROPRIETARY_SEPARATION_IMPLEMENTATION_PROPOSAL.md` already covers the object inventory, estimated private Actions use, zero-spend controls, private testing, release manifest and gate, credentials, order and rollback, limits and the GitHub Free control findings. No repository was created, no visibility changed, no history rewritten, no proprietary logic published.

## 7. Deployment package (for ChatGPT; I did not and cannot deploy)

1. Merge #95, #96 and #97 through the normal six checks. Python PRs need no Worker action. Only #97 changes the Worker bundle.
2. Build from the merge commit with `node cloud/build-single.mjs`, run `node --test cloud/*.test.mjs cloud/collector/*.test.mjs` (expected 344 pass on #97's head), and record the SHA-256 of `cloud/dist/worker.single.mjs`. Expected for #97's head: `851257023afeeab840f27da844a563bf476a8c75c02a7da86b2019db4f8a2c50`.
3. This one deployment also carries #92, which is not live today. The #92 bundle on main before #97 hashes to `02cdc48586c8b7fdb72c40b8bfcaeebde3c750a3afab130da7f09f638c01f6ca`; the pre-#92 bundle live as v79 hashes to `252fede929447fc2…`.
4. Bindings and variables the code reads (keep the existing v79 settings; no new binding is introduced): D1 `RESEARCH_DB` (database `quorum-ai-research-db`, id f1aabc02-5767-4b88-be14-25677092e369), `QUORUM_OWNER_EMAIL`, `QUORUM_ACCESS_AUD`, `QUORUM_ACCESS_ISSUER`, `QUORUM_AUTOMATION_CLIENT_ID`, `QUORUM_DEFAULT_DASHBOARD`, `QUORUM_CT_ENABLED`, `QUORUM_CT_COLLECTION_ENABLED`, `QUORUM_CT_CLIENT_ID`, `QUORUM_CT_CLIENT_SECRET`, `QUORUM_CT_VAULT_KEY`, `QUORUM_CT_LOG_REDACTION_VERIFIED`. The cron triggers must stay as configured on v79. The repository has no wrangler config and my Cloudflare access cannot show triggers, so confirm them in the dashboard before deploying.
5. Smoke tests after deployment: the Access redirect on an unauthenticated request; an authenticated dashboard load across all six tabs; one scheduled run completing; the budget block showing no quota errors; and trading flags still false.
6. Rollback: redeploy v79 (script id e340bd47cd8c4d93adec756223261719, 100% traffic). The Worker only adds an evaluator path, so no data migration is involved.
7. Measure the effect only on Monday Dec 28 against the Dec 21 baseline (Worker-scheduled 2,176,286 rows).

## 8. Known defects and limitations

- `bars` and `gap_count` for the US30 weekly-dip rule refresh at window open (display only).
- The free-tier subrequest count for the Worker rests on the D1 limits page, since the Workers limits page could not be fetched.
- Dashboard tabs not re-verified in an authenticated session today.
- Savings figures for #95 and #97 are measured on replay and read-only production queries, not on deployed code.
- The one alert-check scan per runner start (14,788 rows) was left alone.

## 9. Classification

COMPLETE AND VERIFIED: cTrader read-only collection, trading disabled, alert eligibility, runner activation, cost diagnostics, ledger and holdout preservation, daily email delivery and dedup, #93 and #94 in production.
IMPLEMENTED, AWAITING REVIEW: #95, #96, #97.
AWAITING PRODUCTION VERIFICATION: #95 and #97 savings; #96 wording; Monday Dec 28 comparison.
EXTERNAL BLOCKER: Biquote gaps and revision conflict; Deriv 429 history; Deriv export authorization; Worker deployment access for me (ChatGPT owns it).
OWNER APPROVAL REQUIRED: proprietary separation; any further Step Index family; a second data source.
OPTIONAL / DEFERRED: offline research; further data-quality optimisation.

**Final online production readiness verdict:** the production system is safe and operating as an advisory, paper-only research system. It is not ready to produce a trading strategy, because no strategy has met the qualification gates and the gates were deliberately not weakened. It is ready for the three pending PRs to be merged and the Worker deployed under ChatGPT's deployment ownership, after the authenticated six-tab check above.
