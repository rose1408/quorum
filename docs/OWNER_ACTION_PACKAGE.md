# Owner action package (Windows CMD; prepared 2026-12-29; nothing executed)

Five checkpoints, in order. Each one stops at a result you send back to ChatGPT. Never paste a token, secret or password into chat; type them only into your own CMD window or the Cloudflare/GitHub pages, then close the window.
Tools: Node.js (already used for the workerd test), `docs\owner-tools\snapshot.mjs`, `docs\owner-tools\deploy-inherit.mjs`, and the unzipped `final-1` folder. `ACCT` below is your Cloudflare account id (dashboard, Workers & Pages, right-hand side).
Token for checkpoints 1-3: create ONE short-lived API token in the Cloudflare dashboard (My Profile, API Tokens) limited to this account with Workers Scripts Edit and D1 Edit; set it to expire within 1 day; revoke it after checkpoint 3. For read-only steps a read-only token is enough.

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

## Checkpoint 2: isolated test T1 (throwaway Worker and database; harmless)
Purpose: prove on Cloudflare itself that the upload method keeps configuration, and that the governance SQL runs under D1. Uses only dummy values.
1. Create throwaway resources: `npx wrangler@4.177.0 d1 create quorum-deploy-test-db` (free, empty).
2. In a new empty folder create `wrangler.jsonc` with: name `quorum-deploy-test`, main `test.mjs`, compatibility_date `2026-11-30`, workers_dev false, a `vars` entry `PLAIN` = `hello`, a `triggers.crons` of `["0 3 * * *"]`, and a d1 binding `DB` to the database you just created (use its id). Create `test.mjs` with `export default {async fetch(r,env){return new Response((env.DUMMY||"nosecret")+"|"+env.PLAIN);},async scheduled(){}};`
3. `npx wrangler@4.177.0 deploy` then `npx wrangler@4.177.0 secret put DUMMY` (type the word `dummy`).
4. `node snapshot.mjs take %ACCT% quorum-deploy-test t1-before`  (the later `t1-after` and `t1-rollback` snapshots must reuse its key: add `t1-before` as the last word)
5. Make a changed copy of the file as `test2.mjs` (change the response text), then: `set DEPLOY_TEST=1` and `node deploy-inherit.mjs %ACCT% quorum-deploy-test test2.mjs t1-before\settings.json` (dry run; it must list the inherited bindings), then the same with `--apply`, then the same with `--deploy <the version id it printed>`.
6. `node snapshot.mjs take %ACCT% quorum-deploy-test t1-after` and `node snapshot.mjs compare t1-before t1-after`.
7. Apply the SQL to the throwaway database: `npx wrangler@4.177.0 d1 execute quorum-deploy-test-db --remote --file governance-schema.sql`, then run the section 3 verification queries of the cutover package (expect 14 rows).
T1 rollback rehearsal (learns what a rollback really restores): note the previous version id from `npx wrangler@4.177.0 deployments list`; in the dashboard change the throwaway Worker's cron to `*/10 * * * *` and edit the plain variable `PLAIN` to `changed`; then `npx wrangler@4.177.0 rollback <the version id before the inherit upload> --name quorum-deploy-test`; take `t1-rollback` and compare with both `t1-before` and the post-change state. Record exactly which items reverted (code, variable, cron) and which did not. Those observations replace the assumptions in cutover package section 1 for this account.
PASS: compare prints `RESULT: IDENTICAL`; the Worker still answers with the dummy secret and `hello`; the cron is still listed; the D1 binding still present; 14 governance objects.
FAIL or any difference: do not continue; send both folders to ChatGPT. The method is then replaced by the wrangler fallback and re-tested the same way.
8. Cleanup (explicit, names checked character by character): `npx wrangler@4.177.0 delete --name quorum-deploy-test` and `npx wrangler@4.177.0 d1 delete quorum-deploy-test-db`. Confirm both are gone in the dashboard; `quorum-ai` and `quorum-preview-rehearsal-partc1` must not be involved.
Stop if: any command mentions `quorum-ai`. Evidence: both folders, the compare output, the deploy output, the two deletions.

## Checkpoint 3: G1 execution (only after ChatGPT says G1 is approved and you approve in writing)
Purpose: apply the governance migration and deploy final-1 with configuration inherited.
1. Re-take the snapshot as `before2` (`node snapshot.mjs take %ACCT% quorum-ai before2 before`) and compare with `before` (`node snapshot.mjs compare before before2`): must be IDENTICAL. Re-check the version id is still `43b343b6-…`. Re-check D1 read budget is not CRITICAL on the dashboard.
2. Verify files in the final-1 folder: `certutil -hashfile worker.single.mjs SHA256` equals `96996b3955c3eb4449643cd125ad46657953e397f81c5689189b42dc4482e987`; `certutil -hashfile MANIFEST.json SHA256` equals `9b8890c393803dbac1f450e16d9971d5024b28bc2417354ba09a0a663e037602`; `certutil -hashfile governance-schema.sql SHA256` equals the value in cutover package section 3 (merged file).
3. Migration: `npx wrangler@4.177.0 d1 execute quorum-ai-research-db --remote --file governance-schema.sql`; then run the four verification queries of section 3. Stop if the row count is not 14 or any protected count fell.
4. Dry run: `set DEPLOY_TEST=` then `node deploy-inherit.mjs %ACCT% quorum-ai worker.single.mjs before2\settings.json`. Expected: `active deployment: 43b343b6-… 100%`, the bundle hash, `bindings to inherit (11, names only)` equal to your recorded bindings, and `DRY RUN only`.
5. Upload (not live yet): same command with `--apply`; it asks you to type `UPLOAD quorum-ai`; note the version id it prints; traffic is unchanged. Deploy: same command with `--deploy <version id>`; it checks the version resolves exactly your 11 binding names, then asks you to type `DEPLOY quorum-ai <first 8 characters>`; it prints the active deployment afterwards.
6. `node snapshot.mjs take %ACCT% quorum-ai after before` and `node snapshot.mjs compare before2 after`: must print IDENTICAL.
7. Download check: dashboard, quorum-ai, the deployed script SHA-256 equals the bundle hash (record both if normalised).
Stop conditions: any script refusal; `strict` error; compare difference; hash mismatch. If anything fails after step 5, follow the emergency procedure of cutover package section 1 (dashboard rollback to the recorded version, then compare).
Evidence: all outputs, `after` folder, version ids, times in Manila and UTC.

## Checkpoint 4: G2 dashboard acceptance
Follow cutover package section 6 B with screenshots. Report anything not seen. Revoke the checkpoint 1-3 token now.

## Checkpoint 5: G3 (separate decision, after G2)
Billing evidence, $0 limit, secrets, workflow, then your written authorization of `docs/TRIAL_AUTHORIZATION_REQUEST.md`. Cutover package section 7. You enter the three repository secrets yourself on the GitHub page; nothing is sent through chat.
