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

## Update (owner-approved read-only follow-up): narrowest supported window
CONFIRMED facts (each from a source named in `docs/evidence/governance-objects-2026-12-29/`):
- Run `52457816626` used head `3d425b5`; its checkout step began 05:37:19Z and its research loop step 05:37:21Z (13:37:19 and 13:37:21 Manila). Workflow `lab-runner.yml`, event `workflow_dispatch`, actor `github-actions[bot]` (the runner's own restart chain; the owner's login appears only on the scheduled run `52429360243`, which had no jobs).
- The first production jobs leased by `gha-52457816626-1` were created at 05:37:33Z (13:37:33 Manila).
- Runs before it (`gha-52419068928-1`, head `8f7f6c1`) ran code with no `rl_identity` at all.
- A start of the runner at `3d425b5` creates exactly these 11 objects and nothing else: `tools/runner_init_delta.py 8f7f6c1 3d425b5` (against an in-memory stand-in) lists the 11 added objects, 0 removed, 0 changed, 0 non-DDL statements. So the capability of this mechanism is demonstrated, not only argued.
- The objects existed no later than the read-only query at about 06:2xZ (14:2x Manila).
INFERRED (not confirmed): the objects were created inside 05:37:21Z to 05:37:33Z (13:37:21 to 13:37:33 Manila) by that runner start, because the runner constructor creates them before it schedules jobs. No exact timestamp exists: D1 stores none, and the run's own log is not retrievable while the run is in progress. Treat the window as "most likely", not as a measurement.
NOT established by any evidence: that no other authorised client also ran the same statements earlier (a local run of post-#113 code with the production token would be indistinguishable in the schema).

Authorization evidence: the workflow, its secrets and its self-restart design pre-date this release and were owner-operated; merging #113 was owner-authorized; no one authorized "creating governance objects at the next restart" as a separate act. This is therefore an unplanned but automatic consequence of an authorized merge, not an authorized migration and not an unauthorized actor.

Alternative evidence sufficient to close the incident without Cloudflare audit logs (none of it bypasses G1): (1) the finished log of run `52457816626` (or of the restart before it) if it shows the runner started on `3d425b5`; (2) the owner's confirmation that no local post-#113 run used the production token before 13:37 Manila; (3) the token's last-used time and the audit-log export, if Cloudflare provides them; (4) the exact schema match already recorded. With (1) and (2) the incident can be closed as "automatic runner initialization"; without them it stays "probable".

## Independent audit evidence (ChatGPT, Cloudflare Audit Logs V2; reported 2026-12-29 15:18 Manila)
CONFIRMED by that audit query (raw events not seen by Claude; summary in `cloudflare-audit-log-chatgpt-2026-12-29.json`): for `quorum-ai-research-db`, window 05:37:15-05:37:40 UTC, 67 successful D1 query events, authentication context `api_token`; earliest matching event 05:37:22.846 UTC (13:37:22.846 Manila), latest in the window 05:37:39.890 UTC (13:37:39.890 Manila).
Correlation with the runner record (all UTC): loop step of run `52457816626` started 05:37:21; first audit event 05:37:22.846 (about 2 seconds later); first jobs of lease `gha-52457816626-1` created 05:37:33; last event in the window 05:37:39.890. A burst of API-token D1 queries that begins about 2 s after the runner loop starts and ends within 7 s of its first scheduling is what a runner start produces. This corroborates the inferred window; it does not change what is confirmed.
STILL NOT established: the SQL text of any event (so that these statements were the `CREATE` statements is inferred, not shown); and which token or client issued them (the audit entry says `api_token`, the runner uses the `CF_API_TOKEN` secret; matching them needs the token identifier in the audit entry, or the run log). A count comparison does not help: the runner constructor issues the same number of D1 calls (39 at both `8f7f6c1` and `3d425b5`, because the ledger set is one multi-statement call), and the 67 events also include the first scheduling queries.
What closes it: (1) the run log of `52457816626` when available; (2) the token identifier or name in the audit entries compared with the repository secret's token; (3) a check that the audit window before 05:37:15Z shows no D1 query events carrying DDL (the 00:42Z-05:37Z runner was running on old code, so many ordinary query events are expected there; only the SQL text or a schema-changing action can distinguish). Narrowed result for now: the window 05:37:22.846-05:37:39.890 UTC (13:37:22.846-13:37:39.890 Manila) contains the earliest D1 API-token activity of the post-#113 runner, and is the best-supported candidate for the creation time. It is a candidate, not a measured creation time.

## Residual limits (superseded in part by the update above)
- The exact creation time (D1 keeps none) and the run logs of `52457816626` (not retrievable while in progress).
- Cloudflare account audit log for 2026-12-29 from 00:00 Manila (2026-12-28 16:00Z): Claude has no access. D1 statements issued through the API by the runner's token may not appear there at all. OWNER: export the audit log entries (sanitised: no token values) and, if available, the API token's last-used time for the token held in the `CF_API_TOKEN` repository secret.
- Whether any other authorised client also ran the same statements.
Evidence preserved: `docs/evidence/governance-objects-2026-12-29/`.

## Decisions and effects (no production write was made by Claude; nothing reapplied or reversed)
- The migration is effectively applied and exact. Whether to run `governance-schema.sql` again is the owner's separate decision; it is idempotent and would change nothing.
- G1 premise changes: cutover package step 3 becomes VERIFY-ONLY (compare the 11 SQL texts and the 14-object count; protected counts). Governance is a runner-side concern from now on: any future runner restart on a newer commit can create schema objects automatically; record that in the maintenance checklist.
- The earlier documentation did say that the Python runner creates these objects; it did not warn that merging #113 would trigger it at the next runner restart. That omission is Claude's.
- Trading remains disabled; production remains NO-GO.
