# G3 private runner: ONE owner activation procedure (PREPARED; nothing activated)

Nothing here is active. The private runner stays off until the owner sends the written G3 authorization in section 5. Advisory and paper only. Trading and order execution stay disabled. Research qualification, holdout, risk and demo-eligibility safeguards stay enforced. Times: Manila (UTC+08:00) and UTC.

## 1. What Claude verified (2027-01-02)
| Item | Result | Class |
|---|---|---|
| Private repository | `quorum-private`, private; `main` holds only a README; the verified package sits at commit `c477d1ba…` (the manifest's private commit), 32 commits ahead of `main` on the prepared branch | VERIFIED |
| Package modules | all eight module hashes at `c477d1ba…` equal `MANIFEST.json` (final-1, SHA-256 `9b8890c3…7602`) | VERIFIED |
| Workflow | prepared on branch `g3/runner-workflow-dispatch-only` (manual dispatch only, no schedule); the two-hour schedule is ONE line on `g3/enable-schedule`; no workflow exists on `main` yet (0 workflows) | VERIFIED |
| Filled values | public repo `rose1408/quorum` at exact commit `3d425b550ab9b0c9378841a2c9cbb5a0469eaf89`, package version `final-1`, manifest pin `9b8890c3…7602` (`private_loader` pins the SHA-256 of the manifest bytes) | VERIFIED |
| Pinned Actions | `actions/checkout@11d5960a…` = tag v4 today; `actions/setup-python@a26af69b…` = tag v5 today (both commits exist). | VERIFIED 2027-01-02 |
| Inert workflow removed | the old `private-release.yml` (runs on every push to `main`, 15 minutes each) is deleted on the prepared branch so pushes never bill minutes | VERIFIED in the diff |
| Limits in the file | cron every 2 h at :17 UTC (on the second branch), `timeout-minutes: 50`, `LOOP_MINUTES 35`, `RUNNER_MAX_JOBS 40`, `RUNNER_INTERVAL_SECONDS 7200`, `RUNNER_MONTHLY_MINUTES_CAP 1200`, `RUNNER_MODE drain`, `permissions: contents: read`, `persist-credentials: false`, `QUORUM_PRIVATE_MODE: required`, runs only on `main`, concurrency group queues, never cancels | VERIFIED |
| Runner behaviour | `tests/test_drain_runner.py` 18 of 18, governance/private loader/runtime/profile 64 of 64 pass: second run exits ALREADY_RUNNING (lease under 20 min), monthly cap refuses a run whose worst case (47 min) would exceed 1200, unverifiable package exits 3 without research, missing run history exits 4, governance unavailable stops, claims are fenced and leased, a paused flag `research_paused=1` in `lab_control` pauses research | VERIFIED (isolated tests) |
| GitHub billing (github.com, account `rose1408`) | Actions compute `$0 used / $12.00 included`; storage 0 of 0.5 GB; the Actions budget is `$0.00` with status "Usage blocked", so spending is blocked at the included amount; January gross Actions usage $39.40, 100% discounted (public repository `quorum`); `signal-fusion` $0.31 gross, also discounted; billed amount $0.00 on Jan 1 and Jan 2 | VERIFIED on the billing pages |
| Projection | 12 runs/day, idle 1 to 2 minutes each = about 360 to 720 minutes/month, against about 2,000 Linux minutes (`$12`); the runner's own cap of 1,200 is a self-limit, NOT a billing control | INFERRED from the documented rate; verify in the trial |

Not verifiable by Claude: the private repository's Actions setting and secrets (API paths blocked), who else draws the allowance beyond the two repositories shown.

## 2. Findings that change the order of work
1. The private repository's `main` has no package and no workflow: the prepared branch must be merged first (one pull request: branch `g3/runner-workflow-dispatch-only` into `main`).
2. `private-release.yml` would have run on every push to `main` once Actions is enabled; it is removed on the prepared branch. Do not restore it.
3. The run-lock does not span repositories: while BOTH the public `lab-runner.yml` (continuous, every 53 minutes) and the private runner work, research and D1 reads double. The January 1 D1 total was already in the CONSTRAINED band (3.29M). Hence the public runner is disabled right after the first verified manual private run (step 7), never before.
4. A Cloudflare user token with D1 Edit applies to the whole account's D1 databases as far as the dashboard shows (no per-database scope seen); the runner only ever touches `quorum-ai-research-db`. This residual risk is accepted only with a short expiry and rotation (step 3).
5. `quorum-g1-production-safeguards` (starts 2027-01-01, expires 2027-01-02, D1 Edit, Workers Scripts Read): not a runner credential; recommend revoking it now (see `docs/G2_ACCEPTANCE_SUPPLEMENT.md`). Keep `quorum-github-collector (D1 edit only)`.

## 3. Owner steps (about 40 minutes); in order; stop at any mismatch
1. **Token.** Cloudflare, My Profile, API Tokens, Create Token, custom: name `quorum-private-runner (D1 edit only)`; permission Account, D1, Edit only (nothing else); this account only; expiry 90 days; no IP filter needed. Copy the value once. Never paste it into chat.
2. **Billing record (ledger).** github.com, Settings, Billing: write down the Actions compute line (`used / included`), the Actions budget (must show `$0.00`), and the date. If the budget is not `$0.00`, stop.
3. **Enable Actions in the private repository.** `rose1408/quorum-private`, Settings, Actions, General: allow Actions; Workflow permissions: read-only; leave fork pull-request settings at the strictest. Do not enable anything else.
4. **Secrets (you type them).** Settings, Secrets and variables, Actions, New repository secret, three times: `CF_ACCOUNT_ID` (the account id), `CF_D1_DATABASE_ID` (the id of `quorum-ai-research-db`, ends `e369`), `CF_API_TOKEN` (the new token). No Environment, no variable, no other secret. Claude never sees them.
5. **Merge the prepared branch** into `main` of the private repository (ChatGPT merges on your written approval at the head it states). Then Actions shows ONE workflow, `Quorum research runner (private drain mode)`, and no other.
6. **First run (manual).** Actions, that workflow, Run workflow, branch `main`. Expect: the run ends successfully in under 50 minutes, the dashboard System tab shows a run, and the Billing page shows about 1 to 50 billed minutes. Send ChatGPT the run page and the Billing line.
7. **Disable the public runner.** Only after step 6 is verified: public `rose1408/quorum`, Actions, "Quorum research runner (Strategy Evolution Lab)", Disable workflow (do not delete the file). Confirm its schedule is silent.
8. **Start the schedule** only after your separate written authorization in section 5: merge the second prepared branch (`g3/enable-schedule`, one line). The dashboard must show the next run within two hours.

## 4. Emergency stop (about 2 minutes, in this order)
1. Private repository, Actions, the workflow, Disable workflow.
2. If a run is in progress: cancel it (its job leases expire and the next run resumes each job once).
3. Delete the three repository secrets (the token then cannot be used from GitHub).
4. Revoke the `quorum-private-runner` token in Cloudflare.
5. Optional pause of research from the database side: set `lab_control.research_paused` to `1` (owner action only).
6. Re-enable the public runner only with ChatGPT's agreement (step 7 reversed), so research never stops silently.
Abort triggers: any charge or billing warning, allowance exhausted, repeated CRASHED or D1_ERRORS, credential exposure, an unauthorized promotion, or a D1 budget WARNING caused by the runner.

## 5. Exact written G3 trial authorization (send only when ready; replace the brackets)
"I authorize the seven-day private research-runner trial for Quorum AI, effective [date and time Manila / UTC], on repository `rose1408/quorum-private` only: the workflow `lab-runner.yml` from merge commit [head ChatGPT states], public commit `3d425b550ab9b0c9378841a2c9cbb5a0469eaf89`, package `final-1`, manifest SHA-256 `9b8890c393803dbac1f450e16d9971d5024b28bc2417354ba09a0a663e037602`, one run every two hours (cron `17 */2 * * *` UTC), at most 40 jobs and 35 minutes of loop time per run (timeout 50 minutes), monthly self-limit 1200 estimated minutes, drain mode, advisory and paper only. The Actions spending limit stays at $0 and no spending is authorized. I confirm that I entered the three D1-only secrets myself. The public runner is disabled after the first verified manual run. Abort immediately on any charge or billing warning, allowance exhaustion, repeated CRASHED or D1_ERRORS, credential exposure or unauthorized promotion. Trading and order execution remain disabled, governance remains verify-only, and no holdout, gate or eligibility rule is relaxed. Continuing beyond seven days needs a new decision."

## 6. Overlap of the trials (14-day operational acceptance, G5)
- G5 day 1 is 2027-01-02 13:21 Manila (05:21 UTC, owner's G2 acceptance time) so long as production configuration does not change; the seven-day trial counts inside it if every criterion is measured from its first day (`docs/FINAL_CUTOVER_PACKAGE.md` sections 8 and 9).
- The switch from the public to the private runner is a planned change to research infrastructure, not to the Worker. ChatGPT must rule, before step 7, whether it keeps the G5 clock running; without a ruling the G5 clock counts from the runner switch.
- Daily measurements start the day of the first private run: billed minutes versus estimate (within 20%), duration, jobs per run, oldest pending job, duplicate refusals, interruption recovery, D1 rows read (CONSTRAINED and CRITICAL bands 2.8M and 3.8M), notifications (only `DEMO_REVIEW_ELIGIBLE` and `CRITICAL_RESEARCH_BLOCKER`).
- One deliberate cancellation of a production run is done by the owner once during the trial; the next run must reap it and resume the job once.

## 7. Open items (tracked, no new development)
Paper trades above the risk cap; Discovery versus Reports rejection counts; instrument metadata coverage; dataset qualification; calendar SQL unapplied; Gold holdout unspent; parity `PENDING_TRAINING_PARITY`.
