# Final cutover package v3 (prepared 2026-12-29; NOT executed)

Nothing here has been run against production. Items marked OWNER need the owner's own action and approval. Record Manila (UTC+08:00) and UTC for every step in the ledger. The validated final-1 bundle and manifest are never rebuilt for documentation changes (`docs/RELEASE_EVIDENCE_final-1.md`). Ordered owner steps with copy-and-paste commands: `docs/OWNER_ACTION_PACKAGE.md`.

**Recommendation: G1 is NO-GO today.** The software is sound; four prerequisites listed in section 0 are open. None needs further development.

## 0. Gates
| Gate | Decision | Prerequisites (only these) |
|---|---|---|
| G1 | GO for governance migration and production deployment | PR #115 (migration SQL) and PR #114 (docs) merged by ChatGPT with green CI; ChatGPT certification; isolated deployment-method test T1 passed and returned (section 4); production before-snapshot taken and independently compared; D1 read budget not CRITICAL; Time Travel bookmark recorded; owner approval |
| G2 | Post-deployment acceptance | correct deployed version and remote checksum; configuration after-snapshot identical to before; migration verified at database level; collectors healthy; authenticated dashboard acceptance (section 6); no unexpected data or governance change; trading disabled |
| G3 | GO for private runner trial | G2 passed; private package verified; owner credentials entered securely; $0 billing protection verified; allowance sufficient; explicit owner authorization (`docs/TRIAL_AUTHORIZATION_REQUEST.md`) |
| G4 | Seven-day trial acceptance | measured results meet section 8 |
| G5 | Fourteen-day operational acceptance | section 9 |
| G6 | Proprietary source removal | separate authorization after the private Worker and runner are verified (`docs/PROPRIETARY_REMOVAL_APPROVAL_PACKAGE.md`) |
Post-deployment observations are never a prerequisite for authorizing deployment itself.

## 1. Four different recovery operations (do not conflate)
| Operation | What it does | What it does NOT do |
|---|---|---|
| Worker version rollback | Creates a new deployment sending 100% of traffic to an earlier version. Cloudflare: "Resources connected to your Worker will not be changed during a rollback." Refused if a Durable Object lifecycle change or a deleted R2/KV/queue is involved. | The retrieved documentation does not say that secrets, variables, cron triggers, custom domains, compatibility settings or Access are restored. Treat them as NOT restored. D1 data is untouched. |
| Configuration restoration | Manual repair of any drifted setting (cron, domains, variable names, secret values, observability) from the before-snapshot. Secret VALUES are not readable from Cloudflare: the owner must hold them. | Nothing is automatic. Never delete secrets. |
| Database recovery | D1 Time Travel restore to a bookmark or minute: 7 days on the Workers Free plan, 30 days on Paid; Wrangler 4.177.0 supports `wrangler d1 time-travel info/restore`. Restore "overwrites the database in place", cancels in-flight queries, and returns a previous bookmark that can undo it. The production database is on the production backend (`v3-prod`). | It discards every legitimate record written after the recovery point (research history, alerts, run records). Needs separate owner authorization; never part of a routine rollback. |
| Additive schema compatibility | The governance objects are additive: old Worker code never reads them (tested: `tests/test_governance_migration.py`), so a Worker rollback needs no schema action and the objects are left in place. Dropping them is NOT part of any rollback. | |

Rollback target: Worker `quorum-ai`, version `43b343b6-dd9e-4c16-a169-25a7a839e200` (verified by ChatGPT; reconfirm immediately before cutover).
Objective triggers (any one): after deploy, `/api/health` not OK for 10 minutes; a collector heartbeat stops advancing for 15 minutes; configuration diff not identical; an unexplained Worker error rate above the same hour of the previous day; D1 rows read for an hour above 3 times the same hour of the previous day; any `trading_enabled` not false.
Emergency procedure (about 10 minutes): (1) dashboard, Workers & Pages, `quorum-ai`, Deployments, select the recorded previous version, Rollback; (2) `node snapshot.mjs take ...` into `after-rollback` and `compare` with the before-folder; (3) repair drift by hand; (4) check `/api/health` and heartbeats; (5) record times; (6) do NOT touch D1 unless the owner separately authorizes a Time Travel restore.

