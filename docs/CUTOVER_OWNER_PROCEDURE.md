# Cutover: the one consolidated owner procedure (G1, G2 and the path to G3)

This replaces every earlier list of CMD steps. Nothing here changes production until **step 5**, and that step needs your typed phrase and the deploy tool's own typed confirmations. Live trading stays disabled, the governance migration stays verify-only, and the private runner is not activated.

## Before you start (ChatGPT's side)
- PR #119 (preflight) and the launcher PR are merged into `main` by ChatGPT with your authorization.
- ChatGPT has the certification and will review the preflight evidence before you approve.

## Step 1. Prepare the folder once (about 5 minutes)
1. Make the folder `C:\quorum-cutover`.
2. From the unzipped `final-1` folder copy `worker.single.mjs` and `MANIFEST.json` into it.
3. From `docs\owner-tools` of the repository (branch `main`) copy `snapshot.mjs`, `deploy-inherit.mjs`, `preflight.mjs` and `cutover.mjs` into it.
4. In CMD, in that folder, check the two files the launcher cannot check for itself (the launcher checks the other five on every run):
```
certutil -hashfile cutover.mjs SHA256
certutil -hashfile preflight.mjs SHA256
```
   `cutover.mjs` must be `5045356b94318cadfe1e58bc4004666f64cbb0e33dd578825988c5f5e9f4cf27` and `preflight.mjs` must be `35741c9bb772d66e0430d177c73de2c50de96ce1ba4a6b8b6cfea71132f1ff00` (if ChatGPT's merged versions differ, use the hashes ChatGPT states). The launcher itself refuses to run if the bundle, the manifest, `deploy-inherit.mjs`, `snapshot.mjs` or `preflight.mjs` are not the verified ones.

## Step 2. Create ONE token (about 3 minutes)
Cloudflare dashboard, My Profile, API Tokens, Create Custom Token: permissions **Account, Workers Scripts, Edit** and **Account, D1, Edit**; Account Resources: this account only; an end date no later than tomorrow. Nothing else. Copy it straight into a password manager or keep the page open. You will paste it at hidden prompts (nothing shows on the screen) in steps 3 and 5 and again for G2 if needed. Never type it after `set`, never put it in chat. Why one token: the preflight reads, the cutover uploads and activates, and both need only these two permissions; Wrangler is no longer used, which avoids the earlier 6003, 6111 and 10000 errors (`docs/PREFLIGHT.md`).

## Step 3. Preflight (read-only, about 2 minutes)
```
cd C:\quorum-cutover
node preflight.mjs <your 32-character account id> preflight-out
```
Paste the token at the hidden prompt. It checks the production Worker (`43b343b6-…` at 100%, cron, 11 bindings), the five databases, the D1 read budget, the protected counts, the 14 governance objects, records the D1 Time Travel bookmark, and takes the production snapshot `preflight-out\before` (its hidden `.salt` stays on your computer). Send ChatGPT `preflight-out\preflight-evidence.json` and the printed SHA-256. If it stops, read the FAIL line (`docs/PREFLIGHT.md`); a failed production check means stop.
Also once, by hand: take one screenshot of the Cloudflare Access application and policy for the dashboard host (Zero Trust, Access) and send it to ChatGPT. No tool can read that.

## Step 4. Written approval
When ChatGPT confirms G1 GO, send the written approval text from `docs/G1_GO_NO_GO_REPORT.md` with the time window (Manila and UTC) and the preflight evidence SHA-256 filled in. Without that text the next step must not be run.

## Step 5. Cutover (about 10 minutes; start within 12 hours of step 3)
```
cd C:\quorum-cutover
node cutover.mjs <your 32-character account id>
```
The launcher then, in this order and stopping at the first problem:
1. checks every input and tool against the pinned SHA-256 values;
2. asks for the token once (hidden);
3. reuses your passing preflight (or runs it if there is none) and takes the second snapshot `cutover-out\before2` with the same hidden salt; it must be IDENTICAL to `before` and production must still be on `43b343b6-…`;
4. runs the deploy tool's read-only dry run;
5. asks you to type `APPROVED quorum-ai 96996b39` (the only gate that you type for the launcher itself);
6. **upload, not live**: the deploy tool asks you to type `UPLOAD quorum-ai`; it uploads with strict inheritance of all 11 bindings and writes its upload evidence;
7. **activation, a separate stage**: the deploy tool re-checks the uploaded version against that evidence and asks you to type `DEPLOY quorum-ai <8 characters it shows>`; it makes that version live at 100% and verifies it;
8. takes `cutover-out\after` and compares it with `before2` using the expected new version: it must print IDENTICAL.
If step 8 differs, the launcher offers a rollback to `43b343b6-…`: type `ROLLBACK-NOW`, and then the deploy tool's own `ROLLBACK quorum-ai 43b343b6`. A rollback changes only which version serves traffic; it does not restore cron or other edits (`docs/FINAL_CUTOVER_PACKAGE.md` sections 1a to 1c). If the run is interrupted, run the same command again: it resumes from the existing upload evidence and never uploads twice.
Send ChatGPT `cutover-out\cutover-evidence.json` with its SHA-256, and zip `cutover-out` without any `.salt` file.

## Step 6. G2 acceptance
- Claude, immediately, through the connectors: D1 counts and governance objects unchanged, read-budget level, and (where the connector allows) the deployed script's SHA-256 against the bundle hash. ChatGPT repeats the snapshot comparison independently.
- You, about 15 minutes: the authenticated dashboard checks of `docs/FINAL_CUTOVER_PACKAGE.md` section 6 B with one real screenshot per row (open `/app` and the six tabs, at desktop and phone width). Report anything you did not see as not seen.
- Then revoke the token (Cloudflare, My Profile, API Tokens, delete). If G2 needs another run later, create a new one.

## Step 7. Toward G3 (separate, after G2 passes; nothing is activated before)
Claude prepares the private-repository workflow and checklist (`docs/FINAL_CUTOVER_PACKAGE.md` section 7, `docs/PRIVATE_PACKAGE_PREPARATION.md`, `docs/TRIAL_AUTHORIZATION_REQUEST.md`). Your part: the GitHub Billing page (included minutes, usage, other repositories drawing on them), the Actions spending limit at $0 with today's date, the three D1-only secrets entered by you in the private repository's secrets page (never in chat), and your written authorization of the seven-day trial. Only then is the schedule enabled.

## What stays unchanged throughout
Final-1 is not rebuilt, T1/T1B/T1C are not repeated, the governance SQL is never reapplied, Access policies, schedules, secrets and production data are not edited, and trading stays off.
