# Final cutover package (prepared 2026-12-29; NOT executed)

Every step below needs the owner's separate approval where marked OWNER. Nothing here has been run against production. Times: Manila (UTC+08:00) and UTC must both be recorded in the ledger for each step.

Recommendation: production is **NO-GO until the gates in section 8 are satisfied**; the software evidence is complete (`docs/RELEASE_EVIDENCE_final-1.md`).

## 1. Production-specific rollback
Rollback target: production Worker `quorum-ai`, version `43b343b6-dd9e-4c16-a169-25a7a839e200`.
1. Before cutover record (read-only, screenshot or copy): active version id and time; Bindings; variable names; secret names; cron triggers; routes/domains; Access application and policy; compatibility date and flags.
2. Create a D1 Time Travel bookmark of `quorum-ai-research-db` and record it.
3. Rollback trigger: any failed check in section 3, or an error rate or D1 read spike above the same hour on the previous day.
4. Rollback action: dashboard, Workers & Pages, `quorum-ai`, Deployments, select `43b343b6-…`, Rollback. This restores code, bindings and triggers together; D1 is untouched.
5. Verify after rollback: active version is `43b343b6-…`, step-1 values identical, `/api/health` answers, collectors' heartbeats advance.
6. A rollback does NOT undo the governance migration (section 2). The tables are additive and the old code ignores them, so leaving them is safe; do not drop them.

## 2. Migration procedure (OWNER approval required; order matters)
Only one migration exists in this release: `cloud/governance-schema.sql`, additive (`CREATE TABLE/INDEX IF NOT EXISTS`), idempotent, no row changes. Until it is applied the Worker reports governance `UNMIGRATED` and refuses promotion (fail closed); data collection is unaffected. The drain runner creates its own additive objects (`lab_runner_runs`, `lab_jobs_kind_updated`) on first start; rollback is `DROP INDEX lab_jobs_kind_updated` and the table is simply left unused.
Order:
1. Confirm the D1 read budget is not CRITICAL (`quorum_read_budget`) and record row counts for `rl_holdouts`, `rl_rejections`, `rl_experiments`, `quorum_strategy_registry`, `lab_jobs`.
2. Record the Time Travel bookmark (section 1 step 2).
3. Apply `cloud/governance-schema.sql` to `quorum-ai-research-db` (owner action, once).
4. Verify: the Overview governance banner disappears; the recorded counts have not decreased; `rl_holdouts` unchanged; `lab_control` unchanged.
5. Only then deploy the final-1 bundle (section 3). Deploying code before the schema is safe (fail closed) but leaves promotion refused.
Failure handling: a failed or partial apply is safe to re-run (idempotent). If it cannot complete, stop, keep the old Worker version, and report.

## 3. Deployment and immediate verification (OWNER approval required)
1. Verify the files: SHA-256 of `worker.single.mjs` equals `96996b39…e987`; `MANIFEST.json` equals the pin `9b8890c3…7602`; `SHA256SUMS.txt` lines all OK.
2. Deploy with the method that keeps existing bindings, variables, secrets and triggers (never rebuild them from a config file). Do not pass `--var` or secrets options.
3. Read-only checks within 10 minutes: active version is new and the previous id is recorded; all section-1 step-1 values identical; downloaded script SHA-256 equals the bundle hash (record both if normalised); `/api/health`; collectors' heartbeats advance; `quorum_rule_state.evaluated_at` advances; counts did not decrease; no new D1 read spike; `trading_enabled` remains false everywhere.
4. Any difference: roll back (section 1).

## 4. Owner credential and zero-cost billing checklist (OWNER actions; none done)
Private repository (Free plan; Environments are not available for private Free repositories, so secrets are repository-level):
- [ ] Billing page: record the real Actions allowance, this month's usage and every other repository drawing on it. Abort if it cannot support the projection (idle run about 1-2 billed minutes; 12 runs/day; busy runs up to 50 minutes).
- [ ] Actions spending limit is **$0** and no payment-bearing Actions budget exists. Record a screenshot value and date.
- [ ] Repository secrets `CF_ACCOUNT_ID`, `CF_D1_DATABASE_ID`, `CF_API_TOKEN` (D1-only, least privilege, no Worker or account-wide scope). The owner types them; they are never pasted into chat or committed.
- [ ] Workflow is added only from `release/lab-runner-in-private-repo.yml.example` in the private repository; re-verify the pinned action SHAs (`actions/checkout`, `actions/setup-python`) on the day.
- [ ] No paid infrastructure or paid AI API is added.
The runner's own monthly cap (1200 estimated minutes) is a self-limit, NOT a billing control; the $0 limit is the control.

## 5. Authenticated dashboard acceptance (OWNER, after deployment; read-only)
Behind Cloudflare Access, desktop and phone width:
- [ ] `/dashboard` opens; all six tabs load with no error banner; no "governance not initialised" banner after the migration.
- [ ] Runner health shows one of the nine states with correct wording (a silent schedule is never HEALTHY).
- [ ] Data unavailable is shown as unavailable, never as zero.
- [ ] Notifications: only `DEMO_REVIEW_ELIGIBLE` and `CRITICAL_RESEARCH_BLOCKER` can notify; an owner-facing withdrawal appears only after a delivered notice.
- [ ] Gold shows parity PENDING and no holdout use; Step Index and US30 labelled with provider and account scope.
- [ ] Legacy owner terminal evidence is re-recorded with provider and account scope (unscoped legacy rows are intentionally ignored).
- [ ] No order-placement control exists anywhere.

## 6. Seven-day runner trial (separate authorization) and 14-day operational acceptance
Trial (2-hour cadence, drain mode): record daily billed minutes (Billing page versus the runner estimate), run duration, jobs per run, oldest pending job age, queued-to-done latency, GitHub schedule delay, one injected interruption and its recovery (cancel a run mid-job; the next run reaps it and the job resumes once), duplicate-run refusals, D1 rows read per day.
Pass: every run has a durable record; no run missed more than 3 intervals without the dashboard saying so; billed minutes stay below the allowance and the estimate is not exceeded by more than 25%; no duplicate completion; no D1 budget CRITICAL caused by the runner; zero charges.
Abort immediately: any charge or billing warning, allowance exhausted, repeated CRASHED or D1_ERRORS, or any sign of credential exposure. Disable the schedule and report.
14-day acceptance (production, after cutover): collectors fresh daily; daily report exactly once per day; runner heartbeat or run records continuous; no unexplained dashboard DATA_UNAVAILABLE; no regression in `rl_*` counts; no alert other than the two permitted kinds; rollback target still available. Close the ledger only after day 14.

## 7. Proprietary source removal
Not executed; see `docs/PROPRIETARY_REMOVAL_APPROVAL_PACKAGE.md`.

## 8. Remaining gates (all must be satisfied before GO)
1. Owner approval for the governance migration and for deployment.
2. Credential and billing checklist (section 4) complete.
3. ChatGPT independent certification of the final package (post-merge regression and release).
4. Authenticated dashboard acceptance (section 5) after deployment.
5. Trial authorization, trial pass, then 14-day acceptance.
6. Separate approval for proprietary source removal (after the private Worker and runner are verified).
Unchanged and still required: Gold calendar SQL stays unapplied; no holdout release before parity evidence; no strategy semantic change.
