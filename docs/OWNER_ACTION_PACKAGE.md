# Owner action package (Windows CMD; prepared 2026-12-29; nothing executed)
## REMAINING OWNER ACTIONS (consolidated 2027-01-01 after the #114 merge; production NO-GO; trading disabled)
Done: T1, T1B and T1C (T1C 20/20, archive reviewed by ChatGPT and Claude), #114 merged (`fa41ebdd15d4616511bfd2362bb833f32681d7de`), #117 merged (`85005eeb0c09c84236b52267f0d5ebcd64115cb4`), temporary resources deleted, tokens revoked. See `docs/T1_CERTIFICATION_RECORD.md` and `docs/G1_GO_NO_GO_REPORT.md`. Still needed before G1:
1. Authorize ChatGPT to merge PR #117 (after its final CI is 6/6; no rebase needed).
2. Incident closure: compare, by names and identifiers only, the token behind the repository secret `CF_API_TOKEN` with identifier `83a6db0f1309217ad5a2e8fd540efe4e`, then decide whether to close it.
3. ChatGPT's G1 certification statement.
4. On the day of cutover, the one-command "Day-of check" below (`preflight.mjs`: snapshot, D1 budget, Time Travel bookmark, protected counts), its evidence sent to ChatGPT.
5. After ChatGPT certifies: your written approval of the exact cutover text in `docs/G1_GO_NO_GO_REPORT.md`. Governance schema step stays VERIFY-ONLY.
Later gates unchanged: G3 credentials, billing and trial authorization; G4 and G5 acceptance; G6 proprietary source removal.

**The complete, consolidated procedure (one token, preflight, guided cutover, G2, path to G3) is `docs/CUTOVER_OWNER_PROCEDURE.md`; use it instead of the checkpoints below where they differ.**

### Day-of check (one command; read-only; replaces the earlier Wrangler commands)
Wrangler returned Cloudflare errors 6003, 6111 and 10000 on the owner's computer; `docs/PREFLIGHT.md` explains the likely causes. Use the single fail-closed script instead (no Wrangler, hidden token prompt, nothing changed, sanitized evidence):
```
cd C:\quorum-cutover
node preflight.mjs <your 32-character account id> preflight-out
```
It checks the active version `43b343b6-dd9e-4c16-a169-25a7a839e200` at 100%, cron, 11 bindings, the five protected databases, the D1 read budget, protected counts, the 14 governance objects (verify-only), records the D1 Time Travel bookmark with the time in UTC and Manila, then takes the production snapshot. When it prints `ALL CHECKS PASSED`, move `preflight-out\before` to `C:\quorum-cutover\before` (checkpoint 3 expects that folder; keep its hidden `.salt` on your computer), send ChatGPT `preflight-out\preflight-evidence.json` and the printed SHA-256, and revoke the token. If it stops, follow `docs/PREFLIGHT.md`; do not continue to checkpoint 3.

Status 2026-12-29 15:51 Manila: PR #115 (approved governance SQL, `a79dc97`) and PR #116 (CI time limit, `82e7402`) are merged; production Worker unchanged at `43b343b6-dd9e-4c16-a169-25a7a839e200`; production NO-GO; trading disabled.
This is the single consolidated list of owner actions for the final cutover. Order: checkpoint 1 (read-only snapshot, redo on the day), T1B (isolated), then G1 execution only after ChatGPT certifies and you approve in writing.

Five checkpoints, in order. Each one stops at a result you send back to ChatGPT. Never paste a token, secret or password into chat; type them only into your own CMD window or the Cloudflare/GitHub pages, then close the window.
Tools: Node.js (already used for the workerd test), `docs\owner-tools\snapshot.mjs`, `docs\owner-tools\deploy-inherit.mjs`, and the unzipped `final-1` folder. `ACCT` below is your Cloudflare account id (dashboard, Workers & Pages, right-hand side).
Token for checkpoints 1-3: create ONE short-lived API token in the Cloudflare dashboard (My Profile, API Tokens) limited to this account with Workers Scripts Edit and D1 Edit; set it to expire within 1 day; revoke it after checkpoint 3. For the snapshot alone a read-only Workers token is enough; the Wrangler D1 queries in the day-of block need D1 Edit permission even though they only read.

## Checkpoint 1: read-only production snapshot (changes nothing)
Purpose: record the exact production configuration so any change can be detected.
```
cd C:\quorum-cutover
set CF_API_TOKEN=
set /p CF_API_TOKEN=Paste token then Enter: 
set ACCT=<your account id>
node snapshot.mjs take %ACCT% quorum-ai before
```
The snapshot stores names only: secrets are never returned by Cloudflare; variable values are replaced by keyed hashes (so a change is detectable, the value is not); tokens and e-mail addresses are redacted. The hidden file `before\.salt` is the key for those hashes: keep it on your computer and do NOT send it. Later snapshots must reuse it so hashes compare: `node snapshot.mjs take %ACCT% quorum-ai before2 before`.
Expected: six lines (settings, schedules, subdomain, secret_names, domains, deployments) each `ok` or `UNAVAILABLE <status>`; folder `before` with six JSON files and no secret values. For any `UNAVAILABLE` item, record that item from the dashboard instead (screenshot) and tell ChatGPT.
Also record from the dashboard: the Access application and policy for the dashboard host; the active version id and traffic (expect `43b343b6-dd9e-4c16-a169-25a7a839e200`, 100%); the D1 Time Travel bookmark: `npx wrangler@4.177.0 d1 time-travel info quorum-ai-research-db`.
Stop if: the active version is not `43b343b6-…`; the Worker shows a split deployment.
Evidence to return: the `before` folder (zip it), the printed hashes, the bookmark, the Access screenshot.

