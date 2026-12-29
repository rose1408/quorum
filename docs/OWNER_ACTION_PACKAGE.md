# Owner action package (Windows CMD; prepared 2026-12-29; nothing executed)
## REMAINING OWNER ACTIONS (consolidated, 2026-12-29 18:xx Manila; production NO-GO; trading disabled)
Done: T1 (first rehearsal), T1B (archive reviewed in `docs/T1B_CERTIFICATION_RECORD.md`), temporary resources deleted, token revoked. Not yet done and needed before G1:
1. DECIDE (with ChatGPT) on T1B criteria 6 and 9: explicit waiver, or a short repeat on new throwaway resources (second upload/activate/rollback cycle; one rollback while cron drift is present). Claude does not waive them.
2. DECIDE whether the governance-objects incident may be closed on the strong corroboration, or waits for the run log of `52457816626` (Claude will read it when the run ends) and the token-name check (dashboard: API tokens, the token whose identifier starts `83a6db0f`; compare with the token stored as the `CF_API_TOKEN` repository secret; names only, never values).
3. Checkpoint 1 on the day of cutover: production before-snapshot (read-only) and ChatGPT's comparison against the 2026-12-29 inspection (7 plain, 3 secret, 1 D1 bindings; every-minute cron; version `43b343b6-dd9e-4c16-a169-25a7a839e200`).
4. Authorize merges (ChatGPT merges): PR #114 (head `1df80a610045524789af1afccfe4fd2d563c1e37`, 6/6 checks green, mergeable) and the follow-up documentation PR that carries the T1B records and the corrected `ddl_probe.py`.
5. After ChatGPT's G1 certification: your written approval of the exact cutover (checkpoint 3 below), then G2 dashboard acceptance. Governance schema step stays VERIFY-ONLY.
Later gates unchanged: G3 credentials, billing and trial authorization; G4 and G5 acceptance; G6 proprietary source removal.

Status 2026-12-29 15:51 Manila: PR #115 (approved governance SQL, `a79dc97`) and PR #116 (CI time limit, `82e7402`) are merged; production Worker unchanged at `43b343b6-dd9e-4c16-a169-25a7a839e200`; production NO-GO; trading disabled.
This is the single consolidated list of owner actions for the final cutover. Order: checkpoint 1 (read-only snapshot, redo on the day), T1B (isolated), then G1 execution only after ChatGPT certifies and you approve in writing.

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
