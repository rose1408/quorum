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
