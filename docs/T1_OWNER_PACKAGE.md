# Test T1: isolated deployment-method test (one package; Windows CMD; beginner friendly)

What this proves, on Cloudflare itself and with harmless dummy data: that uploading a new version with INHERITED bindings keeps a secret, a plain variable, a D1 binding, a cron trigger and the URL settings; that going live is a separate step; that the before/after comparison catches changes; what a rollback does and does not restore; and that the governance SQL runs under D1.
It touches ONLY two things that you create now: a Worker named `quorum-deploy-test` and a database named `quorum-deploy-test-db`. It never touches `quorum-ai`, `quorum-preview-rehearsal-partc1`, `quorum-ai-research-db`, Music Inc or Premium Fusion AI. You delete both at the end.
Time: about 40 minutes. Nothing here is billed. Never paste a token into chat.

## 0. Safety rules (read once)
- Work only in the new empty folder `C:\quorum-t1`. Never run these commands from a folder that contains a production `wrangler.jsonc`.
- Every command below names `quorum-deploy-test` or `quorum-deploy-test-db` explicitly. If any command or output mentions `quorum-ai`, STOP and tell ChatGPT.
- The scripts refuse to run against `quorum-ai` while `DEPLOY_TEST=1` is set, and refuse to run against anything except `quorum-deploy-test` in that mode. They also refuse if the Worker has the production binding shape.
- The scripts talk only to the official `https://api.cloudflare.com/client/v4`. The only exception is a localhost mock (`QUORUM_TEST_API_BASE=http://127.0.0.1:<port>`) used for testing the scripts without Cloudflare; never set it yourself.
- The token is read from your CMD window only. Close the window at the end.

## 1. Preparation
1. Create the folder and put the kit in it: `mkdir C:\quorum-t1` then unzip `quorum-t1-kit.zip` there (files: `deploy-inherit.mjs`, `snapshot.mjs`, `governance-schema.sql`, `wrangler.jsonc`, `test.mjs`, `test2.mjs`). Check the three file hashes against the list at the bottom of this page: `certutil -hashfile deploy-inherit.mjs SHA256` (same for the other two).
2. Cloudflare dashboard, My Profile, API Tokens, Create Token, Custom token: account-scoped to your account, permissions Workers Scripts: Edit and D1: Edit, expiry within 1 day. Copy it once.
3. Open CMD:
```
cd /d C:\quorum-t1
set CF_API_TOKEN=
set /p CF_API_TOKEN=Paste token then press Enter: 
set ACCT=PASTE_YOUR_32_CHARACTER_ACCOUNT_ID
set CLOUDFLARE_API_TOKEN=%CF_API_TOKEN%
set CLOUDFLARE_ACCOUNT_ID=%ACCT%
node --version
```
Expected: a Node version number (22 or later is fine).

## 2. Create the throwaway resources
```
npx wrangler@4.177.0 d1 create quorum-deploy-test-db
```
Copy the `database_id` it prints. Open `wrangler.jsonc` in Notepad and replace `PASTE_DATABASE_ID`, then save.
```
npx wrangler@4.177.0 deploy --config wrangler.jsonc
(echo dummy)| npx wrangler@4.177.0 secret put DUMMY --name quorum-deploy-test
```
Expected: the deploy prints a `https://quorum-deploy-test.<yourname>.workers.dev` address and the cron schedule; the secret command says success. Test it (replace the address):
```
curl https://quorum-deploy-test.YOURNAME.workers.dev
```
Expected: `v1 | secret present | plain=hello | d1 bound`.
Stop if: the deploy mentions any other Worker name.

## 3. Snapshot before
```
node snapshot.mjs take %ACCT% quorum-deploy-test t1-before
```
Expected: six lines, each `ok` (a `domains` line may say `UNAVAILABLE 404`: acceptable, note it). Keep the hidden file `t1-before\.salt` on your computer; never send it.

