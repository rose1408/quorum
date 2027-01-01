# Release evidence: final-1 (recorded 2026-12-29)

Nothing here deploys, migrates or activates anything. The bundle and manifest below are preserved unchanged.

## Identity
| Item | Value |
|---|---|
| Public main (merge of #113) | `3d425b550ab9b0c9378841a2c9cbb5a0469eaf89` |
| Private build commit (`prep/private-package`) | `c477d1ba31fd97aafb237e7457400bd8732e924e` (private `main` still `98d3594`) |
| Bundle `worker.single.mjs` | 538,050 bytes, SHA-256 `96996b3955c3eb4449643cd125ad46657953e397f81c5689189b42dc4482e987` |
| Manifest pin (`MANIFEST.json`) | SHA-256 `9b8890c393803dbac1f450e16d9971d5024b28bc2417354ba09a0a663e037602` |
| Package | `final-1.zip`, 12 files (11 checksummed files verified independently by ChatGPT) |
| Production baseline (rollback target) | `43b343b6-dd9e-4c16-a169-25a7a839e200`, 100% traffic, unchanged before and after the rehearsal; verified by ChatGPT |

## Evidence
| Check | Result | Executed by |
|---|---|---|
| Release gate, export contract (only `default {fetch,scheduled}`) | PASS | build workspace |
| Full public Python suite on `3d425b5` | 1003 tests OK, 1 skipped | build workspace |
| Full public JavaScript suite on `3d425b5` | 447/447 | build workspace |
| Private Python / JavaScript tests | 53 OK / 22 pass | build workspace |
| Node synthetic runtime validation | 33 passed, 0 failed (not workerd) | build workspace |
| Isolated rollback rehearsal (tamper cases, missing package fails closed, restore) | PASS | build workspace |
| Leak scan, public tree and private repository | 0 findings each | build workspace |
| Leak audit of the release zip | only the bundle matches, as designed | build workspace |
| Real workerd, Windows, Wrangler 4.177.0 | 24 passed, 0 failed; no unresolved import, no TypeError, no outbound connection; authentication fails closed without credentials | owner |
| Isolated Cloudflare upload rehearsal | clean upload 525.44 KiB, startup 11 ms, remote bundle 538,050 bytes with the SHA-256 above; temporary version `1f11bb81-9286-4965-8039-1e158321ff2d`; no bindings, cron triggers, workers.dev or preview URLs; compatibility date 2026-11-30 | owner |
| Temporary Worker `quorum-preview-rehearsal-partc1` deleted; absence verified | PASS | owner, ChatGPT |

## What this evidence does NOT establish
Live database compatibility, authenticated dashboard behaviour, unattended runner reliability, GitHub Actions billing behaviour, and any 14-day operational result. Those are covered by `docs/FINAL_CUTOVER_PACKAGE.md`.

## Standing state
Advisory and paper only; all real and automated demo trading disabled. Gold `parity_status` stays `PENDING_TRAINING_PARITY` (holdout not consumed). The calendar-evidence SQL is unapplied. The 19 advisory-evidence classifications and the six frozen strategy definitions are unchanged. PR #82 is untouched.

## Addendum 2026-12-29: validated software versus later commits
The validated software is public `3d425b5` with the bundle above. PR #115 changes `cloud/governance-schema.sql` and tests only (the SQL is not part of the bundle; the JavaScript release-integrity test confirms the committed bundle still equals a rebuild on the PR branch). PR #114 changes `docs/` only. Neither requires a rebuild; final-1 keeps its identity.
Honesty note on evidence: the full public Python and JavaScript suites were executed by Claude in the build workspace on `3d425b5` (not on the later documentation commits); the focused governance tests and the full JavaScript suite were re-executed on the PR #115 branch; CI results for #114 and #115 are listed in the PRs.

### Real D1 migration evidence and cleanup (2026-12-29)
Executed by Claude through the Cloudflare D1 connector. Throwaway database `quorum-governance-test-tmp` (id `b431949b-277d-484a-b17a-552da0ba4e15`, empty, same account, not production) created 2026-12-29 03:12 UTC (11:12 Manila) and deleted minutes later; the database list afterwards held only the five pre-existing databases and production `quorum-ai-research-db` (`f1aabc02-…`) was only ever read (SELECT on `sqlite_master`, counts, `rl_holdouts`, `lab_control`). On the throwaway: pre-governance schema with its append-only triggers and one row in each of `rl_states`, `rl_holdouts`, `rl_rejections` created; the final `governance-schema.sql` (SHA-256 `b9462195…e20d`, with comment header and all trigger bodies) accepted by D1 in a single request (11 statements succeeded); catalogue entries for the three tables: 14; old rows still 1/1/1; identical SQL re-run: no error, still 14; inserts into the three new tables succeeded; `UPDATE rl_identity`, `DELETE FROM rl_exp_claims` and `DELETE FROM rl_reservations` each failed with `research evidence is append-only` (SQLITE_CONSTRAINT_TRIGGER). Reported evidence: ChatGPT has not independently reproduced it; test T1 step 7 reproduces it through Wrangler on the owner's own throwaway database.


## Addendum: T1 isolated rehearsal on Cloudflare (owner-run 2026-12-29; reported by the owner and independently checked by ChatGPT for the final state; the raw evidence is in the owner's folder C:\\quorum-t1 and has not been reviewed by Claude)
| Result | Status |
|---|---|
| Strict-inheritance upload and separate activation on a throwaway Worker | Reported success |
| Original secret availability, plain variable and D1 binding at runtime | Reported preserved |
| Two Worker rollbacks | Reported success; the second needed propagation time before the runtime returned v1 |
| Settings endpoint after rollback | Reflected the latest uploaded version, not necessarily the active one (tool corrected: `active_version.json`) |
| Snapshot differences | Version annotations prevented a formal IDENTICAL (tool corrected: three known annotation keys normalised) |
| Dashboard variable edit after a rollback | Unexpectedly activated v2 (documented hazard, `--expect-active` check) |
| Cron drift | Not restored by a Worker rollback (separate restoration procedure documented) |
| Real Wrangler D1 migration | 11 statements OK; 14 objects; rerun wrote 0 rows and kept 14; `rl_identity` UPDATE/DELETE refused; dummy row intact |
| Cleanup | Temporary Worker and database deleted; the five pre-existing databases present; token revoked; ChatGPT confirmed the Worker absent and production `43b343b6-dd9e-4c16-a169-25a7a839e200` at 100% |
Formal T1 certification is NOT declared. Open: re-evaluation of the preserved evidence with the corrected tools, and the short repeat T1B (section 11 of `T1_OWNER_PACKAGE.md`) for active-version verification, bounded rollback polling and runtime confirmation on Cloudflare.


## Addendum: merges 2026-12-29
PR #116 (`82e7402db19282a6077293abc2d8548d22f1f9e0`, Python CI limit 45 to 90 minutes) and PR #115 (`a79dc97eb41e90f8bc2484e1ccce5a7e6f44e6b4`, complete additive governance SQL) were merged by ChatGPT with owner authorization; `main` is `a79dc97`. final-1 bundle and manifest are unchanged. The governance objects were found already present in production (see `GOVERNANCE_OBJECTS_FINDING_2026-12-29.md`); the SQL was not applied by Claude.
