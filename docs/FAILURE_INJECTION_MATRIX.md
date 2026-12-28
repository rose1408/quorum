# Failure-injection coverage (Batch 12, 2026-12-28)
| Scenario | Test that injects it | Result asserted |
|---|---|---|
| Provider outage / missing market data | `tests/test_lab_runner.py::test_unqualified_data_never_reaches_strategy_research`, `cloud/gap-repair.test.mjs`, `cloud/paper-integrity.test.mjs` (missing candles while open) | no research on bad data; trade flagged, not rewritten |
| HTTP 429 / rate-limit cooldown | collector tests (`cloud/*collector*.test.mjs`), `test_quota_backoff_*` | cooldown, bounded backoff |
| Interrupted job / runner crash | `test_crashed_runner_job_is_recovered_by_another_runner`, `test_crash_mid_round_rolls_back_then_a_retry_completes_exactly_once` | another runner completes once |
| Expired lease, stale/duplicate worker | `test_restart_recovery_after_lease_expiry`, `test_stale_worker_cannot_write_evidence_and_batch_rolls_back`, `test_superseded_worker_*` | fencing; no double writes |
| Duplicate execution / concurrency (paper tests) | `paper-integrity.test.mjs` duplicate/concurrent evaluation | one open position |
| D1 quota exhaustion | `test_budget_exhaustion_pauses_without_exit_restart_churn`, `test_quota_backoff_lands_just_after_utc_midnight` | pause, resume after reset; alert path passes quota errors through |
| Notification delivery failure | `test_outbox_dedupe_cooldown_retry_dead_letter`, `test_retry_backoff_and_dead_letter_are_visible` | retry, dead letter visible |
| Corrupted research state | `paper-integrity.test.mjs` corrupted state; `test_unknown_state_is_never_treated_as_done` | no crash, no back-filled trade |
| Worker restart | stateless Worker; state in D1 (covered by the above) | n/a |
| Private overlay missing/tampered | `tests/test_private_runtime.py` | runner exits 3, no research |
| Evaluation failure visibility | `paper-integrity.test.mjs` durable error state | shown, cleared on success |
Gaps: no live-provider failure injection (needs real providers); GitHub scheduled-workflow disablement cannot be simulated (see `WORKFLOW_INACTIVITY_RUNBOOK.md` in the private repo); the dashboard banner for runner-heartbeat age is not implemented (the daily report's Overall line covers it).
| Shared registry unavailable | `tests/test_governance.py::test_registry_unavailable_*`, `test_registry_failure_does_not_touch_unrelated_data_collection`, `test_discovery_stops_when_looks_cannot_be_counted`, `cloud/governance.test.mjs` read-failure test | holdout, promotion and discovery fail closed with `GOVERNANCE_UNAVAILABLE`; registration never throws; market-data collection unaffected; research resumes by itself when the registry is readable |
| Registry corrupted | `test_a_corrupted_identity_row_closes_protected_data_and_promotion` | protected data and promotion closed, nothing rewritten |
| Interrupted experiment claim | `test_interrupted_claims_expire_or_are_aborted_so_research_can_recover` | claim lapses after 1 h, another worker takes over |
| Concurrent engines / duplicate requests | `test_concurrent_claims_*`, `test_concurrent_holdout_requests_*`, JS concurrent registration test | exactly one winner |
| Scheduled drain run: duplicate invocation, crash mid-run, D1 budget, governance unavailable, run history unavailable, monthly cap | `tests/test_drain_runner.py` | ALREADY_RUNNING / INTERRUPTED+CRASHED / BUDGET_D1 / GOVERNANCE_UNAVAILABLE / no research (exit 4) / MONTHLY_MINUTE_CAP; each recorded, none silent |

## Minimum unavoidable owner intervention
Routine failures (provider outage, 429, quota, restarts, expired leases, interrupted jobs, notification failure, registry read failure) recover by
themselves and need no action. Owner action is needed only for: calendar evidence for unexplained data gaps, a missing or tampered private package
(runner exits 3 and research stays suspended; collection continues), advisory-evidence provenance decisions, the additive governance migration, deployment,
and the demo-eligibility decision itself.