### 1a. What the T1 rehearsal showed on Cloudflare (owner-run 2026-12-29; replaces the assumptions above where they differ)
- Strict-inheritance upload and a separate activation worked; the original secret, plain variable and D1 binding were present at runtime. Both Worker rollbacks worked.
- The settings endpoint reflects the LATEST UPLOADED version, not necessarily the active one. Verify the running version from the ACTIVE deployment: `snapshot.mjs` now writes `active_version.json` (resolved bindings and runtime settings of the active version) and `active_meta.json`; `compare` judges bindings and compatibility settings from that file. Use `compare before after --expect-active <version id>`.
- Version annotations (`workers/message`, `workers/tag`, `workers/triggered_by`) differ between versions by design; ONLY those three keys are normalised. Any other annotation or metadata difference is still a difference.
- A rollback can need time before the runtime serves the old code (the second rollback did). `deploy-inherit.mjs --rollback <version id> [--url https://... --expect "text"]` polls the active deployment (bounded, about 2 minutes) and then the runtime (bounded, about 3 minutes) and prints NOT CONFIRMED instead of success when either bound passes. Never assume the old code is serving until it says RUNTIME CONFIRMED or you checked by hand.
- HAZARD: after a rollback do NOT edit variables, secrets or cron in the dashboard. In the rehearsal a dashboard variable edit built a new version from the latest uploaded one and activated it, undoing the rollback. If a setting must change after a rollback, upload or select the intended version first, or repair via the procedures below and then re-run the snapshot with `--expect-active`.
- Cron drift is NOT restored by a Worker rollback.

### 1b. Cron restoration (separate from rollback; OWNER, only if the snapshot compare shows `schedules.json` DIFFERS)
Production cron is one trigger, every minute (`* * * * *`, inspected 2026-12-29). Restore it in the dashboard (Workers & Pages, `quorum-ai`, Settings, Triggers, Cron Triggers) so that exactly that one trigger exists, or with the documented API call `PUT /accounts/{account}/workers/scripts/quorum-ai/schedules` with body `[{"cron":"* * * * *"}]`. Then re-run `snapshot.mjs take` and `compare ... --expect-active <the version that should be active>`: `schedules.json` must be SAME and the active version must not have changed. If the active version changed, stop and follow the emergency procedure again.

### 1c. D1 recovery (separate from rollback; OWNER, never automatic)
The governance migration is additive and idempotent, so no D1 action is part of a Worker rollback. Before the migration record the Time Travel bookmark (`npx wrangler@4.177.0 d1 time-travel info quorum-ai-research-db`) together with the four protected row counts. Use Time Travel only for unintended data loss or corruption, only with the owner's separate written approval, and note the returned previous bookmark so the restore can itself be undone. A restore discards every legitimate write after the bookmark (collector and runner rows), so prefer repairing the specific rows. Window: 7 days on Free, 30 days on Paid.


## 2. Production inventory (read-only, taken by Claude on 2026-12-29 through the D1 connector)
Database `quorum-ai-research-db` (`f1aabc02-5767-4b88-be14-25677092e369`), served by the production backend. Worker `quorum-ai` id `e340bd47cd8c4d93adec756223261719` (the connector exposes no bindings, secrets, cron, routes or Access: those need the owner snapshot, section 4).
| Item | Value on 2026-12-29 |
|---|---|
| `rl_holdouts` | 3 (STEP_INDEX / DERIV_PUBLIC; BTCUSD / BIQUOTE_AGGREGATE; US30 / BIQUOTE_AGGREGATE; no Gold holdout) |
| `rl_rejections` / `rl_experiments` / `rl_states` / `rl_datasets` | 274 / 326 / 568 / 23 |
| `rl_alerts` | 0 |
| `quorum_strategy_registry` | 38 |
| `lab_jobs` / `lab_outbox` | 3,883 (growing) / 22 |
| `lab_calendar_evidence` | 0 (calendar SQL unapplied) |
| `lab_control` keys | `email_status`, `cost:STEP_INDEX` (no Gold binding, no holdout release) |
| Governance tables | `rl_identity`, `rl_reservations`, `rl_exp_claims`: NONE present; no governance indexes or triggers |
| Runner objects | `lab_jobs_kind_updated` present; `lab_runner_runs` absent (created on first runner start) |
Independently inspected by ChatGPT (read-only, 2026-12-29): production version `43b343b6-…` at 100%; 11 bindings (seven plain-text variables, three secrets, one D1); one every-minute cron trigger; compatibility date, URL settings and observability inspected. `deploy-inherit.mjs` therefore checks the live binding shape 7 / 3 / 1 and refuses anything else.
These counts are the baseline for section 3 and for G2: after migration and deployment no count may fall; growth must be explained by normal operation. Take a fresh baseline in the owner snapshot because jobs and outbox keep changing.

