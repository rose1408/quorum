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
5. `quorum-g1-production-safeguards` (started 2027-01-01, D1 Edit and Workers Scripts Read) was REVOKED on 2027-01-02 after 13:29 Manila on the owner's approval: it is not a runner credential (it started after the audit events of the token that the public runner's secret matches), and the collectors' heartbeats kept advancing afterwards (deriv 05:30:25 UTC, cloud collector 05:30:43 UTC, news collector, research runner). `quorum-github-collector (D1 edit only)` is preserved; 5 tokens remain listed.
6. The Step Index collector's restart job also runs `gh workflow run lab-runner.yml` as an independent nudge, with `continue-on-error: true`. Disabling the public runner therefore makes that one step report a failure but never fails the collection job: the collectors are preserved. No change to any collector or other workflow is made.

## 2a. Owner-approved decisions (2027-01-02, 13:29 Manila)
Remove `private-release.yml` before enabling private Actions; keep the verified package and the pinned Action hashes; verify the first manual private run through the controlled handover below; disable ONLY the public research runner after that verification and keep every market-data collector and other workflow; revoke `quorum-g1-production-safeguards` (done) and keep `quorum-github-collector`; keep the $0 Actions spending protection and the 1,200-minute cap; least-privileged D1 credential with the shortest practical expiry covering the trial plus contingency. Evidence collected since G2 acceptance is preserved as baseline. The seven-day and fourteen-day trials START TOGETHER when the private runner takes over (section 6). The recurring schedule and the private runner need the separate written G3 authorization (section 5).

## 2b. Minimum unavoidable owner actions (everything else is done by ChatGPT or Claude)
1. Cloudflare: create ONE token, D1 Edit only, expiry 21 days (step 1).
2. GitHub billing: read the Actions compute line and the `$0.00` budget (step 2).
3. Private repository: allow Actions, then type the three secrets yourself (steps 3 and 4).
4. Authorize ChatGPT in writing to merge the prepared branch into the private `main` (step 5).
5. Press "Run workflow" once (step 6).
6. Press "Disable workflow" on the public runner after Claude and ChatGPT confirm the handover checks (step 7).
7. Send the written G3 authorization (section 5); ChatGPT merges the one-line schedule branch (step 8).

## 3. Owner steps (about 40 minutes); in order; stop at any mismatch
1. **Token.** Cloudflare, My Profile, API Tokens, Create Token, custom: name `quorum-private-runner (D1 edit only)`; permission Account, D1, Edit only (nothing else); this account only; expiry 21 days from today (14-day acceptance plus about 7 days of contingency; rotate it if the trial is extended); no IP filter needed. Copy the value once. Never paste it into chat.
2. **Billing record (ledger).** github.com, Settings, Billing: write down the Actions compute line (`used / included`), the Actions budget (must show `$0.00`), and the date. If the budget is not `$0.00`, stop.
3. **Enable Actions in the private repository.** `rose1408/quorum-private`, Settings, Actions, General: allow Actions; Workflow permissions: read-only; leave fork pull-request settings at the strictest. Do not enable anything else.
4. **Secrets (you type them).** Settings, Secrets and variables, Actions, New repository secret, three times: `CF_ACCOUNT_ID` (the account id), `CF_D1_DATABASE_ID` (the id of `quorum-ai-research-db`, ends `e369`), `CF_API_TOKEN` (the new token). No Environment, no variable, no other secret. Claude never sees them.
5. **Merge the prepared branch** into `main` of the private repository (ChatGPT merges on your written approval at the head it states). Then Actions shows ONE workflow, `Quorum research runner (private drain mode)`, and no other.
6. **First run (manual), controlled handover.**
   a. Before you press the button, tell Claude. Claude reads the queue through the connector: `SELECT status,COUNT(*) FROM lab_jobs GROUP BY status` must show no RUNNING or leased job (today: 4,653 DONE, 1 DEAD), and the public runner heartbeat must be recent.
   b. Actions, that workflow, Run workflow, branch `main`, once.
   c. Duplicate execution is prevented by the database, not by luck: a job is unique on (kind, idem key), every claim carries a fence number and an expiring lease owner, so two runners cannot both complete the same job; the private run is also bounded to 40 jobs and 35 minutes.
   d. Claude then checks through the connector: the run row exists in `lab_runner_runs` with a stop reason such as IDLE_DRAINED; `SELECT kind,idem_key,COUNT(*) FROM lab_jobs GROUP BY 1,2 HAVING COUNT(*)>1` returns no row; no job has two owners; protected counts (holdouts 3, rejections 274 or more, experiments 326 or more, states 568 or more, datasets 23, calendar 0) are not lower; the governance rows and the lifecycle table show no unexpected change; the D1 read budget is not CRITICAL; the Billing page shows about 1 to 50 billed minutes. Claude reports PASS or FAIL in one message.
