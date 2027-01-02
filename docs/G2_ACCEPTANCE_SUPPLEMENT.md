# G2 acceptance supplement (final-1), 2027-01-02

Supplements `docs/G2_ACCEPTANCE_REPORT.md` (PR #122). Read-only evidence from the Cloudflare and GitHub dashboards in the owner's signed-in browser and from the connectors. Nothing in production was changed by this work. Classes: VERIFIED (observed), OWNER-REPORTED, INFERRED, NOT OBSERVABLE.

## Decision
The owner accepted the G2 operational results on 2027-01-02 at 13:21 Manila (05:21 UTC, message time). G2 is FINAL PASS for everything observable, with the limitations below recorded, not hidden.

## Additional evidence (13:05 to 13:25 Manila)
| Item | Result | Class |
|---|---|---|
| Worker error rate, last 24 h | error 0.0%, exception 0.0%, 5xx 0.0%; median CPU 25 ms; CPU P99 90 ms; the new version served 16 HTTP requests, all 200 | VERIFIED |
| Active version | `b60d791a…` at 100%, message "final-1 bundle 96996b3955c3"; rollback `43b343b6…` listed Ready | VERIFIED |
| Configuration | 7 variables, 3 secrets (values encrypted), 1 D1 binding, cron every minute, compatibility date 2026-11-30; workers.dev production URL on, preview URL off, no custom domain or zone route | VERIFIED (names and types only) |
| Access | a request without a login is redirected to the Cloudflare Access login of the team domain; the dashboard states an Access policy applies to the URL | VERIFIED; the policy definition page was not opened |
| Authenticated `/api/health` and the active-version display | rests on the owner's and ChatGPT's dashboard review (all seven tabs rendered) | OWNER-REPORTED |
| Cutover token | "Quorum Final Cutover" (ends `832c`) deleted in the dashboard on 2027-01-02 between 13:05 and 13:21 Manila; the token list shows 6 tokens without it | VERIFIED |

## Remaining evidence limitations
1. Same-hour read comparison before and after the cutover is not possible: the budget table is per day. The 2027-01-01 total (3,285,426, CONSTRAINED band, entirely before the cutover) and the 2027-01-02 pace are the reference; watch 01-02 and 01-03 totals.
2. Secret and variable VALUES are not observable by any connected tool; trading-disabled rests on the deployed code (`trading_enabled:false`), zero rows in `pp_trades` and the paper-only tables.
3. The cutover evidence file and its SHA-256 `4679abde…ce36` were verified by ChatGPT; Claude did not receive the file.
4. The Access application and policy definition page was not opened by Claude.

## Deployment timing deviation (preserved)
Activation was at 12:54:47 PM Manila (04:54:47 UTC), about five minutes before the authorized window (owner-reported time). The approved launcher and bundle were used and the after-snapshot compare was IDENTICAL, so no unauthorized change resulted. Recorded as a process deviation.

## Governance identity registrations
Nine rows in `rl_identity` (rule runner 4, VTA 4, registry 1), all written at 04:55:31 UTC, 44 seconds after activation, 0 reservations, 0 claims. The deployed final-1 script contains `INSERT OR IGNORE INTO rl_identity`, so this is recorded as EXPECTED INITIALIZATION (supported by the code path and timing; statement text not observed). No holdout, experiment, rejection or lifecycle row changed. Governance stays VERIFY-ONLY.

## Token reconciliation
- The preflight evidence is sanitized by design (no token identifier), so the preflight token cannot be matched to a dashboard entry by identifier. Claude did not receive the evidence file.
- Listed before revocation: "Quorum Final Cutover" (Workers Scripts and D1 permissions), "quorum-g1-production-safeguards" (ends `9208`; started 2027-01-01, expires 2027-01-02; D1 Edit, Workers Scripts Read, Account Settings Read), and the long-lived operational tokens.
- INFERRED: the preflight ran with the read-oriented `quorum-g1-production-safeguards` token and the cutover with "Quorum Final Cutover". Only ChatGPT can confirm this from the evidence it holds.
- `quorum-g1-production-safeguards` is NOT the governance-audit token: that token (identifier `83a6db0f…`) already issued the 67 audit events on 2026-12-29, before this token's start date of 2027-01-01, and it matched the public runner's repository secret. It is not a runner credential. UPDATE 2027-01-02 after 13:29 Manila: the owner approved and Claude REVOKED it in the dashboard; the confirmation dialog named the token; the collectors' heartbeats kept advancing afterwards; 5 tokens remain. `quorum-github-collector (D1 edit only)` and every other listed token were preserved.

## Research limitations carried forward (tracked, not fixed here)
1. Instrument metadata: 236 instrument-evidence rows; coverage per instrument not assessed; Step Index cost remains a provisional owner value.
2. Dataset qualification: 23 research datasets, 1 lab dataset, 3,708 quality reports; qualification per dataset not re-audited in G2.
3. Paper trades above the risk cap: 202 paper records; the cap breach analysis is OPEN and must be done before any eligibility claim.
4. Rejection counts differ between Discovery and Reports: the ledger holds 274 rejections, Discovery shows 561 discovery events; the two screens very likely count different things; reconciliation is OPEN.
5. Feed state: weekend market closure, an old provider rate-limit row, collector in cooldown; none a regression.
6. Gold holdout not consumed; parity `PENDING_TRAINING_PARITY`; calendar SQL unapplied; six frozen strategy definitions and 19 advisory classifications unchanged.
