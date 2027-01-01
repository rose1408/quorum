# Seven-day runner trial: authorization request (PREPARED; trial NOT started and NOT authorized)

Do not start until the owner approves this request in writing after Gate G2 (post-deployment acceptance) has passed.

## Action requested
Enable the scheduled drain-mode research runner in the private repository for seven days, at one run every two hours, and observe it.

## Scope and limits
- Private repository only; no public workflow; no paid infrastructure; no paid AI API.
- Cadence 2 hours (hourly only if the evidence justifies it and a new approval is given).
- Each run bounded: at most 40 jobs and 35 minutes of loop time (workflow timeout 50 minutes); monthly self-limit 1200 estimated minutes.
- Advisory and paper only; no real or automated demo orders.

## Preconditions (must be recorded first)
1. G2 passed and the deployed version, configuration diff and schema checks are in the ledger.
2. Section 6 of `docs/FINAL_CUTOVER_PACKAGE.md` complete: Actions spending limit $0, allowance and usage recorded, three D1-only secrets added by the owner, pinned action SHAs re-verified.
3. Rollback target `43b343b6-…` still available.

## What will be measured
Billed minutes versus the estimate (must agree within 20%), run duration, jobs per run, oldest pending job age, queued-to-done latency, schedule delay, one injected interruption and recovery, duplicate-run refusals, D1 rows read.

## Pass and abort criteria
As in section 7 of the cutover package. Abort immediately on any charge or billing warning, exhausted allowance, repeated CRASHED or D1_ERRORS, or credential exposure; the schedule is then disabled.

## End of trial
A report with the daily table, the billing comparison and a recommendation. Continuing past seven days needs a new decision.

Question for the owner (to be asked only after G2): approve starting the seven-day trial on the private repository?