### 2a. Read-only re-inspection (Claude, 2026-12-29 afternoon, D1 connector): UNEXPLAINED CHANGE
The morning inspection found none of the governance objects in `quorum-ai-research-db`. A later read-only query found all 14 (3 tables, 2 named indexes, 6 append-only triggers, 3 automatic indexes), all three tables empty, protected counts unchanged (`rl_holdouts` 3, `rl_rejections` 274, `rl_experiments` 326, `rl_states` 568, `rl_datasets` 23, `lab_calendar_evidence` 0). Claude did not write to production; the creator is unknown. The set is complete and consistent with `cloud/governance-schema.sql`, so it is additive and harmless, but G1 cannot rely on the old premise "migration not yet applied". Before G1 the owner or ChatGPT must say who or what applied it and when (D1 dashboard history or Wrangler output); step 3 of the owner package then becomes verify-only (the SQL is idempotent).

## 3. Governance migration (final)
Finding: the discrepancy was a genuine gap, not documentation only. The Python ledger creates 3 tables, 2 indexes and 6 append-only triggers; `cloud/governance-schema.sql` created only `rl_identity` and its index, so applying it alone would have left `rl_identity` without append-only protection and without the two runner tables. Corrected in PR #115 (SQL, tests; no bundled code change).
Object inventory (14 catalogue entries): tables `rl_identity`, `rl_reservations`, `rl_exp_claims`; indexes `rl_identity_fp`, `rl_exp_claims_key` plus three implicit UNIQUE indexes (`sqlite_autoindex_*`); triggers `rl_identity_no_update`, `rl_identity_no_delete`, `rl_reservations_no_update`, `rl_reservations_no_delete`, `rl_exp_claims_no_update`, `rl_exp_claims_no_delete`.
SQL identity: SHA-256 of `cloud/governance-schema.sql` at PR #115 head `442763e`: `b9462195a8b2e8ff9dc9617d5d7ddf6a1692b8b23fe6fee7900d247b979be20d`. Re-hash after merge; the migration may be applied only if the hash equals this value.
Behaviour by state: tables absent: Worker mode UNMIGRATED, promotion refused (`GOVERNANCE_NOT_INITIALISED`), registration skipped, collection unaffected; read failure: `GOVERNANCE_UNAVAILABLE`, refused; tables present: ENFORCING. The Python runner creates all objects itself on first start, so activating the runner before the SQL would self-migrate; the explicit SQL exists so the owner controls and verifies the moment. Keep the order: SQL, verify, deploy, accept, only then the runner.
Evidence (executed in the build workspace on an isolated database built from the pre-governance schema, which mirrors the production inventory above): SQL equals the ledger's governance objects; append-only enforced by the SQL alone; interrupted at every statement then re-run converges with identical objects; old rows byte-identical; idempotent; old-code compatibility and drop-restores-old-schema; claims, concurrent claims, reservations, lineage, duplicate detection, rejection history and promotion gates (`tests/test_governance.py`, `test_research_ledger.py`, `cloud/governance.test.mjs`); fail-closed in both Python and Worker. Real D1 execution (2026-12-29, throwaway empty database in the same account, created and deleted by Claude; production untouched): a pre-governance schema with append-only triggers and one row in each of three tables was created, then the final SQL (multi-statement, including all 6 trigger bodies and the comment header) was accepted by D1 in one request: 14 catalogue entries, old rows still 1/1/1; the identical SQL re-run changed nothing (still 14); inserts into the three new tables worked; `UPDATE rl_identity`, `DELETE FROM rl_exp_claims` and `DELETE FROM rl_reservations` were refused by the trigger (`research evidence is append-only`, SQLITE_CONSTRAINT_TRIGGER). The throwaway database was deleted and the database list afterwards shows only the existing five. Not covered: Wrangler's `d1 execute --file` path (T1 step 7) and a copy of the real production data.
Apply (OWNER, after T1): `npx wrangler@4.177.0 d1 execute quorum-ai-research-db --remote --file governance-schema.sql`.
Verify at database level straight after:
1. `SELECT type,name,tbl_name FROM sqlite_master WHERE tbl_name IN ('rl_identity','rl_reservations','rl_exp_claims') ORDER BY type,name;` returns exactly 14 rows (3 tables, 5 indexes including implicit, 6 triggers).
2. `SELECT (SELECT COUNT(*) FROM rl_identity),(SELECT COUNT(*) FROM rl_reservations),(SELECT COUNT(*) FROM rl_exp_claims);` returns 0,0,0.
3. Section 2 counts not lower; `SELECT seq,symbol,provider FROM rl_holdouts ORDER BY seq;` unchanged; `lab_control` keys unchanged.
4. Re-run the SQL: no error, rows of step 1 unchanged.
Failure handling: partial application is safe to re-run. If it cannot complete, stop; the old Worker ignores the objects.

