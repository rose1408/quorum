# T1C supplemental rehearsal: owner package

Purpose: close the two criteria T1B left unevidenced, without waiver and without repeating T1B. Nothing here touches `quorum-ai`, any existing database, the final-1 bundle, trading, schedules, or the private runner. Throwaway resources only: Worker `quorum-t1c-test`, database `quorum-t1c-test-db`. Both are NEW; the tool refuses if either already exists.

## Owner steps (CMD, Node 20+, Wrangler not needed)
1. Unzip `quorum-t1c-kit.zip` into an empty folder, e.g. `C:\quorum-t1c`. Check the SHA-256 in `KIT_SHA256.txt` against the values ChatGPT has.
2. Create a SHORT-LIVED API token scoped to the account with: Workers Scripts Edit, D1 Edit, Account Settings Read. (Same scope as T1/T1B.) Never paste it into chat.
3. In that folder (if an earlier rehearsal left `DEPLOY_TEST`, `QUORUM_POLL_MS` or similar test settings in this CMD window, clear them first, e.g. `set DEPLOY_TEST=`; the tool refuses to start otherwise):
   ```
   set CF_API_TOKEN=<token>
   set ACCT=<your 32-character account id>
   node t1c.mjs %ACCT% run
   ```
   Type the one phrase it asks for (`RUN T1C quorum-t1c-test quorum-t1c-test-db`). Everything else is automatic (~10-20 minutes). It stops on the first failed check and leaves resources in place. Re-running the same command resumes ONLY after it re-reads the real Worker, database, active version, cron and upload evidence and they match what was recorded; if anything is ambiguous it stops without changing anything and ChatGPT must review. The token must also be able to READ the production Worker `quorum-ai` (same account, Workers Scripts); the tool refuses to start unless production is on the approved baseline `43b343b6-...`.
4. Send ChatGPT: `t1c-evidence.zip`, `t1c-evidence.zip.sha256`, `T1C-ACCEPTANCE-FINAL.json` and the console text. Never the token. The archive contains no token and no `.salt`; its own hash is recorded outside it.
5. STOP. Do not clean up until ChatGPT has reviewed the evidence and you decide. Then:
   ```
   node t1c.mjs %ACCT% cleanup
   ```
   and type the confirmation it prints (`DELETE quorum-t1c-test quorum-t1c-test-db <uuid8>`). It deletes only those two resources, checks the five existing databases are still present and production `quorum-ai` is still on `43b343b6-...`. Then revoke the token.

One manual item remains by design: if the compare prints `domains.json UNVERIFIED`, confirm in the dashboard that the throwaway Worker has no custom domain (it never had one).

## What the tool does (all automatic)
preflight (names free, 5/5 protected databases present, workers.dev subdomain exists) -> create database + test record, Worker V1 (secret, plain variable, D1 binding), workers.dev, cron `0 3 * * *` -> baseline snapshot and runtime check -> **cycle 1**: strict-inherit upload, activation, compare, rollback to V1, compare -> **cycle 2**: upload, activation, compare, **cron drift `*/10 * * * *` introduced**, compare (drift detected), **rollback to V1 with drift present**, runtime proven restored while cron drift remains, **cron restored independently by `PUT .../schedules`**, final compare -> final runtime (twice), test record, production read-only check -> sanitized archive -> STOP.
Every runtime poll is logged with UTC time, elapsed ms, HTTP status, response and match flag (`events.jsonl`), plus per-command logs and snapshots.

## Acceptance matrix (mapped to the ACTUAL T1 package; T1B record row numbers are not used)
| T1C check | Closes | T1 package reference | Pass condition (automatic) | Evidence file |
|---|---|---|---|---|
| C1 | s0 safety | s0, s2 | names free; ALL 5 protected DBs present (any missing = stop before mutation); production readable and on the approved baseline (unreadable = stop) | events.jsonl |
| C2 | s2/s3 baseline | s2, s3 | bindings d1+plain+secret, cron `0 3 * * *`, runtime `v1 ... record=t1c-original` | logs/01-*, t1c-before/ |
| C3, C4 (x2) | s4 + s10 bullet 1 | s4, s10 | upload not live (still V1); activation: active==V2 at 100% and runtime `v2 ... secret present, plain=hello, d1 bound` | upload-evidence-cycleN.json, logs/cycleN-02/03 |
| C5 (x2) | s5 + s10 bullet 2 | s5, s10 | compare before/after IDENTICAL, active version is the expected id | logs/cycleN-05 |
| C7 (x2), C8 | **s6 steps 1-3 (rollback) + T1B step 5 propagation, TWICE** | s6, T1B steps 5, 6 | rollback active==V1 at 100% and runtime v1 matched; attempts and elapsed time recorded; compare before/rolled-back IDENTICAL | events.jsonl, logs/cycleN-08..10 |
| C6 | **s6 step 4 (drift) - detection** | s6 step 4 | compare reports DIFFERENCE in `schedules.json` only | logs/cycle2-07 |
| C8 (cycle 2), C9 | **s6 step 4 rollback WITH drift + cron restoration (T1B step 6/1b)** | s6 step 4, FINAL_CUTOVER s1b | runtime restored to V1 while cron still `*/10 ...`; only schedules.json differs; then API restore leaves active V1 | logs/cycle2-10, events.jsonl |
| C10 (x2) | s5/s10 final | s10 | final compare IDENTICAL after cron restore | logs/cycleN-12 |
| C11 | data + runtime | s10 | runtime v1 twice, test record intact, cron `0 3 * * *` | events.jsonl |
| C12 | propagation recorded | T1B step 5 | >= 7 runtime attempts logged with elapsed times, 2 cycle summaries | events.jsonl, t1c-state.json |
| C13 | production unchanged | s0 | `quorum-ai` active `43b343b6...` before and after (read-only) | events.jsonl |
| C14 | sanitisation | s9 | archive has MANIFEST.sha256, no token, no `.salt` | t1c-evidence.zip |
Not repeated: the DDL reproduction and governance SQL (T1 s7 / T1B 6b) are already evidenced.
Cleanup (T1 s8) is a separate owner-confirmed step AFTER review.
Section 6 of T1 is defined as an observation; T1C records it as acceptance checks for the two gaps and takes no waiver.

## Safety corrections applied after ChatGPT's source review
C1 requires all five protected databases; production baseline verified before any change and again at C13 and before cleanup (fail closed); runtime polls need HTTP 200 plus the exact response and reject redirects; runtime/poll/dir overrides are refused outside a local mock; step-level reconciliation on restart with propagation evidence preserved; every snapshot capture is checked (exit status, no unavailable critical endpoint, stale folder removed first); archive includes acceptance results and final state, with its own hash recorded outside it; cleanup revalidates account, Worker, D1 binding and UUID, active version, production and protected databases and uses no force flag; token redacted on every error path. Each has a regression test in `cloud/t1c.test.mjs`.

## Tool limits to state plainly
- Worker-create, D1-create/delete and `PUT /schedules` request shapes were tested only against a local mock, not against Cloudflare. If Cloudflare rejects one, the tool stops with the HTTP status and error code, changes nothing further and deletes nothing. Report the message; do not improvise commands.
- Runtime checks use the real workers.dev URL; propagation time is measured, not assumed.
