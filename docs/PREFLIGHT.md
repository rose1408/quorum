# Day-of preflight (one command; read-only; replaces the separate Wrangler commands)

## Why Wrangler failed (diagnosis; no credentials were seen)
The three errors seen with Wrangler 4.177.0 point at two separate, ordinary causes, not at the release:
- **6003 "Invalid request headers" and 6111 "Invalid format for Authorization header"**: Cloudflare rejected the header itself. The usual cause is the pasted token: quotes, a space or line break inside it, a leading `Bearer `, a `NAME=` line, or a cut-off paste. A CMD `set /p` prompt shows and keeps exactly what was pasted.
- **10000 "Authentication error"**: a well-formed token that does not authorise the call. Wrangler also calls account and membership lookups that a token scoped to Workers and D1 only does not cover (community reports name the missing User Details and Memberships read permissions), so Wrangler can return 10000 for a token that works for the Worker and D1 APIs themselves.
These are inferred from the error codes and Cloudflare's published behaviour; the token itself was never inspected. `preflight.mjs` avoids both: it calls the Cloudflare HTTPS API directly (the same API `snapshot.mjs` already uses), reads the token at a hidden prompt, and tells you in plain words if the pasted text has a quote, space, `Bearer`, `=`, a wrong length or a wrong character.

## What it does (and cannot do)
Only GET requests and one SELECT-only D1 query path exist in the code (any other request is refused by the script itself, and the tests check the requests a mock server received). It checks, in order, and stops at the first failure:
1. token shape (before any request); token verify (informational);
2. production Worker `quorum-ai`: the one active version is `43b343b6-dd9e-4c16-a169-25a7a839e200` at 100%, cron `* * * * *`, 11 bindings (7 plain, 3 secret, 1 D1; names and types only);
3. all five protected D1 UUIDs exist;
4. D1 read budget (last four days; fails at 3,800,000 or more; notes 2,800,000 or more), protected counts (holdouts exactly 3, calendar 0, rejections 274+, experiments 326+, states 568+, datasets 23+), 14 governance objects (verify-only);
5. the D1 Time Travel bookmark and the time (UTC and Manila);
6. only if everything above passed: the production snapshot folder `before` (through the shipped `snapshot.mjs`, which must sit in the same folder). An existing `before` folder is never overwritten.
It never deploys, restores, writes to D1, changes a binding, secret, schedule or Access policy. Exit code 0 only if every check passed.

## How to run (Windows CMD)
1. Create ONE short-lived token (dashboard, My Profile, API Tokens): this account only, Workers Scripts **Edit** and D1 **Edit** (Cloudflare's D1 query API needs D1 Edit even for SELECT; Workers Scripts Edit is what the later cutover needs, so one token serves the preflight, the cutover and G2 and nothing has to be recreated), expiring within one day. The preflight itself only ever sends GET requests and one SELECT-only query, whatever the token allows. `docs/CUTOVER_OWNER_PROCEDURE.md` is the single consolidated procedure.
2. In `C:\quorum-cutover` (with `snapshot.mjs` and `preflight.mjs` from `docs\owner-tools`, hashes checked as before):
```
node preflight.mjs <your 32-character account id> preflight-out
```
3. Paste the token at the hidden prompt and press Enter. Nothing is shown and nothing is saved. Do not type it into `set`.
4. Send ChatGPT `preflight-out\preflight-evidence.json` and the printed SHA-256. Do not send the token or any `.salt` file (keep `preflight-out\before\.salt` on your computer). Then move `preflight-out\before` to `C:\quorum-cutover\before` (checkpoint 3 expects it there) and revoke the token.
If it stops, read the FAIL line. Fix only what it names (for a shape message, paste again; for a 10000, the token lacks the permission named above), then run it again. A check that fails on the production state (version, cron, counts, budget) means stop and tell ChatGPT; do not continue to the cutover.
