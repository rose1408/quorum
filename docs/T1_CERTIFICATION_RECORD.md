# T1 certification record (consolidated T1 + T1B + T1C; prepared by Claude 2027-01-01; updated after the independent T1C archive review)
This record maps every acceptance requirement of the ACTUAL T1 owner package (`docs/T1_OWNER_PACKAGE.md`, sections 4 to 7, 8 and 10, and section 11 for T1B) to its evidence. Nothing is waived. Formal certification is ChatGPT's decision (G1 prerequisite); this record does not declare it.
Labels: VERIFIED = Claude inspected the file or re-ran the check. CHATGPT = independently verified by ChatGPT (as reported to Claude, and for T1C also seen by Claude). OWNER = reported by the owner. NOT REVIEWED = the evidence exists per the owner but Claude has not seen it. No item is INFERRED-as-met.

## Evidence sets
| Set | Date | Archive / record | Claude's access |
|---|---|---|---|
| T1 | 2026-12-29 | owner's `C:\quorum-t1` (not in the repository) | NOT REVIEWED; outcomes in `docs/RELEASE_EVIDENCE_final-1.md` addendum |
| T1B | 2026-12-29 | `quorum-t1b-final-evidence.zip` SHA-256 `8b5ca0039b581de617e9f73a74da35c51b4017c5172e8ad127ad22d14f7567f9`; manifest `docs/evidence/t1b-2026-12-29/MANIFEST.sha256` | VERIFIED (60 entries, no secrets; `docs/T1B_CERTIFICATION_RECORD.md`) |
| T1C | 2027-01-01 | `t1c-evidence.zip` SHA-256 `552968cf97d1b409161d2d4473809c664518f85e2982f2f2ce8beb9a183e3c8d` | VERIFIED by Claude (archive supplied 2027-01-01; review steps and results in `docs/evidence/t1c-2027-01-01/README.md`) and CHATGPT (101 unique files, 100 manifest hashes, 20/20, 7 attempts, logs support cycle 2 and the drift rollback) |

## Original acceptance requirements (T1 package section 10) and the later additions
| # | Requirement (source) | Evidence | Status |
|---|---|---|---|
| A1 | After upload the live Worker answers v1; after activation v2, with secret present, plain=hello, D1 bound (s4, s10) | T1: reported success (original secret, variable, D1 binding present at runtime). T1B: upload evidence version `5924d05e-878f-4dc6-b73a-727078f2386b` VERIFIED; runtime OWNER. T1C: checks C3 (upload not live) and C4 (active = new version at 100%, runtime HTTP 200 with the exact v2 text) in BOTH cycles | VERIFIED (T1B upload; T1C events: cycle 1 and 2 activation, HTTP 200 exact v2, first attempt) + OWNER (T1, T1B runtime) |
| A2 | Before/after compare IDENTICAL (s5, s10) | T1B: re-run with the current `snapshot.mjs`, exit 0, `ACTIVE VERSION is the expected` VERIFIED. T1C: C5 both cycles | VERIFIED (T1B; T1C snapshots re-compared by Claude: cycle 1 and 2 after, rolled back and final IDENTICAL, exit 0) |
| A3 | Governance SQL on the throwaway database: 14 objects, re-run clean, UPDATE refused (s7, s10) | T1: 11 statements OK, 14 objects, rerun 0 rows written and 14 kept, `rl_identity` UPDATE/DELETE refused, dummy row intact (OWNER, T1 folder NOT REVIEWED). Supported by Claude's own isolated-database run and tests (`docs/RELEASE_EVIDENCE_final-1.md`; `tests/test_governance_migration.py`). T1B DDL records VERIFIED for the reporting-behaviour question only. Production now holds exactly these objects (read-only check below) | OWNER (T1); not repeated by directive |
| A4 | Cleanup confirmed, nothing else touched (s8, s10) | T1, T1B, T1C: temporary Worker and database deleted, five original databases present, production `43b343b6-…` at 100%, token revoked. ChatGPT verified each; T1C owner-confirmed token revoked and Logs/Traces/Issues off, no custom CPU limit, domains or routes | CHATGPT + OWNER |
| A5 | Rollback verification (s6; observation, not pass/fail) | T1: two rollbacks worked; second needed propagation time. T1B: rollback to `426df376-ed93-45a7-a2b7-b1aea066bdd2`, compare IDENTICAL VERIFIED. T1C: C7 both cycles (active = original, runtime HTTP 200 exact v1, attempts with elapsed times recorded) | VERIFIED (T1B; T1C events and compares) + OWNER (T1) |
| A6 | Drift experiment: cron changed, rollback, record what comes back (s6 step 4) | T1: cron not restored by rollback (OWNER). T1B: drift detected as `schedules.json` DIFFERS, wrong restoration `*/30 * * * *` rejected, `0 3 * * *` restored IDENTICAL VERIFIED. T1C: C6 (drift detected), C8 rollback WITH drift present (runtime restored while cron still `*/10 * * * *`), C9 independent restoration via `PUT /schedules` with the active version unchanged | VERIFIED (T1B; T1C: drift compare exit 1 with only `schedules.json`, rolled-back-with-drift compare exit 1 with only `schedules.json` and the original active version, final compare exit 0) |