## 4. Strict inheritance upload, then separate activation
```
set DEPLOY_TEST=1
copy /y test2.mjs test.mjs
node deploy-inherit.mjs %ACCT% quorum-deploy-test test.mjs t1-before\settings.json
```
Expected: `active deployment: <id> 100%`, `bindings to inherit (3, names only): PLAIN, DUMMY, DB` (the order may differ), `DRY RUN only`. (Here `test.mjs` is now the "v2" code; the original v1 code is what is live.)
```
node deploy-inherit.mjs %ACCT% quorum-deploy-test test.mjs t1-before\settings.json --apply
```
Type `UPLOAD quorum-deploy-test` when asked. Expected: `VERSION UPLOADED, NOT LIVE. version id: <uuid>`. Copy the uuid.
```
curl https://quorum-deploy-test.YOURNAME.workers.dev
```
Expected: still `v1 ...` (the new version is not live yet). If it already says v2: tell ChatGPT (activation is not separate).
```
node deploy-inherit.mjs %ACCT% quorum-deploy-test test.mjs t1-before\settings.json --deploy PASTE_THE_UUID
```
Expected: `version ... resolves exactly the live binding names.` then it asks you to type `DEPLOY quorum-deploy-test <first 8 characters>`; then `DEPLOYED. active deployment now: <uuid> 100%`.
```
curl https://quorum-deploy-test.YOURNAME.workers.dev
```
Expected: `v2 | secret present | plain=hello | d1 bound`. This proves the secret, the variable and the D1 binding were inherited.
Stop and report if: the script prints STOP (copy the line exactly), `strict` upload error, `secret MISSING`, `d1 MISSING`.

## 5. Compare before and after
```
node snapshot.mjs take %ACCT% quorum-deploy-test t1-after t1-before
node snapshot.mjs compare t1-before t1-after
```
Expected: `RESULT: IDENTICAL for the API-visible items` (exit code 0). `RESULT: UNVERIFIED` (exit code 2) means an endpoint was unavailable in both snapshots, which is NOT proof of sameness: check that item in the dashboard. Zone routes and the Access application are never covered by the tool; check them in the dashboard and send ChatGPT a screenshot. Matching binding names and types alone do not prove identical variable values or resource ids; the variable hashes and the D1 id in the snapshot do.  (the cron, URL settings, secret names, variable hashes, bindings and compatibility settings all unchanged). Any `DIFFERS` line: do not continue; keep both folders.

## 6. Rollback verification
1. List versions: `npx wrangler@4.177.0 deployments list --name quorum-deploy-test` and note the id of the first deployment (v1).
2. `npx wrangler@4.177.0 rollback PASTE_V1_ID --name quorum-deploy-test` (confirm when asked). Then `curl` the address: expected `v1 | ...`.
3. `node snapshot.mjs take %ACCT% quorum-deploy-test t1-rollback t1-before` and `node snapshot.mjs compare t1-before t1-rollback`. Record the result (identical or which files differ).
4. Drift experiment (what rollback does NOT repair): in the Cloudflare dashboard open `quorum-deploy-test`, Settings, Triggers: change the cron to `*/10 * * * *`; Settings, Variables: change `PLAIN` to `changed`. Then `npx wrangler@4.177.0 rollback PASTE_V1_ID --name quorum-deploy-test` again (use the v1 id), and `node snapshot.mjs take %ACCT% quorum-deploy-test t1-drift t1-before`, `node snapshot.mjs compare t1-before t1-drift`.
Record exactly which of code, variable and cron came back and which did not. Those observations replace the assumptions about rollback in the cutover package for your account.

## 7. Governance SQL on the throwaway database
```
npx wrangler@4.177.0 d1 execute quorum-deploy-test-db --remote --file governance-schema.sql
npx wrangler@4.177.0 d1 execute quorum-deploy-test-db --remote --command "SELECT COUNT(*) AS n FROM sqlite_master WHERE tbl_name IN ('rl_identity','rl_reservations','rl_exp_claims')"
```
Expected: `n` = 14. Then run the same `--file` command a second time (expected: no error) and the count again (still 14).
Append-only check:
```
npx wrangler@4.177.0 d1 execute quorum-deploy-test-db --remote --command "INSERT INTO rl_identity(artifact_id,engine,fp_version,semantic_fp,source_sha256,lineage_root,relation,linked_to,at) VALUES ('a','lab','sfp-1','f','s','a','NEW',NULL,1)"
npx wrangler@4.177.0 d1 execute quorum-deploy-test-db --remote --command "UPDATE rl_identity SET engine='x'"
```
Expected: the insert succeeds; the update FAILS with `research evidence is append-only`. Also check the file hash: `certutil -hashfile governance-schema.sql SHA256` equals `b9462195a8b2e8ff9dc9617d5d7ddf6a1692b8b23fe6fee7900d247b979be20d`.

