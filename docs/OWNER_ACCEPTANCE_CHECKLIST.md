# Owner acceptance checklist (authenticated, after cutover)

Everything here is read-only observation behind your own Cloudflare Access login. Nothing needs a credential from me. Times: Manila (UTC+08:00) and UTC.

## Dashboard, tab by tab
| Tab | What to check | Expected |
|---|---|---|
| Overview | State labels | Counts use the same stage names as Strategy Lab. A candidate whose eligibility was withdrawn shows "Eligibility withdrawn", never "Demo-eligible". Overall health line is one of the five states |
| Markets | Each feed's verdict and reason | Verdicts match the latest quality report; a holiday gap without evidence shows UNEXPLAINED_MISSING (this is correct until provider evidence exists) |
| Discovery | Rejections and family status | Rejected stays rejected; exhausted families say so |
| Strategy Lab | Uploads, lineage, paper watches | A renamed copy of an earlier script appears as the same lineage (SEMANTIC_MATCH), never with a fresh holdout. Synthetic (FIXTURE_*) items are labelled and never listed as research evidence |
| MTF Scalper research | Six exploratory paper tests | Lifetime totals, all open positions, per-test status; an integrity flag (REPLAY_TRUNCATED, MISSING_CANDLES_WHILE_OPEN) or an evaluation error is visible; `qualifiesForPromotion` is false for every test. These tests never mean demo eligibility |
| Reports | Daily report | Includes MTF paper section and the "Overall:" health line |
| System | Collectors, runner, budgets | Runner heartbeat recent; D1 read usage below the daily allowance; provider limits shown as external |

## Notifications
- You are messaged only for `DEMO_REVIEW_ELIGIBLE` and `CRITICAL_RESEARCH_BLOCKER`. Daily reports are separate. A withdrawn candidate that was never announced produces a recorded entry only.
- Run no synthetic drill against production.

## Owner-only decisions still open
Calendar-evidence rows (needs provider closure/reopen times), the Step Index cost verification, the advisory-evidence provenance rows, private-runner deploy key, public proprietary removal, production deployment.

## Additions 2026-12-28 (authenticated owner checks, after the migration is approved and applied)
- [ ] Overview: no "Research governance is not initialised/unavailable" banner. Before the migration this banner is expected and promotion is refused.
- [ ] Strategy Lab, "How the Strategy Lab works": step 4 names the multiple-testing policy qp-3.
- [ ] Strategy Lab library: a Lineage column shows Own lineage / Shared lineage / Not registered; a duplicate upload shows Shared lineage (similarity, not proof of equivalence).
- [ ] Strategy Lab: a REVIEW_ELIGIBLE candidate that is later suspended shows "Eligibility withdrawn" (red), never "Eligible".
- [ ] MTF Scalper tab: every test shows "Exploratory paper test"; an integrity warning or evaluation problem appears beside the statistics and the numbers are not rewritten.
- [ ] Reports: only the daily report is queued; no demo-eligibility message exists unless a candidate is genuinely REVIEW_ELIGIBLE with a COMPLETE package.
- [ ] System: governance status, provider limits, notification status and worker heartbeats agree with the Cloudflare dashboard.