## The two T1B gaps, now addressed (not waived)
| T1B criterion | T1C evidence | Status |
|---|---|---|
| 6: second apply/deploy/rollback cycle with every propagation attempt recorded | cycle 1 and cycle 2 both completed; every runtime poll logged (UTC time, elapsed ms, status, response, match) in `events.jsonl`; C12 requires at least 7 recorded attempts | VERIFIED (7 attempts logged with UTC time, elapsed ms, status, response, match flag; both cycles in `events.jsonl`). Limit: every attempt matched at the first poll, so no propagation delay was observed this time |
| 9: rollback performed while drift is present | C8 in cycle 2 | VERIFIED: cycle 2 events (`cron_drift_introduced` 06:46:27.9Z, rollback runtime v1 06:46:35.3Z, `cron_restored_via_api` 06:46:40.3Z), C8 detail and the archived rolled-back snapshot (cron `*/10`, active = original) |
| 12: manual checks (observability off, no CPU limit, no routes/domains, no Access) | owner-confirmed again after T1C: Logs, Traces, Issues OFF; no custom CPU limit, custom domains or zone routes. The API does not report observability or limits, so this cannot be independently inspected by the tools | OWNER |
| 3, 5 (T1B runtime checks) and 11 (governance-table UPDATE/DELETE rejection) | T1C runtime checks: HTTP 200 plus exact response on every step (items 3 and 5); item 11 stays as in A3 (T1 owner report; not repeated by directive) | VERIFIED (3, 5 via T1C events); OWNER (11) |

## Tool corrections that the evidence depends on (all tested locally; no production effect)
`snapshot.mjs` (active-version evidence, annotation normalisation of three keys only), `deploy-inherit.mjs` (activation bound to staged upload evidence, bounded rollback polling and runtime confirmation, second upload after a rollback only when bindings are identical), `t1c.mjs` (fail-closed baselines, step reconciliation, snapshot capture checks, archive and cleanup hardening). Test results: cloud suite 487/487 and T1C 19/19 on the kit commit; CI 6/6 on PR #117 head `4b9ba8931d77300096d635d0c8c9369b7ac12e8b`.

## Outstanding conditions before ChatGPT can certify (none waived)
1. The first T1 folder (`C:\quorum-t1`, 2026-12-29) was never supplied to Claude; its outcomes rest on the owner's report and ChatGPT's final-state check. T1B and T1C re-prove the criteria that matter with the corrected tools, on evidence Claude has inspected. Nothing is waived: if ChatGPT requires the original folder, it is supplied for review.
2. Manual checks (Logs, Traces, Issues OFF; no custom CPU limit, domains or routes) are owner-confirmed; the API cannot report them.
3. ChatGPT's own certification statement.

## Limits that stay true after certification
The throwaway Workers differed from production (no Access, no custom domain, 3 bindings instead of 11). Rehearsal success proves the method, not the production result: the production deployment is protected by the before-snapshot, the `--expect-active` compare, the verified rollback target and the emergency procedure, and is checked again by G2.
