# Final release acceptance: evidence and open items (Dec 9, 2026)

Only demonstrated evidence is recorded as complete. Independent Quorum research. Advisory and paper-only. Real trading and order placement stay disabled.

## Verified complete

- **First end-to-end daily research report delivery: VERIFIED COMPLETE.** Outbox row `DAILY_RESEARCH_REPORT` DELIVERED on attempt 1 (2026-12-09 09:07Z); owner confirmed receipt in Gmail on 2026-12-09 (owner statement, 17:23 PHT).

## 1. CI check inventory (six checks became five)

Cause: the sixth check is `Quorum cloud unit tests` (`cloud-tests.yml`, job `parser-tests`). It had a `paths: cloud/**` filter, so it only ran on PRs that touched `cloud/`. PR #29 touched three cloud files (six checks); PRs #30, #31, #32 and #33 touched none (five). No gate was removed or failing. Evidence: PR #29 changed cloud files, PR #30 did not, and the workflow file shows the filter.
Fix: the path filter is removed, so the cloud tests run on every PR and push to main. Branch protection is not enabled on `main` (the API returns 404), so required checks are enforced by merge procedure, not by GitHub. Enabling protection is an owner repository setting and is listed as an owner action.

## 5. Holdout discipline

- A holdout that was looked at is spent. `rl_holdouts` records its end; the next discovery round may use those bars for training but needs at least 200 bars strictly after it, plus the 50-bar embargo. Otherwise the round returns `AWAITING_FRESH_HOLDOUT` and registers no candidate and opens no holdout.
- The Step Index holdout opened on Dec 9 is spent, so the rejected result is preserved and cannot be retried against the same bars.
- Multiplicity: the adjusted alpha is Sidak over all holdout looks recorded in the ledger (all markets, conservative). Candidates are registered once, so none is re-evaluated. The family is capped at 60.

## 6. Null limitations

- The original null ignores stops. A second, stop-aware null now applies each candidate's own stop and target (stop-first on ties). A candidate must beat both nulls at the adjusted alpha.
- Both are timing nulls with a fixed side mix. Reports carry `null_limitations`. A small p-value is exploratory evidence on one window, not proof of an edge.

## 7. cTrader compile and parity package

`python -m quorum.ctrader_package OUTDIR` writes five cBot sources (one per template), an UNVERIFIED csproj, `candidates.json`, a standalone reference (`step_signals.py`), `compare_signals.py` and a README. The comparison runs on cTrader's own exported history, so no data injection is needed. C# compatibility remains UNVERIFIED until it compiles and passes in a real cTrader environment.
Reference vs interpreter: on synthetic data every interpreter entry after the first 60 bars lands on a reference signal for all five templates. In the first bars of EMA(21) the interpreter had one entry the SMA-seeded reference does not; this is a warm-up difference, so parity is judged after warm-up.

## 8. Gates cannot be bypassed

- The generated cBot has a compile-time `ExecutionVerifiedBuild` constant, false unless every required Step Index verification exists. The Execute-orders parameter cannot override it, and the structural lint rejects any build lacking the gate. Builds for other markets are always compiled with orders out.
- `lab_outbox.enqueue` refuses `VERIFIED_RESEARCH_DISCOVERY` and `DEMO_REVIEW_ELIGIBLE` for Step Index artifacts until all five items are VERIFIED (tested, including the one-short case).

## 4. Recurring daily report

Tested: exactly one report per UTC date across a week of hourly checks; fresh runner instances do not duplicate; failure backs off (5 min), delivers once, is idempotent, and a DEAD report is not silently re-sent. The next live observation is the Dec 10 report (first runner cycle after 00:00 UTC = 08:00 PHT).

## 2. Production runner restarts (partial evidence, from D1 at 2026-12-09 ~09:20Z)

Four distinct runner runs in the last 24 h (GitHub run ids 48196973599, 48225817869, 48226594977, 48267258529). Every job they leased is DONE (none pending or stuck). Maximum fence is 1 for every job, so no stale-lease takeover occurred and the fencing path was not exercised in production (it is covered by unit tests only). No duplicate (kind, idempotency key) pair exists in `lab_jobs`, including the four discovery rounds. Heartbeat `lab-runner` was 218 s old at the check (rule: under 900 s). One of the four runs lasted about 20 s because a newer dispatch cancelled it (concurrency group), which is a restart-by-supersession, not a crash. Crash recovery in production has not been observed.

## Open (not demonstrated)

2 (multiple production restart cycles), 3 (full UTC-day D1 measurement), 4 (second live daily delivery), 9 (data accumulation: no threshold changed), 10 (Dec 11-13 observations), 11 (Premium Fusion M15 registration and owner metadata).


## Dec 9 evening additions

### Scheduled-task timezone (verified, no change needed)
The Dec 10 check is stored as `run_once_at = 2026-12-10T01:30:00Z`. That is 09:30 on Dec 10 in Asia/Manila (UTC+8). The "PST" the app shows is Philippine Standard Time: the same instant in America/Los_Angeles is 17:30 on Dec 9. A correction: the existing task `Review BTCUSD, USTEC, DE30 after one week` (10:00 PHT Dec 10) is NOT the full-day D1 reconciliation, as an earlier report implied. The reconciliation is scheduled separately.