7. **Disable the public runner.** Only after Claude and ChatGPT report step 6 PASS: public `rose1408/quorum`, Actions, "Quorum research runner (Strategy Evolution Lab)", Disable workflow (only that one; do not delete the file; do not touch the collectors, news collector or tests). Its run in progress may finish or be cancelled; leased jobs resume once. Claude confirms the collectors' heartbeats keep advancing.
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
"I authorize the seven-day private research-runner trial for Quorum AI, effective [date and time Manila / UTC] (this moment starts BOTH the seven-day trial and the fourteen-day acceptance), on repository `rose1408/quorum-private` only: the workflow `lab-runner.yml` from merge commit [head ChatGPT states], public commit `3d425b550ab9b0c9378841a2c9cbb5a0469eaf89`, package `final-1`, manifest SHA-256 `9b8890c393803dbac1f450e16d9971d5024b28bc2417354ba09a0a663e037602`, one run every two hours (cron `17 */2 * * *` UTC), at most 40 jobs and 35 minutes of loop time per run (timeout 50 minutes), monthly self-limit 1200 estimated minutes, drain mode, advisory and paper only. The Actions spending limit stays at $0 and no spending is authorized. I confirm that I entered the three D1-only secrets myself. The public runner is disabled after the first verified manual run. Abort immediately on any charge or billing warning, allowance exhaustion, repeated CRASHED or D1_ERRORS, credential exposure or unauthorized promotion. Trading and order execution remain disabled, governance remains verify-only, and no holdout, gate or eligibility rule is relaxed. Continuing beyond seven days needs a new decision."

## 6. The two trials start together (owner decision, 2027-01-02)
- T0 is the moment named in the written authorization, when the private runner takes over (first authorized scheduled run; the public runner is already disabled). The seven-day trial (G4) and the fourteen-day operational acceptance (G5) both start at T0 and run concurrently; they end at T0 plus 7 days and T0 plus 14 days.
- Preserved, not discarded: all evidence collected since the G2 acceptance (2027-01-02 13:21 Manila) stays in the ledger as pre-trial baseline (G2 reports, the read budget series, collector health, the handover checks).
- Conditions for the overlap: the Worker production configuration stays unchanged during the window; every acceptance criterion is measured from T0; the runner switch happens BEFORE T0, so it is not a change inside the window.
- Daily measurements from T0: billed minutes versus estimate (within 20%), duration, jobs per run, oldest pending job, duplicate refusals, interruption recovery, D1 rows read (CONSTRAINED 2.8M, CRITICAL 3.8M), notifications (only `DEMO_REVIEW_ELIGIBLE` and `CRITICAL_RESEARCH_BLOCKER`), dashboard health accuracy, zero charges.
- One deliberate cancellation of a run is done by the owner once during the trial; the next run must reap it and resume the job once.

## 7. Open items (tracked, no new development)
Paper trades above the risk cap; Discovery versus Reports rejection counts; instrument metadata coverage; dataset qualification; calendar SQL unapplied; Gold holdout unspent; parity `PENDING_TRAINING_PARITY`.