## 4. Configuration-preserving deployment (decision)
Evidence from current Cloudflare documentation (retrieved 2026-12-29) and what remains unproven:
| Method | Documented | Not documented / unverified |
|---|---|---|
| Wrangler deploy with a config | The config file is the source of truth: dashboard variables are overridden unless `keep_vars` is true; dashboard route changes are overridden by config routes; "Wrangler will not delete your secrets" unless `wrangler secret delete` is run. | What happens to dashboard-set bindings or cron triggers absent from the config. The pages say nothing, so a config must reproduce production exactly and success cannot be assumed from a dry run. |
| API version upload (`POST /workers/scripts/{name}/versions`) with `inherit` bindings and `bindings_inherit=strict` | A version captures code, assets, bindings and compatibility settings; `inherit` bindings carry over from the previous version; with `strict` the upload FAILS if an inherit binding cannot be resolved, whereas without it unresolvable ones are silently dropped; uploading via API without a compatibility date defaults to 2021-11-02, so the date and flags must be sent explicitly; versions are uploaded without deploying, deployment is a separate step. | Exact treatment of cron triggers, routes, custom domains, workers.dev and observability on this path; the retrieved reference page for the content-only endpoint contained no usable text, so it is NOT relied upon. |
Decision: recommend the API version upload with `inherit` for every existing binding and `strict`, driven by `docs/owner-tools/deploy-inherit.mjs`, because it fails closed on a missing binding instead of silently dropping it, never carries a secret value and never edits triggers, routes or domains. The wrangler path with a hand-built production config is the fallback, only if T1 shows the API path unsuitable.
Classification: IMPLEMENTED BUT UNVERIFIED against real Cloudflare. Reviewed as operational code and tested against a local mock server only: dry run sends nothing but reads; the target must be exactly `quorum-ai` (or `quorum-deploy-test` with `DEPLOY_TEST=1`); 32-hex account id; bundle SHA-256 must equal final-1; live bindings must equal the snapshot and the inspected 7 / 3 / 1 shape; the active deployment must be a single version at 100%; every binding is sent as `inherit` with `bindings_inherit=strict` and the compatibility date and flags are sent explicitly; UPLOAD and DEPLOY are separate invocations, each needing a typed confirmation phrase; `--deploy` refuses a malformed version id and refuses unless the version's resolved bindings have exactly the live binding names; only binding NAMES are ever printed; the token is read from the environment, never printed or written, and requests always go to the official `https://api.cloudflare.com/client/v4` (only `QUORUM_TEST_API_BASE=http://127.0.0.1:<port>` can override it, never for `quorum-ai`); HTTP errors print only code and message. Request schema check (2026-12-29, current Cloudflare documentation): the version upload takes a multipart `metadata` part; its documented top-level attributes shared with the script upload are `main_module`, `assets`, `keep_assets`, `bindings`, `keep_bindings`, `containers`, `placement`, `compatibility_date`, `compatibility_flags`, plus `annotations` (keys `workers/message`, `workers/tag`); `logpush`, `tail_consumers`, `migrations` and `tags` are explicitly NOT available for version uploads, and `observability`, `limits` and `usage_model` are not documented there. The script therefore sends only `main_module`, `compatibility_date`, `compatibility_flags`, `bindings` (all `inherit`), `annotations` and `placement` (if set), and relies on the snapshot compare to prove that observability, logpush and tail consumers were not changed. The `inherit` binding copies from the LATEST uploaded version, so the script refuses unless the latest uploaded version is the active one. Documented response fields used: upload `id`; get-version `resources.bindings` (item shape not documented: names and types are compared); deployments list `deployments[].versions[].version_id` and `percentage`. The create-deployment request body (`strategy`, `versions[{version_id, percentage}]`, `annotations`) mirrors the documented response and is NOT documented in the pages I could retrieve: T1 confirms it. Mock tests: wrong name, wrong account id, tampered bundle, drifted bindings, wrong confirmation, bad version id, unresolved bindings and non-loopback API base are all refused, and the token string never appears in any output. Real preservation of every item below is proven only by test T1 and the before/after comparison.
Test T1 (OWNER, isolated, harmless, before G1): the single step-by-step package is `docs/T1_OWNER_PACKAGE.md` (throwaway Worker `quorum-deploy-test`, dummy secret, plain variable, throwaway D1 binding, cron, workers.dev setting; strict inheritance upload; separate activation; before/after comparison; rollback verification and drift experiment; governance SQL under Wrangler/D1; cleanup of only those two resources). PASS: the live Worker answers v1 after upload and v2 after activation with secret, variable and D1 binding present; compare IDENTICAL; 14 governance objects, idempotent, update refused. Never copy a real production secret into it.
Production commands, permissions, abort conditions and ChatGPT's verification are in `OWNER_ACTION_PACKAGE.md`. Required token permissions: read for the snapshot (Workers Scripts Read, Workers Routes/Domains read where used, D1 read); for upload and deployment Workers Scripts Write; create a short-lived token and revoke it afterwards. Never paste it into chat.
Abort conditions: script refuses (name, hash, binding drift); `strict` upload error; any compare difference other than timestamps and ids; bundle hash of the downloaded script differs; any prior step not recorded. On abort do nothing further; the active version is unchanged because a version upload does not deploy.
Never use the isolated preview configuration (`wrangler.jsonc` in the zip) for production.

