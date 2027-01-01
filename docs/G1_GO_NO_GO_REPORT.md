# G1 GO / NO-GO report (prepared by Claude 2027-01-01; nothing here has been executed against production)

## Decision today: NO-GO (conditional; every remaining condition is an action, none needs development)
Final-1 identity (unchanged): public software commit `3d425b550ab9b0c9378841a2c9cbb5a0469eaf89`; private build commit `c477d1ba31fd97aafb237e7457400bd8732e924e`; bundle `worker.single.mjs` 538,050 bytes SHA-256 `96996b3955c3eb4449643cd125ad46657953e397f81c5689189b42dc4482e987`; manifest pin `9b8890c393803dbac1f450e16d9971d5024b28bc2417354ba09a0a663e037602`. No defect found; not rebuilt.
Production Worker `quorum-ai`: rollback baseline version `43b343b6-dd9e-4c16-a169-25a7a839e200` at 100% (ChatGPT-verified 2027-01-01; Claude's connector sees the Worker but cannot read versions, so this rests on ChatGPT and is re-taken on the day).

## G1 prerequisites (from `docs/FINAL_CUTOVER_PACKAGE.md` section 0)
| Prerequisite | State | Who |
|---|---|---|
| PR #115 (migration SQL) merged with green CI | DONE: `a79dc97eb41e90f8bc2484e1ccce5a7e6f44e6b4` | ChatGPT |
| PR #117 (T1B/T1C records, tools, owner and G1 packages) merged with 6/6 CI | DONE: merge commit `85005eeb0c09c84236b52267f0d5ebcd64115cb4` | ChatGPT, owner-authorized |
| PR #114 (docs) merged with green CI | DONE: merge commit `fa41ebdd15d4616511bfd2362bb833f32681d7de` (parents `a79dc97e…` and `1df80a61…`, verified by Claude and ChatGPT); main's tree equals #114's head tree | ChatGPT, owner-authorized |
| Isolated deployment-method test passed and returned | T1 + T1B + T1C done; T1C archive independently reviewed by ChatGPT and Claude (20/20, 101 files, hashes match); record `docs/T1_CERTIFICATION_RECORD.md` | ChatGPT to certify |
| ChatGPT certification | NOT YET | ChatGPT |
| Production before-snapshot, independently compared | NOT YET (repeat on the day: checkpoint 1) | owner, ChatGPT |
| D1 read budget not CRITICAL | Claude's read-only reading 2027-01-01 (below); repeat on the day with the owner command | owner |
| Time Travel bookmark recorded | NOT YET (commands in `OWNER_ACTION_PACKAGE.md` day-of block): `npx wrangler@4.177.0 d1 time-travel info quorum-ai-research-db` needs the owner's Wrangler (Claude has no Wrangler); window 7 days on Free, 30 on Paid | owner |
| Owner approval of the exact cutover | NOT YET (request below) | owner |
Also open and independent of G1 mechanics: governance incident closure (see section 5).

## Production state re-checked by Claude (read-only, 2027-01-01 ~05:40 UTC, D1 connector)
- `quorum-ai-research-db` `f1aabc02-5767-4b88-be14-25677092e369`: 14 governance catalogue entries; `rl_identity`, `rl_reservations`, `rl_exp_claims` all 0 rows; protected counts unchanged from 2026-12-29: `rl_holdouts` 3, `rl_rejections` 274, `rl_experiments` 326, `rl_states` 568, `rl_datasets` 23, `lab_calendar_evidence` 0. File size 31,862,784 bytes. No write was made (`changes` 0, `rows_written` 0).
- D1 databases: exactly the five originals (`music-inc-demo-db`, `music-inc-finance-db`, `quorum-ai-recovery-drill`, `quorum-ai-research-db`, `premium-fusion-ai-research-db`); no `quorum-t1c-test-db`, no temporary database.
- Not readable by Claude: Worker versions, bindings, cron, secrets, observability, Access (connector limits). These come from the owner's snapshot.

## Governance migration: VERIFY-ONLY
Production already holds the 11 governance objects, identical to the merged SQL (`cloud/governance-schema.sql`, SHA-256 `b9462195a8b2e8ff9dc9617d5d7ddf6a1692b8b23fe6fee7900d247b979be20d`). Do not run, reverse or drop anything. The cutover verification is the four queries of `FINAL_CUTOVER_PACKAGE.md` section 3 with expected 14 entries, three empty governance tables (unless the runner has legitimately written), protected counts not lower.

## Preservation, rollback and recovery readiness (internally complete)
- Configuration preservation: API version upload with `inherit` bindings and `bindings_inherit=strict` (`deploy-inherit.mjs`, SHA-256 `cb98f186569cd58996b63aa1da88f63d1a9d9f0e62c1d79187d98ae57ae8c77a`; `snapshot.mjs` `8c748c18a7f22311ba2975ec2ab1514177b935ec1696aafca364b70f6c1eaf3e`); production mode additionally requires the final-1 hash and the 7 plain / 3 secret / 1 D1 shape; rehearsed on Cloudflare three times (T1, T1B, T1C) and tested locally (cloud suite 487/487).
- Rollback: `--rollback 43b343b6-dd9e-4c16-a169-25a7a839e200` (typed `ROLLBACK quorum-ai 43b343b6`), bounded polling, then snapshot compare with `--expect-active`. Rehearsed repeatedly, including with cron drift present. Hazards recorded: a Worker rollback does not restore cron; never edit variables, secrets or cron in the dashboard after a rollback.
- Cron: production `* * * * *` (one trigger); restore by dashboard or `PUT .../schedules` (`FINAL_CUTOVER_PACKAGE.md` 1b), proven independently in T1C.
- Database: Time Travel only on separate written owner approval (1c). The additive governance objects need no schema action on rollback.
- Emergency triggers and the ten-minute procedure: `FINAL_CUTOVER_PACKAGE.md` section 1.

## Read budget (Claude, read-only, `quorum_read_budget`; the worker's own thresholds: daily 4,000,000; CONSTRAINED from 70% = 2,800,000; CRITICAL from 95% = 3,800,000)
Rows read per day: 12-26 1,732,269; 12-27 1,875,824; 12-28 3,539,430 (CONSTRAINED level, below CRITICAL); 12-29 2,226,906; 12-30 2,154,731; 12-31 2,178,432; 2027-01-01 1,307,057 (partial day). No day reached CRITICAL since 12-26; the last three full days are NORMAL. These are Quorum's own tracked reads, not Cloudflare's billing analytics; the owner compares with the D1 metrics page on the day.

## PR relationship (verified 2027-01-01)
#114 merged as `fa41ebdd15d4616511bfd2362bb833f32681d7de`. #117 (head `3ddbca166029cbe051a63630565c71cbd162865c`, CI 6/6) was merged by ChatGPT with owner authorization as merge commit `85005eeb0c09c84236b52267f0d5ebcd64115cb4` (parents `fa41ebdd…` and `3ddbca16…`); no rebase or force push was needed. ChatGPT's post-merge Cloudflare check: five database UUIDs preserved, production `43b343b6-dd9e-4c16-a169-25a7a839e200` at 100%, protected counts 3/274/326/568/23/0, governance tables empty, 0 rows written. Claude's read-only check of `main` before that merge: `cloud/dist/worker.single.mjs` of the public repo is byte-identical at `3d425b5`, `a79dc97` and `main` (that in-repo file is not the private final-1 bundle, which stays `96996b39…`), and the only workflow change since `3d425b5` is the #116 test timeout. The small documentation PR that carries the day-of corrections, certification updates and incident assessment follows #117 and changes no code, workflow or runtime.

## Exact production deployment approval request (to be sent ONLY after every row above is DONE; values in brackets are filled on the day)
"I approve, in writing, cutover of production Worker `quorum-ai` (account [id]) from version `43b343b6-dd9e-4c16-a169-25a7a839e200` to the version uploaded from bundle `worker.single.mjs` SHA-256 `96996b3955c3eb4449643cd125ad46657953e397f81c5689189b42dc4482e987`, by API version upload with strict inheritance of all 11 existing bindings and a separate activation, using `deploy-inherit.mjs` SHA-256 `cb98f186…`. The governance schema step is verify-only. Preconditions confirmed: before-snapshot `before2` IDENTICAL to `before` and independently compared by ChatGPT; D1 read budget [not CRITICAL]; Time Travel bookmark [recorded]; rollback target as above. Time window: [Manila / UTC]. Abort conditions: any script refusal, strict error, compare difference, hash mismatch. Trading stays disabled; the private runner is NOT activated."

## G2 to G6 execution steps (prepared; none activated)
- G2 post-deployment acceptance (owner + ChatGPT; same day): snapshot compare IDENTICAL with `--expect-active`; downloaded script SHA-256 equals the bundle hash; within 10 minutes `/api/health` OK, collector heartbeats advance, `quorum_rule_state.evaluated_at` advances, counts not lower, no D1 read spike, every `trading_enabled` false; authenticated dashboard acceptance (`FINAL_CUTOVER_PACKAGE.md` section 6, screenshots of real pages only). Any rollback trigger: emergency procedure.
- G3 go for private runner trial (separate owner decision): G2 passed; private package verified (`docs/PRIVATE_PACKAGE_PREPARATION.md`; private branch `prep/private-package` head `09fcf70…`, private `main` still the initial commit); Actions spending limit $0 recorded; allowance verified on the billing page; the owner enters the three repository secrets on GitHub (`CF_ACCOUNT_ID`, `CF_D1_DATABASE_ID`, `CF_API_TOKEN` D1-only); workflow from the approved example only; written authorization of `docs/TRIAL_AUTHORIZATION_REQUEST.md`. Not done; no secret is requested in chat.
- G4 seven-day trial: daily measurements and pass/pause/abort rules in `FINAL_CUTOVER_PACKAGE.md` section 8 (billing estimate within 20%, zero charges).
- G5 fourteen-day acceptance: section 9.
- G6 proprietary source removal: only after a separate authorization per `docs/PROPRIETARY_REMOVAL_APPROVAL_PACKAGE.md`; no history rewrite without its own approval.
External blockers unchanged (Gold parity `PENDING_TRAINING_PARITY` and calendar evidence, calendar SQL unapplied, spent holdouts, owner terminal evidence): they do not block deployment and are not worked around.

## 5. Governance incident (open; strongly corroborated, not conclusively proven)
Directly observed: the public workflow run `52457816626` (head `3d425b5`, `workflow_dispatch` by `github-actions[bot]`) started `python -m quorum.lab_runner` at 05:37:21Z with the repository secrets `CF_API_TOKEN` and `CF_D1_DATABASE_ID`; it succeeded and ended 10:32:02Z; its log prints no SQL. Cloudflare audit events (ChatGPT): 67 D1 queries authenticated by an API token with identifier `83a6db0f1309217ad5a2e8fd540efe4e`, user agent `Python-urllib/3.12`, first event 05:37:22.846Z. Reproduced: the D1 size-lag and DDL-reporting behaviour on throwaway databases (T1B). Inferred: schema creation at about 05:37:32Z. Additional read-only evidence (2027-01-01): the repository's four workflows that use `CF_API_TOKEN` are `deriv-collector`, `lab-runner`, `news-collector` and `tick-import`; in the preserved run list (60 runs) the only run started or active near 05:37Z was `52457816626` (the previous runner run `52419068928` had ended at 05:32:57Z; the next collector run started 05:55Z), which makes a concurrent workflow an unlikely source of the 25-second burst (the run list is a snapshot and may be incomplete, so this is corroboration, not proof). The repository secrets list (names, created and updated times) is blocked through Claude's proxy, so the token-to-secret match stays unverified, as do the exact statements. Needed to close: the owner or ChatGPT compares, by names and identifiers only, the token behind the repository secret with that identifier. Migration step stays verify-only.

### 5a. Risk assessment (no attribution invented; incident stays OPEN)
Impact, verified: the only production change is 14 governance objects (3 tables, 2 named indexes, 6 triggers, 3 automatic indexes) identical to the approved `cloud/governance-schema.sql`. The three tables hold 0 rows; the protected counts are unchanged (holdouts 3, rejections 274, experiments 326, states 568, datasets 23, calendar 0) in Claude's read-only queries (2027-01-01 about 05:40Z and 08:19Z) and ChatGPT's post-merge check. The append-only triggers add protection; nothing was deleted or reset; no order, trade or schedule is involved.
Mechanism, documented (`docs/GOVERNANCE_OBJECTS_FINDING_2026-12-29.md`): the public runner constructs `ResearchLedger` at start, which creates exactly these 11 statements' objects; run `52457816626` was the first start on a commit containing that code. The capability is demonstrated; the timing (about 05:37:21Z to 05:37:33Z) is inferred.
What is NOT known: whether the API token `83a6db0f1309217ad5a2e8fd540efe4e` seen in the 67 audit events is the repository secret `CF_API_TOKEN`; what the 67 statements were; and whether any other authorised client with the same token ran the same code earlier. No evidence of a second actor exists, and none has been ruled out.
Scenarios and what each means:
| Outcome of the owner or ChatGPT comparison (names and identifiers only) | Consequence | Action |
|---|---|---|
| The secret's token is `83a6db0f…efe4e` | Incident closes as an automatic, unplanned but owner-operated side effect of merging #113 | Record the confirmation here; migration step stays verify-only |
| A different token is `83a6db0f…efe4e` | A second credential with D1 write on the production database was active on 2026-12-29; data integrity still shows no change | Owner identifies and, if not needed, revokes it; ChatGPT extends the audit query to that token across the period; G1 approval waits for that |
| The comparison cannot be made | Remains open; severity for data integrity is low, attribution unresolved | Keep open; ChatGPT decides whether it blocks G1 |
Residual risk now: low for data integrity (verified), unresolved for attribution. Nothing in this assessment changes the verify-only migration, trading-disabled or private-runner-inactive status.
