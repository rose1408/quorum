# Dashboard acceptance audit (2026-12-29)
Method: tab-by-tab inspection of `cloud/app.mjs` (the seven views: Overview, Markets, Discovery, Strategy Lab, MTF Scalper, Reports, System) against the data each reads, plus the data-contract tests in `cloud/app.test.mjs`, `cloud/lab.test.mjs`, `cloud/paper-integrity.test.mjs`, `cloud/vta-runner.test.mjs`. LIMIT: this is a source and data-contract audit, not a rendering in an authenticated browser (none is available here). The authenticated visual pass is the owner checklist (`docs/OWNER_ACCEPTANCE_CHECKLIST.md`). No tab was added; visual design unchanged.

| Required element | Where it is shown | Evidence | Result |
|---|---|---|---|
| Research states | Overview hero; Discovery; Strategy Lab library (Stage badges; `STAGES` map incl. `ELIGIBILITY_WITHDRAWN`) | `lab.test.mjs` effective-state tests | OK |
| Market-data qualification | Markets tab (gap classes, qualified bars); Lab blockers card | `app.test.mjs` | OK |
| Governance status | NEW System section "Research governance" + Overview banner when not enforcing | `app.test.mjs` governance mode and page tests | Gap found and fixed (was banner only) |
| Strategy lineage | Strategy Lab library "Lineage" column (Own / Shared / Not registered) | `lab.test.mjs` lineage test | Gap found and fixed (column existed only in the legacy page) |
| Multiple-testing policy | Strategy Lab steps text and System governance section name qp-3; reason texts for `NOT_SIGNIFICANT_AFTER_MULTIPLE_TESTING` and `STATISTICAL_VALIDITY_NOT_ESTABLISHED` | `app.test.mjs` | Gap found and fixed (reason codes had no plain-language text) |
| Eligibility and withdrawal | Strategy Lab stage "Eligibility withdrawn" (red) | `lab.test.mjs` | OK |
| Paper-test integrity | MTF tab: integrity warning, evaluation problem, multiple-open note, "Exploratory paper test" | `paper-integrity.test.mjs`, `vta-runner.test.mjs` | OK (added earlier) |
| Open positions / lifetime totals | MTF tab: open trade per test; lifetime totals from aggregates (not capped at the latest 600 rows) | `vta-runner.test.mjs` aggregate tests | OK |
| Operational health | System: runner heartbeat, collectors, scheduled jobs, database budget | `app.test.mjs` | OK |
| Provider limitations | System: provider gateways table (state, reason, failures, next attempt) | `gateway.test.mjs` | OK |
| Daily reports | Reports tab | `test_daily_report.py` | OK |
| Notification status | System: notification delivery (email configured, queue by status) | `lab.test.mjs` outbox | OK |
| Owner-action requirements | Overview/System notes ("Owner action: ...") incl. governance migration and cTrader reconnect | `app.test.mjs` | OK |

Confirmed inaccuracies corrected in this audit: none in displayed numbers; three presentation gaps (governance in System, lineage in the main library, plain-language reason texts). Unverified until the owner pass: pixel layout, mobile wrapping and the authenticated session.