## 5. Post-deployment acceptance (G2)
Snapshot compare IDENTICAL (and ChatGPT's independent comparison); active version is the new one with the old id recorded; downloaded script SHA-256 equals the bundle hash (record both if normalised); within 10 minutes `/api/health` OK, collector heartbeats advance, `quorum_rule_state.evaluated_at` advances, section 2 counts not lower, no D1 read spike; every `trading_enabled` false; section 3 verification already passed; then section 6.

## 6. Authenticated dashboard acceptance (OWNER; screenshots only of real pages, never edited)
A. Before deployment (can be done now, on the old Worker): access is enforced (open the dashboard host in a private window: you must be sent to the Cloudflare Access login, not shown content); note the Access application and policy.
B. After deployment (live, authenticated), desktop and phone width. Evidence per item: one screenshot with the page URL visible.
| View | Expected |
|---|---|
| Unified dashboard `/app` and all six tabs | each loads, no error banner |
| Overview, market status | four markets (XAUUSD, US30, BTCUSD, Step Index) each with provider, instrument and account scope |
| Research and Strategy Evolution Lab | runner state is one of the nine states; a silent schedule is never HEALTHY; "unavailable" is shown as unavailable, never 0; governance banner absent after migration |
| Strategy library and lineage | lineage roots shown; no strategy marked eligible without verified scoped evidence |
| Paper research and MTF | paper only; no order control anywhere |
| System health and governance | mode ENFORCING; collectors ONLINE |
| Notifications and delivery history | only DEMO_REVIEW_ELIGIBLE and CRITICAL_RESEARCH_BLOCKER kinds; withdrawn notices show WITHDRAWN_BEFORE_DELIVERY or an owner withdrawal only after a delivered notice; no stale queued eligibility notice delivered |
| Legacy owner terminal evidence | all five items listed as missing until re-recorded with provider and account scope |
Do not fabricate evidence: an item not seen is reported as not seen.

## 7. Credentials and zero-cost operation (G3; OWNER; none done)
- Billing page: record real included Actions minutes, usage this month, and every other repository drawing on the allowance; abort if the projection (idle run about 1-2 billed minutes; 12 runs/day; busy runs up to 50) does not fit. Do not assume the allowance.
- Actions spending limit $0 recorded with date; no payment-bearing Actions budget. The runner's 1200-minute cap is NOT a billing control.
- Private repository settings: Actions allowed; workflow permissions read-only default; secrets `CF_ACCOUNT_ID`, `CF_D1_DATABASE_ID`, `CF_API_TOKEN` (D1-only least privilege) entered by the owner in the repository secrets page; no deploy key from the public repository; no secret in logs.
- Workflow file only from `release/lab-runner-in-private-repo.yml.example`; verified against the approved limits on 2026-12-29: cron `17 */2 * * *`, `timeout-minutes: 50`, `LOOP_MINUTES: 35`, `RUNNER_MAX_JOBS: 40`, `RUNNER_INTERVAL_SECONDS: 7200`, `RUNNER_MONTHLY_MINUTES_CAP: 1200`, `RUNNER_MODE: drain`, `permissions: {contents: read}`, `persist-credentials: false`, `QUORUM_PRIVATE_MODE: required`. Re-verify the pinned action SHAs (`actions/checkout`, `actions/setup-python`) on the day and set the package version and manifest pin `9b8890c3…7602`.
- Emergency disable: repository, Actions, the workflow, Disable workflow; or delete the three secrets. Verify the dashboard shows the schedule silent.

## 8. Seven-day trial (G3 then G4)
Overlap rule: the trial counts toward the 14-day acceptance only if production configuration is unchanged during it and every section 9 criterion was measured from its first day.
Measure daily: billed Actions minutes (Billing page) against the runner estimate; run duration and schedule delay; jobs per run; oldest pending job age; queue backlog and recovery; duplicate-run refusals; interrupted-job recovery; D1 rows read; private-package validation result per run; notification reliability; dashboard health accuracy against what actually happened.
Pass (all): zero charges; billing estimate within 20% of the invoice; no duplicate job completion; no unauthorized strategy promotion; no credential exposure; no unexplained missing run record; no runner-caused critical D1 budget condition.
Pause (stop the schedule, investigate, resume only with approval): estimate error above 20%; two consecutive late runs without a dashboard warning; D1 budget WARNING caused by the runner.
Fail: any pass criterion broken and not explained and fixed.
Abort at once (disable the workflow): any charge or billing warning, allowance exhausted, repeated CRASHED or D1_ERRORS, credential exposure, an unauthorized promotion.
Failure injection: done in isolation by the test suite (`tests/test_drain_runner.py`, 18 tests: crash, stale lease, duplicates, private package unavailable, monthly cap). A deliberate cancellation of a production run is done only by the owner, once, with the schedule otherwise untouched, during the trial; the next run must reap it and resume the job once. Frequency stays at two hours; any change needs measured evidence and a new approval.

## 9. Fourteen-day operational acceptance (G5)
Starts when G2 passes (or earlier only under the overlap rule). Daily record: collectors available and fresh; provider outages shown as degraded, not as healthy; the daily research report delivered exactly once per scheduled day; runner records continuous; research history durable; no unexplained missing data; notifications only for the two permitted kinds and none false; no demo-readiness claim without verified scoped evidence; D1 and Actions consumption stable; zero unauthorized charges; section 2 counts never fall; ordinary interruptions recovered; rollback target still available. A valid NO_EDGE research result is acceptable; no profitable strategy is required. Do not claim acceptance before day 14 has real observations.

## 10. Market and provider readiness (external blockers, separate from deployment blockers)
Status taken from the ledger and the 2026-12-29 holdout query, not re-measured today.
| Market | Position | External blocker |
|---|---|---|
| XAUUSD | Gold `parity_status` PENDING_TRAINING_PARITY; no Gold holdout; two unexplained missing-data gaps; calendar SQL unapplied | authorized training-parity evidence and authoritative calendar evidence, then separate approval |
| US30 | holdout spent (BIQUOTE_AGGREGATE); two unexplained gaps | owner evidence for provider and account scope; no new family to bypass the spent holdout |
| BTCUSD | holdout spent (BIQUOTE_AGGREGATE) | same |
| Step Index | holdout spent (DERIV_PUBLIC); native cTrader feed has four genuine outage gaps; feeds kept separate | owner re-recording of legacy terminal evidence with provider and account scope |
Owner evidence needed: for each terminal-evidence item, the provider, account profile, symbol and the original terminal output, re-recorded so that `execution_status_for` accepts it. No candles, spreads, swaps, execution evidence or calendar rows are manufactured. A blocked market does not stop the other three or the application.

## 11. Remaining blockers by severity
| Severity | Blocker | Owner of action |
|---|---|---|
| Gate-critical | PR #115 and #114 merge and green CI | ChatGPT / owner |
| Gate-critical | Test T1 (`docs/T1_OWNER_PACKAGE.md`): proves strict inheritance, separate activation, the undocumented create-deployment request, the version-list and get-version shapes the script depends on, rollback behaviour and Wrangler's execution of the SQL | owner |
| Gate-critical | Production before-snapshot and independent comparison | owner, ChatGPT |
| Gate-critical | ChatGPT certification; owner approval for G1 | ChatGPT, owner |
| Later gate | Credentials, billing evidence, trial authorization (G3) | owner |
| External | Gold parity and calendar evidence; terminal evidence re-recording | owner / providers |
| Later gate | Proprietary removal authorization (G6) | owner |
