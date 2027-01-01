# T1B certification record (prepared by Claude 2026-12-29 from the owner's evidence archive; FORMAL CERTIFICATION NOT DECLARED)
Labels: VERIFIED = Claude inspected the file or re-ran the check; CHATGPT = independently verified by ChatGPT per its report; OWNER = reported by the owner, not in the archive; INFERRED; NOT EVIDENCED.

## Archive
`quorum-t1b-final-evidence.zip` SHA-256 `8b5ca0039b581de617e9f73a74da35c51b4017c5172e8ad127ad22d14f7567f9`: VERIFIED integrity (60 entries: 5 DDL records, 6 snapshot sets of 9 files, 1 upload evidence); no `.salt`, token or credential pattern, no e-mail address; bundle and commit hashes only. Manifest: `docs/evidence/t1b-2026-12-29/MANIFEST.sha256`.

## Criteria (from `T1_OWNER_PACKAGE.md` sections 3-6b, 10)
| # | Criterion | Result | Basis |
|---|---|---|---|
| 1 | Strict-inheritance upload, separate activation | MET | upload evidence: version `5924d05e-878f-4dc6-b73a-727078f2386b` (number 3), previous = active-at-upload `426df376-ed93-45a7-a2b7-b1aea066bdd2`; `t1b-after` active_meta = `5924d05e-...` (VERIFIED) |
| 2 | Compare before vs after: IDENTICAL, expect-active | MET (API-visible items) | re-run with the current `snapshot.mjs`: exit 0, `ACTIVE VERSION is the expected 5924d05e-...` (VERIFIED) |
| 3 | Runtime after activation | OWNER | no transcript in the archive |
| 4 | Rollback to the original version; active version restored | MET | `t1b-rolledback` active = `426df376-...`; compare with `--expect-active`: exit 0 (VERIFIED) |
| 5 | Runtime after rollback (RUNTIME CONFIRMED) | OWNER | handover states confirmed; no transcript |
| 6 | Second apply/deploy/rollback cycle to record propagation attempts (T1B step 6) | NOT EVIDENCED | one upload evidence file and one rolled-back snapshot only; first T1 observed propagation delay on a second rollback (OWNER/CHATGPT, earlier evidence not reviewed by Claude). NOT waived: decision needed (see below) |
| 7 | Cron drift detected | MET | `t1b-drift-before-rollback`: cron `*/10 * * * *` (created 09:37:51Z); compare vs before: DIFFERS `schedules.json`, exit 1 (VERIFIED) |
| 8 | Wrong restoration rejected; correct restoration verified | MET | `t1b-recovered`: `*/30 * * * *` (09:48:59Z): DIFFERS, exit 1; `t1b-recovered-final`: `0 3 * * *` (10:01:10Z): IDENTICAL, exit 0, active unchanged `426df376-...` (VERIFIED) |
| 9 | Rollback performed WHILE drift is present | NOT PERFORMED | in the archive the drift was applied after the rollback (active already `426df376-...`). The earlier T1 reported that rollback does not restore cron (OWNER/CHATGPT; its files are in the owner's `C:\quorum-t1`, not reviewed by Claude). Not waived |
| 10 | DDL metadata experiment with the production runner's code | MET (as reproduction) | five records, DB uuid `1e4a0b57-fbe3-41a9-9257-d5d57e4854b2` on every stage, name verified, git revisions `8f7f6c1` (baseline, table, ledger 1) and `3d425b5` (ledger 2, row), tracked files clean (VERIFIED) |
| 11 | Governance tables reject UPDATE/DELETE; row preservation | OWNER | no output in the archive |
| 12 | Manual checks (observability disabled, no CPU limits, no routes/domains, no Access, no providers) | OWNER | the API does not report observability or limits (`NOT REPORTED` in every compare), so these are not independently inspected |
| 13 | Cleanup; production unchanged | CHATGPT + OWNER | Worker and database deleted, five original databases present, production Worker `43b343b6-dd9e-4c16-a169-25a7a839e200` at 100%; token revoked (OWNER) |

## What the DDL records show (VERIFIED from the files)
Baseline (8f7f6c1): catalogue count 1, `PRAGMA page_size` 4096 returned, `PRAGMA page_count` REFUSED (HTTP 400), size 12288. Plain `CREATE TABLE IF NOT EXISTS`: first call changed_db=true, changes=0, rows_written=5, size 12288 to 24576; repeat: false/0/0, no growth. Pre-governance ledger (8f7f6c1): call 1 (5 statements) true/0/3, size 32768; call 2 (10 statements) false/0/1, size 49152; repeats no growth.
Production mechanism (3d425b5): call 1 (10 statements) false/0/0, size 49152 (unchanged); call 2 (16 statements) false/0/0, size 90112 (+40960 bytes = 10 pages); repeat pair: false/0/0, no growth. Dummy row: true/1/4, size unchanged.
Reading (INFERRED, not shown by any SQL text): the 11 new objects need 8 to 10 pages (matches the production audit's +32768 = 8 pages and the local simulation's 8 to 10); D1's reported `size_after` can lag one call, so the growth made by the schema call (call 1) appears in the response of the next call (call 2); and D1 does not report schema creation consistently (some DDL calls report changed_db=true, the production-mechanism calls report false/0/0).

## Decision (resolved 2027-01-01: option B executed as T1C; see `docs/T1_CERTIFICATION_RECORD.md`)
Original text, kept for the record:
Criteria 6 and 9 are not met by the archive. Options for ChatGPT and the owner: (A) record an explicit waiver for 6 and 9, citing T1 observations and the tool's bounded polling (mock-tested; production rollback uses it and is verified afterwards), accepting they remain owner-reported; or (B) repeat on new throwaway resources (second cycle, and one rollback with cron drift present). Until the decision, formal T1B certification stays NOT DECLARED and G1 stays NO-GO.

## PR review note (2027-01-01)
PR #117 was retargeted to `main` with owner authorization. Its diff (43 files) was checked: documentation, owner tools, evidence files, two test files and `tools/runner_init_delta.py`. It contains no change to `quorum/`, `cloud/` runtime code, workflows, or the final-1 bundle and manifest. `docs/owner-tools/t1/governance-schema.sql` is byte-identical to `cloud/governance-schema.sql` on `main`. Retargeting alone does not trigger the CI workflows, so this commit exists to start them. #117 contains #114's commits; it must be revalidated against `main` after #114 is merged.
