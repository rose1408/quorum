# Final cutover package (prepared 2026-12-29, corrected after independent review; NOT executed)

Nothing here has been run against production. Every step marked OWNER needs the owner's own action and separate approval. Record Manila (UTC+08:00) and UTC for each step in the ledger. Bundle and manifest are the validated final-1 files and are never rebuilt (`docs/RELEASE_EVIDENCE_final-1.md`).

Recommendation: **NO-GO** until Gate 1 below is satisfied. Later gates are not prerequisites for authorizing deployment.

## 0. Gates (each is a separate decision)
| Gate | Decision | Prerequisites (and only these) |
|---|---|---|
| G1 | GO for governance migration and production deployment | #114 merged; ChatGPT certification of the final package; owner approval; section 2 pre-deployment snapshot taken; section 3 dry-run comparison clean; D1 read budget not CRITICAL; D1 Time Travel bookmark recorded |
| G2 | Post-deployment acceptance | G1 executed; section 5 checks pass (schema, records, configuration diff, dashboard) |
| G3 | GO for the seven-day runner trial | G2 passed; section 6 credential and billing checklist complete; separate owner authorization (`docs/TRIAL_AUTHORIZATION_REQUEST.md`) |
| G4 | Trial acceptance | seven-day trial finished against section 7 criteria |
| G5 | Fourteen-day operational acceptance | starts after G2 passes; criteria in section 8 |
| G6 | Proprietary source removal authorization | separate approval after G2 and a healthy full UTC day with the private path verified; `docs/PROPRIETARY_REMOVAL_APPROVAL_PACKAGE.md` |
Credentials, billing limits and the runner are NOT prerequisites for G1.

## 1. What a Worker rollback does and does not restore
Cloudflare documents that a rollback creates a new deployment sending 100% of traffic to the selected earlier version, and that "resources connected to your Worker will not be changed" (bindings point at the same D1 and other resources; no data is reverted). It is refused if a Durable Object lifecycle change or a deleted R2/KV/queue is involved. The documentation does NOT state that secrets, variables, cron triggers, custom domains or routes, compatibility settings, or Access policy are restored. Therefore:
- Treat ONLY the script code and traffic assignment as restored by rollback.
- Treat every other item as unrestored and verify it separately after any rollback, against the section 2 snapshot: bindings, variable names, secret names, cron triggers, routes and custom domains, workers.dev setting, compatibility date and flags, observability settings, Access application and policy (Access is a separate account-level resource that neither deploy nor rollback touches).
- D1 data is never changed by rollback. The governance migration is not undone by rollback and is not to be dropped.
- Secret values cannot be read back from Cloudflare; the owner must keep them. Never delete secrets during deploy or rollback.
Rollback target: Worker `quorum-ai`, version `43b343b6-dd9e-4c16-a169-25a7a839e200` (100% traffic, verified by ChatGPT, unchanged through the rehearsal). Action: dashboard, Workers & Pages, `quorum-ai`, Deployments, select that version, Rollback. Rollback triggers: any failed check in section 5, an error-rate rise, or D1 reads above the same hour of the previous day. After rollback run the section 5 configuration diff and repair any drift by hand from the snapshot.

## 2. Pre-deployment snapshot (OWNER, read-only)
Save each result as a file, redact nothing but never include secret values (names only), compute SHA-256 of every file, and give copies to ChatGPT for independent comparison. Use the dashboard or the Cloudflare API (confirm endpoint names against the current API reference):
1. Script settings: bindings (type, name, resource id), compatibility date and flags, observability, logpush/tail settings (`GET /accounts/{id}/workers/scripts/quorum-ai/settings`) saved as `before-settings.json`.
2. Cron triggers (`.../scripts/quorum-ai/schedules`) as `before-schedules.json`.
3. Routes, custom domains, workers.dev state (`.../scripts/quorum-ai/subdomain`, Workers domains list for service `quorum-ai`, zone routes) as `before-routes.json`.
4. Variable names and secret names (secrets: names only) as `before-names.txt`.
5. Access applications and policies for the dashboard host as `before-access.json`.
6. Active deployment: version id (expect `43b343b6-…`), time, traffic split.
7. D1 Time Travel bookmark for `quorum-ai-research-db`; row counts of `rl_holdouts`, `rl_rejections`, `rl_experiments`, `quorum_strategy_registry`, `lab_jobs`, `rl_identity` (if present); a list of all `rl_holdouts` ids; `lab_control` keys; Gold `parity_status` (must read `PENDING_TRAINING_PARITY`).

