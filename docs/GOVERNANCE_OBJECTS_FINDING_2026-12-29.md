# Finding: governance objects appeared in production (2026-12-29) - investigation record
Status: PROBABLE CAUSE ESTABLISHED FROM CIRCUMSTANTIAL EVIDENCE; NOT CONFIRMED BY AUDIT OR RUN LOGS. No attribution to the owner or ChatGPT: both state they did not apply it, and the evidence points to an automatic mechanism.

## What was observed (read-only, Claude, D1 connector)
- Morning inspection: none of `rl_identity`, `rl_reservations`, `rl_exp_claims` or their indexes and triggers existed.
- Afternoon (about 06:2x UTC, 14:2x Manila): all 14 objects exist (3 tables, 2 named indexes, 6 triggers, 3 automatic indexes); all three tables are empty; protected counts unchanged.
- Exact schema comparison (whitespace-normalised `sqlite_master.sql`, all 11 objects with SQL including all six triggers): IDENTICAL to the approved SQL of PR #115 (`cloud/governance-schema.sql`, SHA-256 `b9462195a8b2e8ff...`) AND IDENTICAL to what the Python `ResearchLedger` creates. The old SQL on `main` creates only `rl_identity`, so it cannot have been the source. Evidence file: `docs/evidence/governance-objects-2026-12-29/production-schema.json`.

## Mechanism that fits (circumstantial)
1. The code that creates these objects (`rl_identity`, `rl_reservations`, `rl_exp_claims` inside `quorum/research_ledger.py`) was introduced by PR #113 (commit `3d425b5`, merged 2026-12-29 01:01:46Z / 09:01 Manila). Before it the file contained no `rl_identity` (0 occurrences at `8f7f6c1`).
2. The existing public research runner (`.github/workflows/lab-runner.yml`, secrets `CF_ACCOUNT_ID`, `CF_D1_DATABASE_ID`, `CF_API_TOKEN`) runs `ResearchLedger(conn)` at every start (`quorum/lab_runner.py`, line commented "idempotent: creates rl_* tables and their append-only triggers"). It re-dispatches itself (`workflow_dispatch` by `github-actions[bot]`) after each loop.
3. Run `52419068928` started 00:42:27Z on head `8f7f6c1` (before #113) and ran its research job until 05:32:57Z, so it could not create them. The first run on head `3d425b5` is `52457816626`, created 05:37:08Z (13:37 Manila), checkout 05:37:19Z; it is still in progress. The scheduled run `52429360243` (01:58Z, head `3d425b5`) has no jobs (cancelled before running). The newest `lab_jobs` update in production is 05:38:53Z, i.e. the runner was working right after that start.
4. This is consistent with: morning inspection (before 05:37Z) found nothing; the afternoon inspection found the objects.
Consequence: no human or Cloudflare dashboard action is needed to explain it; it is a side effect of merging #113 and a normal runner restart, using the existing public runner and its existing secrets. It is not the private runner and no schedule was activated by Claude.

## What is NOT established
- The exact creation time (D1 keeps none) and the run logs of `52457816626` (not retrievable while in progress).
- Cloudflare account audit log for 2026-12-29 from 00:00 Manila (2026-12-28 16:00Z): Claude has no access. D1 statements issued through the API by the runner's token may not appear there at all. OWNER: export the audit log entries (sanitised: no token values) and, if available, the API token's last-used time for the token held in the `CF_API_TOKEN` repository secret.
- Whether any other authorised client also ran the same statements.
Evidence preserved: `docs/evidence/governance-objects-2026-12-29/`.

## Decisions and effects (no production write was made by Claude; nothing reapplied or reversed)
- The migration is effectively applied and exact. Whether to run `governance-schema.sql` again is the owner's separate decision; it is idempotent and would change nothing.
- G1 premise changes: cutover package step 3 becomes VERIFY-ONLY (compare the 11 SQL texts and the 14-object count; protected counts). Governance is a runner-side concern from now on: any future runner restart on a newer commit can create schema objects automatically; record that in the maintenance checklist.
- The earlier documentation did say that the Python runner creates these objects; it did not warn that merging #113 would trigger it at the next runner restart. That omission is Claude's.
- Trading remains disabled; production remains NO-GO.
