# G2 post-deployment acceptance report (final-1)

Status: connector-side checks complete. G2 is PROVISIONAL PASS, pending the owner-side checks in section 4. Read-only; nothing was changed in production.

Evidence sources: the Cloudflare and D1 connectors, read-only queries, 2027-01-02 about 04:58-05:05 UTC (12:58-13:05 Manila, UTC+08:00). No token was used by Claude. Classification per item: VERIFIED (observed directly), OWNER-REPORTED (stated by the owner or ChatGPT, not observed by Claude), NOT OBSERVABLE (no connected tool can show it).

## 1. Deployment facts
| Item | Result | Class |
|---|---|---|
| New active version `b60d791a-4065-44df-8446-51dfa2b4ca2f` at 100%; rollback `43b343b6-dd9e-4c16-a169-25a7a839e200` | as reported | OWNER-REPORTED (the connector shows no version list) |
| Activation time 12:54:47 Manila = 04:54:47 UTC | as reported | OWNER-REPORTED |
| cutover-evidence.json SHA-256 `4679abde4a917984fe9234228182523ec2e973766fc0d22e758b87accfc6ce36` | verified by ChatGPT | OWNER-REPORTED |
| Before2/after snapshots IDENTICAL except the active version | as reported | OWNER-REPORTED |
| Deployed script (`worker.single.mjs` part of the Worker content) | 538,050 bytes, SHA-256 `96996b3955c3eb4449643cd125ad46657953e397f81c5689189b42dc4482e987` = final-1 bundle | VERIFIED |

The script check also shows the new code is the code running: the first Worker-side writes that only final-1 makes appear at 04:55:31 UTC, 44 seconds after activation.

## 2. Database and behaviour checks (quorum-ai-research-db)
| Check | Result | Class |
|---|---|---|
| Protected counts: holdouts 3, rejections 274, experiments 326, states 568, datasets 23, calendar evidence 0 | all equal to the pre-cutover values, none lower | VERIFIED |
| Last write time of holdouts, experiments, rejections | 2026-12-23, unchanged; no holdout consumed | VERIFIED |
| Advisory evidence 19; strategy lifecycle 7 rows, latest update 2026-12-31 (before cutover) | no lifecycle or eligibility change after cutover | VERIFIED |
| Governance objects | 14 (3 tables, indexes, triggers) as before: not reapplied | VERIFIED |
| Governance rows | 9, all in `rl_identity`, all written 04:55:31 UTC; 0 reservations, 0 claims | VERIFIED, see 3 |
| Rule evaluation | `quorum_rule_state` evaluated at 04:55:31 UTC and later; 6 rows | VERIFIED |
| Trading | `trading_enabled:false` throughout the deployed code; 0 rows in `pp_trades`; the 202 `quorum_cloud_paper` rows are paper records; no order tables written | VERIFIED in code and data; binding values are NOT OBSERVABLE (secret/plain values are not readable) |
| Notifications | 26 outbox rows, 0 not sent | VERIFIED |
| Other databases (Music Inc, Premium Fusion AI, recovery drill) | present; not queried | VERIFIED present (earlier) |

## 3. Findings needing attention (no failure)
1. Governance rows went from 0 to 9. They are identity registrations with `relation` NEW or EXACT_ONLY for engines `rule_runner` (4), `vta` (4) and `registry` (1), written in one second at 04:55:31 UTC, 44 s after activation. The deployed code contains the `INSERT OR IGNORE INTO rl_identity` registration path, so this is the designed ENFORCING behaviour of final-1 on the existing objects (registration was skipped while unmigrated). It is not a holdout, experiment, rejection or lifecycle change. Classification: expected side effect, INFERRED from the code path and timing (the statement text was not observed). Governance stays VERIFY-ONLY: nothing was reapplied or removed.
2. D1 read budget. Daily rows read: 12-29 2,226,906; 12-30 2,154,731; 12-31 2,178,432; 01-01 (complete UTC day, entirely before cutover) 3,285,426; 01-02 (until 04:58 UTC) 525,161. Bands: NORMAL below 2.8M, CONSTRAINED 2.8M to 3.8M, CRITICAL 3.8M or more. So 01-01 was in the CONSTRAINED band before the cutover (worker-scheduled 2,258,767; github-lab-runner 938,714; github-deriv 87,854), not CRITICAL, and not caused by final-1. 01-02 is on a pace of about 2.5M for the day at 04:58 UTC, with no spike visible, but the table is per day, so a same-hour comparison before and after cutover is NOT OBSERVABLE. Watch the daily total through 01-03.
3. Feed state (not a regression): US30 and XAUUSD Biquote feeds show stale because the market is closed on Saturday; `DERIV_PUBLIC` XAUUSD/US30 rows still carry an old HTTP 429 from early December; the market collector is in PROVIDER_COOLDOWN, which is a normal state; STEP_INDEX feeds (Deriv public and native cTrader, kept separate) are ONLINE with heartbeats within minutes.

## 4. Timing deviation
Activation occurred at 12:54:47 PM Manila (04:54:47 UTC), about five minutes before the authorized window opened. Production was changed only by the approved cutover launcher, with the approved bundle, and the after-snapshot compare was IDENTICAL, so no unauthorized change resulted; the deviation is recorded as a process deviation (owner-reported time, not independently observed).

## 5. Remaining unavoidable owner-side checks
- Authenticated dashboard acceptance with screenshots (`docs/FINAL_CUTOVER_PACKAGE.md` section 6B): no connected tool can reach the Access-protected application.
- `/api/health` and the active-version display from the dashboard.
- Revoke the one-day cutover API token, and confirm it.
- Confirm the Worker error rate in the Cloudflare dashboard for the first hour.

## 6. G2 decision
PROVISIONAL PASS on everything observable through connectors; final PASS after the owner-side items above. No FAIL condition found. Trading stays disabled, governance VERIFY-ONLY, private runner not activated.