## 3. Exact configuration-preserving deployment method (OWNER; never the preview configuration)
Wrangler treats its config file as the source of truth: dashboard variables are overridden unless `keep_vars` is true, routes in the config override the dashboard, secrets are never deleted unless you run `wrangler secret delete`, and the documentation does not say what happens to dashboard-set bindings that are missing from the config. So the config must reproduce production exactly, and the dry run must prove it before any upload.
1. Create `wrangler.production.jsonc` by hand from the section 2 files (not from `wrangler.jsonc` in the release zip, which is the isolated preview configuration with name `quorum-preview-rehearsal-partc1`, no bindings and no crons). It must contain: `name` `quorum-ai`; `main` `worker.single.mjs`; `no_bundle` true; compatibility date and flags equal to `before-settings.json`; every binding exactly as recorded (D1 and any other: type, binding name, resource id); `keep_vars` true (or vars exactly equal to the recorded values); `triggers.crons` equal to `before-schedules.json`; routes and custom domains equal to `before-routes.json` (or, if they are managed in the dashboard, omit routes and set `workers_dev` to the recorded value); observability as recorded. Nothing else.
2. Hard stops: the config `name` is not `quorum-ai`; any binding, cron or route differs from the snapshot; the config contains no bindings; it is the preview config; the file SHA-256 of `worker.single.mjs` is not `96996b3955c3eb4449643cd125ad46657953e397f81c5689189b42dc4482e987` or `MANIFEST.json` is not `9b8890c393803dbac1f450e16d9971d5024b28bc2417354ba09a0a663e037602`; `SHA256SUMS.txt` has a mismatch.
3. Dry run: `npx wrangler@4.177.0 deploy --config wrangler.production.jsonc --dry-run --outdir dryrun`. Compare the bindings, vars and triggers it prints with the snapshot (give the output to ChatGPT). `dryrun/worker.single.mjs` must hash to the bundle SHA-256 above. Any difference: stop, fix the config, repeat; do not deploy.
4. Only with G1 approved: `npx wrangler@4.177.0 deploy --config wrangler.production.jsonc`. No `--var`, no secrets options, no `secret delete`.
5. Immediately take the post snapshot with the same commands as section 2 (`after-*.json`, `after-names.txt`, `after-access.json`) and diff: `diff <(jq -S . before-settings.json) <(jq -S . after-settings.json)` (PowerShell: `Compare-Object (Get-Content before-settings.json) (Get-Content after-settings.json)` on files normalised with `jq -S`). The only permitted differences are version id, deployment time and modified timestamps. Cron triggers, routes and domains, workers.dev state, variable names, secret names, Access and every binding must be identical.
6. ChatGPT independently compares the before and after files. Any unexplained difference: roll back (section 1), then repair drift manually and re-diff.
This method has not been exercised on `quorum-ai`; the isolated rehearsal used a different Worker. That is why the dry-run comparison and the independent diff are mandatory.

## 4. Governance migration (part of G1; OWNER)
Order: section 2 snapshot, then migration, then deployment.
- The only schema file in this release is `cloud/governance-schema.sql`: `CREATE TABLE IF NOT EXISTS rl_identity` and `CREATE INDEX IF NOT EXISTS rl_identity_fp`. Additive, idempotent, no row changes. Re-read the file at deployment time; `docs/RESEARCH_GOVERNANCE_MAP.md` mentions three tables, so confirm the object list from the file itself rather than from that sentence.
- Before the new Worker is deployed the old Worker ignores the table; after deployment, an unapplied schema shows `UNMIGRATED` and promotion is refused.
- The drain runner creates `lab_runner_runs` and `lab_jobs_kind_updated` itself on its first start (only after G3). Rollback for the index is `DROP INDEX lab_jobs_kind_updated`.
Verify the migration at the database level immediately after applying it (before any dashboard check):
1. `SELECT name, type FROM sqlite_master WHERE name IN ('rl_identity','rl_identity_fp');` returns the table and the index; `PRAGMA table_info(rl_identity);` lists exactly the ten columns in the SQL file.
2. Every count recorded in section 2 is equal or higher only through normal growth (never lower); `rl_holdouts` ids identical to the saved list; `lab_control` keys unchanged; Gold `parity_status` still `PENDING_TRAINING_PARITY`.
3. Re-run the SQL file: no error and no change (idempotence).
The dashboard governance banner is checked only AFTER the new Worker is deployed (section 5), because the old Worker's dashboard does not reflect the migration.
A failed or partial apply is safe to re-run. If it cannot complete, stop and keep the old Worker.