## 8. Cleanup (only the two temporary resources)
Check each name character by character before pressing Enter.
```
set DEPLOY_TEST=
npx wrangler@4.177.0 delete --name quorum-deploy-test
npx wrangler@4.177.0 d1 delete quorum-deploy-test-db
```
Then in the dashboard confirm that `quorum-deploy-test` no longer appears under Workers and `quorum-deploy-test-db` no longer appears under D1, and that `quorum-ai`, `quorum-ai-research-db` and every other item are still there. Revoke the API token (My Profile, API Tokens). Close the CMD window. You may delete `C:\quorum-t1` after sending the evidence.

## 9. Evidence to return to ChatGPT
Zip the folders `t1-before`, `t1-after`, `t1-rollback`, `t1-drift` WITHOUT the hidden `.salt` files; the text of every command output from sections 2 to 7 (copy from CMD); the four `curl` outputs; the two `compare` results for step 6; the SQL hash line; confirmation of both deletions and the token revocation, with times in Manila and UTC.

## 10. Pass criteria
All of: section 4 curl after upload shows v1 and after activation shows v2 with secret present, plain=hello, d1 bound; section 5 compare IDENTICAL; section 7 gives 14, re-run clean, update refused; cleanup confirmed and nothing else touched. Section 6 is an observation, not pass/fail. If section 4 or 5 fails, the production method is replaced by the Wrangler fallback and T1 is repeated with it; no production change happens meanwhile.

## File hashes (verify before use)
`deploy-inherit.mjs` SHA-256 `f8538a2c508d88411edd98ee30b5960a5d0a3f7a62a1c1d9d996c4323ea03845`; `snapshot.mjs` SHA-256 `8c748c18a7f22311ba2975ec2ab1514177b935ec1696aafca364b70f6c1eaf3e`; `governance-schema.sql` SHA-256 `b9462195a8b2e8ff9dc9617d5d7ddf6a1692b8b23fe6fee7900d247b979be20d`.


## Activation evidence (added)
`--apply` writes `upload-evidence-<name>.json` (version id, version number, bundle hash, script etag, the version active at upload time) in the folder where you ran it. Run `--deploy` from the SAME folder: it refuses if the evidence is missing, the version id or bundle differs, the active version changed since the upload, another version was staged after the upload, or the version's resolved bindings or etag no longer match. After the deployment it re-reads the active deployment and prints success only if it is exactly that version at 100%. Keep the evidence file with the other results.