### Branch protection (availability verified; applying is an owner step)
`rose1408/quorum` is a public repo with admin permission for this account, so branch protection is available at no cost. `main` is currently unprotected. The configuration is prepared in `docs/branch_protection.json`: the six required checks (`parser-tests`, `source-history`, and the four `tests (python, os)` jobs), administrators enforced (no bypass), no force pushes, no deletions, and no required reviews (a solo owner would lock themselves out). A test keeps the check names in sync with the workflows. Applying it from this session was refused by the sandbox proxy (HTTP 403 on writes to the protection API), and I did not try another route. Owner command:
`gh api -X PUT repos/rose1408/quorum/branches/main/protection --input docs/branch_protection.json`
or GitHub > Settings > Branches > Add rule for `main` with the same options.

### Crash recovery and fencing (isolated tests, in-memory database, fake clock; production untouched)
Existing unit tests already cover lease expiry recovery, stale-owner rejection, attempt caps and atomic guarded writes. New discovery-specific tests found a real defect: because reads flush pending writes (by design), a round that crashed part-way left candidates half-processed, and the retry skipped them and registered a new batch (orphans stuck in DRAFT, wasting pool slots). Fixed: a retry first finishes any DRAFT candidates (and does not top up with new ones), and champions interrupted after selection are rejected as INTERRUPTED_BEFORE_HOLDOUT or INTERRUPTED_AFTER_HOLDOUT, never retried against a holdout. A superseded worker's late writes still register nothing and open no holdout.

### Owner-ready ZIP
`python -m quorum.ctrader_package quorum_ctrader_parity.zip` produces a deterministic ZIP (five demo-only cBots with order placement compiled out, comparison tool, step-by-step README, SHA-256 checksums). Delivered to the owner as `quorum_ctrader_parity.zip`. Still UNVERIFIED until compiled and compared in cTrader.

## 7a. cTrader owner confirmation and CSV route
All five cBots compiled in the owner's cTrader (owner-confirmed). Server backtest of Step Index failed on broker history. The package now carries genuine Quorum M5 candles in an M1-format carrier CSV, reference signals and a mandatory bar check. Signal parity PENDING; feed identity UNVERIFIED. See docs/CTRADER_CSV_PARITY.md.

## 8. Dec 10 scheduled acceptance check (D1 read-only, 2026-12-10 01:30Z)
Evidence queried from D1; nothing changed.
- **Second daily report:** `DAILY_RESEARCH_REPORT` for UTC 2026-12-10 created 00:51:12Z, status DELIVERED at 00:51:20Z, attempts 1 (8 s send latency). Created about 51 minutes after 00:00Z (08:00 Manila), because creation is driven by the hourly runner cycle, not by a clock-exact trigger. One row per UTC day; no duplicate row; previous report (Dec 9 09:07Z) unchanged. D1 shows provider-accepted delivery; mailbox receipt of the Dec 10 report is NOT yet owner-confirmed.
- **Step Index discovery:** latest round `AWAITING_FRESH_HOLDOUT` (fresh_bars 139, needed 200, last spent holdout end 1796806800 = 2026-12-09 09:00Z). The spent holdout was not retried.
- **Other markets (same round):** XAUUSD `DATA_NOT_QUALIFIED` (849 qualified bars), US30 `DATA_NOT_QUALIFIED` (318), BTCUSD `NO_CANDIDATE` (20 tested, 0 screened). No thresholds changed; no alerts for rejected candidates.
- **Runner:** in the last 24 h all jobs DONE (DATA_QUALITY 98, ALERT_CHECK 21, AGGREGATION_CHECK 4, DISCOVERY_ROUND 8, RESEARCH_ROUND 2), max fence 1, none failed or stuck. Last job update 00:52:31Z.
- **Duplicates:** zero duplicate (kind, idem_key) groups in `lab_jobs`.
- **Not demonstrated by this check:** heartbeat age (not stored in `lab_control`; the heartbeat is read through the Access-protected health endpoint), full-day D1 reconciliation for UTC Dec 9 (separate 10:00 Manila task), observed crash recovery in production, Friday-close/weekend observations.
Trading and order placement remain disabled.

## 9. Dec 10 directive: markets, cTrader, D1
Active markets unchanged (XAUUSD, US30, BTCUSD, Step Index); BTCUSD not replaced; USTEC/DE30 stay retired. Stale scheduled observation tasks updated to the four markets. cTrader parity package extended with the signal-only harness and troubleshooting; owner-observed data sources recorded; tick CSV layout undocumented and not guessed (docs/CTRADER_CSV_PARITY.md). D1 read gap diagnosed to the extent evidence allows; unexplained remainder reported in the ledger.

## 10. C# signal-only logic parity
VERIFIED by owner on Dec 10 (859/859, mismatch 0.0, five candidates, 993 genuine bars). Scope-limited; see docs/CTRADER_CSV_PARITY.md.

## 11. Candle reconstruction, first run
PARTIAL (992/993 exact, offset 0, terminal bar not logged). Fix delivered without weakening the gate; retest pending. See docs/CTRADER_CSV_PARITY.md.

## 12. Native cTrader parity
Candle reconstruction and native signal parity VERIFIED (owner-reported) for the scoped dataset and five parameter sets; integrated into the qualification workflow without touching any gate. See docs/CTRADER_CSV_PARITY.md.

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