## 5. Post-deployment acceptance (G2; read-only except where stated)
1. Configuration diff clean (section 3 step 5) and ChatGPT's independent comparison.
2. Active version is the new one; previous id recorded as rollback target; downloaded script SHA-256 equals the bundle hash (record both if normalised).
3. Within 10 minutes: `/api/health` answers; collectors' heartbeats advance; `quorum_rule_state.evaluated_at` advances; counts did not decrease; no new D1 read spike; every `trading_enabled` is false.
4. Authenticated dashboard (OWNER), desktop and phone width: all six tabs load with no error banner; **now** the "governance not initialised" banner is absent; runner health shows one of the nine states with correct wording (a silent schedule is never HEALTHY; unavailable data is shown as unavailable, never as zero); Gold shows parity PENDING and no holdout use; Step Index and US30 labelled with provider and account scope; no order-placement control; legacy owner terminal evidence re-recorded with provider and account scope.
5. Notifications: only `DEMO_REVIEW_ELIGIBLE` and `CRITICAL_RESEARCH_BLOCKER` can notify; an owner-facing withdrawal follows only a delivered notice.

## 6. Owner credential and zero-cost billing checklist (prerequisite for G3, not G1)
- [ ] Billing page: record the real Actions allowance, this month's usage and other repositories drawing on it; abort if it cannot support the projection (idle run about 1-2 billed minutes; 12 runs/day; busy runs up to 50 minutes).
- [ ] Actions spending limit is **$0** and no payment-bearing Actions budget exists; record the value and date.
- [ ] Private-repository secrets `CF_ACCOUNT_ID`, `CF_D1_DATABASE_ID`, `CF_API_TOKEN` (D1-only, least privilege). The owner types them; never pasted into chat or committed. Environments are unavailable for private Free repositories, so these are repository-level.
- [ ] Workflow added only from `release/lab-runner-in-private-repo.yml.example` in the private repository; re-verify the pinned action SHAs on the day.
- [ ] No paid infrastructure or paid AI API.
The runner's monthly cap (1200 estimated minutes) is a self-limit, not a billing control; the $0 limit is the control.

## 7. Seven-day trial and acceptance (G3 then G4)
Request: `docs/TRIAL_AUTHORIZATION_REQUEST.md` (prepared; the trial is not started). Record daily: billed minutes (Billing page versus the runner estimate), run duration, jobs per run, oldest pending job age, queued-to-done latency, GitHub schedule delay, one injected interruption and its recovery, duplicate-run refusals, D1 rows read per day.
Pass: every run has a durable record; no stretch of more than 3 intervals without the dashboard saying so; billed minutes below the allowance and the **billing estimate within 20%** of the invoice (more than 20% difference: stop and recalibrate before continuing); no duplicate completion; no D1 budget CRITICAL caused by the runner; zero charges.
Abort immediately: any charge or billing warning, allowance exhausted, repeated CRASHED or D1_ERRORS, any sign of credential exposure. Disable the schedule and report.

## 8. Fourteen-day operational acceptance (G5)
Starts when G2 passes. Collectors fresh daily; daily report exactly once per day; runner records continuous once the runner is authorized; no unexplained DATA_UNAVAILABLE; no regression in `rl_*` counts; only the two permitted alert kinds; rollback target still available. Close the ledger after day 14.

## 9. Remaining blockers
G1 prerequisites not yet met: #114 unmerged, ChatGPT certification pending, owner approval absent, snapshots and dry-run comparison not yet produced. Unchanged: Gold calendar SQL unapplied, no holdout release before parity evidence, no strategy semantic change, all real and automated demo trading disabled.
