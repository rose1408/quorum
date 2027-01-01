# Governance objects found in production (2026-12-29): preserved read-only evidence
- `production-schema.json`: sqlite_master entries of the 14 governance objects (11 with SQL) read from `quorum-ai-research-db` by Claude (read-only); schema text only.
- `workflow-runs-2026-12-29.json`: GitHub Actions runs created from 2026-12-28T16:00Z (00:00 Manila) to 09:00Z.
- `jobs-52419068928.json`, `jobs-52457816626.json`: job timings of the two relevant research-runner runs.
- `commit-introducing-rl-identity.txt`: the only commit that adds the rl_identity code to the Python ledger.
Not preserved because not available to Claude: Cloudflare account audit log, run logs of the in-progress runner job, the token's last-used time.
