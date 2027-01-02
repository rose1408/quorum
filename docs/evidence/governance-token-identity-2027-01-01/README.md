# Governance incident: repository-secret token identity (owner-authorized one-off, 2027-01-01)

Question: is the API token behind the repository secret `CF_API_TOKEN` the token (identifier `83a6db0f1309217ad5a2e8fd540efe4e`) that made the 67 D1 query events in Cloudflare's audit log on 2026-12-29 (first event 05:37:22.846Z)?

Method: a temporary, read-only workflow (`token-identity-check.yml.txt` in this folder, stored with a `.txt` suffix so it cannot run) ran once on a draft pull request from a branch of this repository (`pull_request` opened event, PR #120, closed unmerged). Security properties, checked before the push and tested locally against a mock API including a hostile response that echoes the token: `permissions: {}`; no checkout and no third-party action; the secrets reach one step through its environment only; the script makes two GET requests to Cloudflare's token-verify endpoints; it prints only the endpoint name, a token identifier that must match 32 lowercase hex characters, a status from a fixed list and a true/false comparison; it never prints the token, the account id or any response body; timeout 3 minutes.

Result (workflow run 53148122115, job 164580916051, started 2027-01-01 13:55:43Z = 21:55:43 Manila, conclusion success). The five output lines are in `job-output-lines.txt`; the complete job log has SHA-256 `b5972fe8e4352dfd7a1685dce7e76e1deccdc5a2b44587be2a5ddca5c4f81498`:
- secret `CF_API_TOKEN` present: True
- endpoint: user (a user-owned token)
- token identifier: `83a6db0f1309217ad5a2e8fd540efe4e`
- status: active
- matches the audit identifier: True

Interpretation: the repository secret's token IS the token that authenticated the 2026-12-29 audit events. This is independent of the run log (which prints no SQL) and closes the open comparison. It does not reveal the statements; that remains inferred from the code and the resulting schema (see `docs/GOVERNANCE_OBJECTS_FINDING_2026-12-29.md`).

Removal: PR #120 closed unmerged; the workflow file was never on `main`; a commit on the temporary branch deleted the file. The branch name itself could not be deleted from Claude's session (the proxy refuses branch deletion): the owner or ChatGPT should delete branch `tmp/token-identity-check`. No secret, token value or account id is in this folder.