## Checkpoint 2: isolated test T1 and the short repeat T1B
T1 was completed on 2026-12-29 (see `docs/RELEASE_EVIDENCE_final-1.md`). The corrected tools need only the short repeat T1B in section 11 of `docs/T1_OWNER_PACKAGE.md` (new Worker and database, about 20 minutes, nothing touches `quorum-ai`). Background: `docs/T1_OWNER_PACKAGE.md` (single package, includes the kit contents, rollback verification and cleanup of only the two temporary resources). Evidence list is in its section 9. Nothing touches `quorum-ai`.

## Checkpoint 3: G1 execution (only after ChatGPT says G1 is approved and you approve in writing)
Purpose: apply the governance migration and deploy final-1 with configuration inherited.
1. Re-take the snapshot as `before2` (`node snapshot.mjs take %ACCT% quorum-ai before2 before`) and compare with `before` (`node snapshot.mjs compare before before2`): must be IDENTICAL. Re-check the version id is still `43b343b6-…`. Re-check D1 read budget is not CRITICAL on the dashboard.
2. Verify files in the final-1 folder: `certutil -hashfile worker.single.mjs SHA256` equals `96996b3955c3eb4449643cd125ad46657953e397f81c5689189b42dc4482e987`; `certutil -hashfile MANIFEST.json SHA256` equals `9b8890c393803dbac1f450e16d9971d5024b28bc2417354ba09a0a663e037602`; `certutil -hashfile governance-schema.sql SHA256` equals the value in cutover package section 3 (merged file).
3. Governance schema: VERIFY-ONLY (the objects already exist in production; see `docs/GOVERNANCE_OBJECTS_FINDING_2026-12-29.md`). Do NOT run `governance-schema.sql` unless you separately and explicitly decide to. Run the four verification queries of cutover package section 3 and confirm: 14 catalogue entries, the 11 object texts equal the approved SQL (PR #115, merged), three empty governance tables unless the runner has written to them, protected counts not lower than before.
4. Dry run: `set DEPLOY_TEST=` then `node deploy-inherit.mjs %ACCT% quorum-ai worker.single.mjs before2\settings.json`. Expected: `active deployment: 43b343b6-… 100%`, the bundle hash, `bindings to inherit (11, names only)` equal to your recorded bindings, and `DRY RUN only`.
5. Upload (not live yet): same command with `--apply`; it asks you to type `UPLOAD quorum-ai`; note the version id it prints; traffic is unchanged. Deploy: same command with `--deploy <version id>`; it checks the version resolves exactly your 11 binding names, then asks you to type `DEPLOY quorum-ai <first 8 characters>`; it prints the active deployment afterwards.
6. `node snapshot.mjs take %ACCT% quorum-ai after before2` and `node snapshot.mjs compare before2 after --expect-active <the new version id>`: must print IDENTICAL (exit code 0) and `ACTIVE VERSION is the expected`. UNVERIFIED (exit 2) or DIFFERS means stop. Do not use `--url` against production unless the address is reachable without the Access login; otherwise confirm the running version in the authenticated dashboard and with ChatGPT.
7. Download check: dashboard, quorum-ai, the deployed script SHA-256 equals the bundle hash (record both if normalised).
Stop conditions: any script refusal; `strict` error; compare difference; hash mismatch. If anything fails after step 5, follow the emergency procedure of cutover package section 1 and 1a-1c: `node deploy-inherit.mjs %ACCT% quorum-ai worker.single.mjs before2\settings.json --rollback 43b343b6-dd9e-4c16-a169-25a7a839e200` (typed confirmation `ROLLBACK quorum-ai 43b343b6`), wait for the verified message, take a snapshot and compare with `--expect-active 43b343b6-dd9e-4c16-a169-25a7a839e200`, restore cron by hand only if `schedules.json` differs, and never edit variables, secrets or cron in the dashboard in between.
Evidence: all outputs, `after` folder, version ids, times in Manila and UTC.

## Checkpoint 4: G2 dashboard acceptance
Follow cutover package section 6 B with screenshots. Report anything not seen. Revoke the checkpoint 1-3 token now.

## Checkpoint 5: G3 (separate decision, after G2)
Billing evidence, $0 limit, secrets, workflow, then your written authorization of `docs/TRIAL_AUTHORIZATION_REQUEST.md`. Cutover package section 7. You enter the three repository secrets yourself on the GitHub page; nothing is sent through chat.
