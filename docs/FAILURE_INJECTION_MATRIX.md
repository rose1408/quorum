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