## 11. T1B: short repeat for the corrected tools (new throwaway resources; nothing touches quorum-ai)
Why: the first T1 proved strict inheritance, activation, rollback, cron drift and the D1 migration. It also showed the original snapshot compared annotations and the latest uploaded version instead of the active one. T1B proves only the corrected parts. Do NOT repeat the D1 migration test or the drift experiment.
1. New folder `C:\quorum-t1b`; unzip the NEW kit (hashes in section 10 of this file once ChatGPT has confirmed them); short-lived token as before (`set /p CF_API_TOKEN=`).
2. Repeat sections 2 and 3 of this package (new throwaway database and Worker with the dummy secret; take `t1b-before`).
3. `node deploy-inherit.mjs %ACCT% quorum-deploy-test test.mjs t1b-before\settings.json --apply`, then `--deploy <id> --url https://<your-test-worker>.workers.dev --expect "v2"` (type the confirmation). Expected: `DEPLOYED and VERIFIED` and `RUNTIME CONFIRMED`.
4. `node snapshot.mjs take %ACCT% quorum-deploy-test t1b-after t1b-before` then `node snapshot.mjs compare t1b-before t1b-after --expect-active <v2 id>`. Expected: `RESULT: IDENTICAL`, `ACTIVE VERSION is the expected`, `active_version.json` SAME, annotations not reported as a difference.
5. `node deploy-inherit.mjs %ACCT% quorum-deploy-test test.mjs t1b-before\settings.json --rollback <v1 id> --url https://<your-test-worker>.workers.dev --expect "v1"`. Expected: `ROLLBACK DEPLOYMENT VERIFIED` and `RUNTIME CONFIRMED`; if it needs several attempts that is the propagation delay and is the evidence wanted. Then take `t1b-rb` and `compare t1b-before t1b-rb --expect-active <v1 id>`: IDENTICAL.
6. Repeat step 3 (a new upload and activation, from a fresh `--apply`) and step 5 once more: the second rollback is the one that needed propagation time before. Record the attempt counts.
6b. DDL metadata experiment (APPROVED by the owner 2026-12-29 15:33 Manila, with these conditions). Purpose: show experimentally how D1 reports schema statements and database growth when the production runner's own request code initialises the governance objects, to compare with the production audit record (+32768 bytes in the response at 05:37:32.722 UTC, changed_db=false). It confirms D1's REPORTING BEHAVIOUR on a throwaway database; it does NOT identify who or what created the production objects.
   a. Use ONLY the throwaway database of this T1B run (name exactly `quorum-deploy-test-db`). `ddl_probe.py` fetches the database record first and stops unless the name matches and the UUID is not the production one. Write the name and UUID in your notes before running anything; every write stage asks you to type `USE quorum-deploy-test-db <first 8 characters of the UUID>`.
   b. In a separate folder: `git clone https://github.com/rose1408/quorum quorum-src` and `cd quorum-src`; `set CF_API_TOKEN=` as before (the same short-lived token; it must be allowed to edit the throwaway D1 database); copy `ddl_probe.py` from the kit into `quorum-src`.
   c. Baseline: `python ddl_probe.py %ACCT% <throwaway uuid> baseline` (size, object count; PRAGMA statements may be refused by D1: that is a result, record it).
   d. Plain DDL: `python ddl_probe.py %ACCT% <uuid> table` (first creation, then the identical statement again = no-op).
   e. Pre-governance state like production's: `git checkout 8f7f6c1` then `python ddl_probe.py %ACCT% <uuid> ledger`.
   f. The production mechanism: `git checkout 3d425b5` then `python ddl_probe.py %ACCT% <uuid> ledger` (this adds the 11 governance objects; the script runs `ResearchLedger` through `RestD1`, the same classes and request structure the runner uses: one POST per call, SQL joined with `;`, params empty). It runs the initialisation twice: the second is the no-op repeat.
   g. Dummy row: `python ddl_probe.py %ACCT% <uuid> row`.
   h. Each run records the exact Git revision (`git rev-parse HEAD`, whether tracked files are modified) and full ISO-8601 UTC times; statement counts come from the repository's own splitter (shown as unavailable if it cannot be loaded, never guessed); the baseline file keeps the returned catalogue count and the PRAGMA page_size and page_count values or an explicit REFUSED entry; the script stops unless the API returns the database UUID and it equals the one you supplied. Every run writes `ddl_probe_<stage>_<time>.json` with, per REST call: UTC time, statement count, `changed_db`, `changes`, `rows_written`, `size_after`. These files contain no token and no secret; send them with the console output.
   Compare (Claude will do it): growth of `size_after` across step f against 8 pages x 4096 = 32768 bytes (a layout-dependent 8 to 10 pages is expected); whether the DDL calls report `changed_db=false`, `changes=0`, `rows_written=0`; whether the repeated calls grow nothing; and the dummy row reporting `changed_db=true`, `rows_written=1`. A match means D1's reporting is consistent with the production audit entries; it never proves what ran in production.
7. Cleanup exactly as section 8; revoke the token.
Send ChatGPT: all command outputs, the folders `t1b-before`, `t1b-after`, `t1b-rb` WITHOUT `.salt`, the two `upload-evidence-*.json` files. Never the token or any `.salt`.
Pass criteria for formal certification: steps 3 to 6 print the expected results; `compare` IDENTICAL only for API-visible items; items marked NOT REPORTED or NOT COVERED were checked by hand in the dashboard and are listed in the evidence.

`ddl_probe.py` SHA-256 `cfa47d2b3e2408225c74f392eee130626af1ee964f6ba258307f9f66c84daead`. After the experiment (and before section 8 cleanup) confirm in the Cloudflare dashboard that only the throwaway database changed; after cleanup ChatGPT re-checks that production `quorum-ai-research-db` and Worker `quorum-ai` (version 43b343b6-dd9e-4c16-a169-25a7a839e200) are unchanged.
