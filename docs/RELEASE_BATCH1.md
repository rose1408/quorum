# Batch 1 reliability release (candidate)

Branch `release/batch1-reliability-2026-12`. Contains only the Batch 1 changes (D1 diagnostics, Deriv restart job, corrected MIN/MAX scans, read-budget meter with per-source accounting, tests). No Stage 3-8 work. **Not merged, not deployed. Needs explicit owner authorization at the final step.**

## Gate checklist (all must be true before asking for authorization)
1. CI green on the release commit (tests, cloud unit tests, narrow security checks). Record run ids in `docs/AUDIT_LEDGER.md`.
2. `node --test cloud/*.test.mjs cloud/collector/*.test.mjs` passes locally, including `release-integrity.test.mjs` (bundle equals a fresh build, deterministic, only the three known sibling modules).
3. Migration reviewed: `cloud/read-budget-schema.sql` is one `CREATE TABLE IF NOT EXISTS`, no DROP/DELETE/UPDATE/ALTER; enforced by test; safe to run twice.
4. Recovery point recorded immediately before release (see below).
5. Rollback tested on paper below, previous bundle reproducible from git.

## Recovery point (take right before deploying)
- D1 Time Travel bookmark for `quorum-ai-research-db` (Cloudflare dashboard, D1, Time Travel tab, or `wrangler d1 time-travel info quorum-ai-research-db`). Record the bookmark id and timestamp in the ledger. Free-plan retention is 7 days.
- Previous Worker: version `8c9e56bf` (bundle from commit `e1e8163e3d70298909743532d03cf67e6a091af3`, reproducible with `git show e1e8163:cloud/dist/worker.single.mjs`).
- Candle data is only about 7.7k rows and the research evidence tables are never rewritten by this release.

## Release steps (after authorization)
1. Merge the release PR to main (this also activates the new `restart` job in `deriv-collector.yml`).
2. Apply the migration: run `cloud/read-budget-schema.sql` against the production D1 database (additive).
3. Deploy `cloud/dist/worker.single.mjs` from the merge commit, keeping `ctrader.mjs`, `research-v12.mjs`, `v12-acceptance.mjs` as deployed (unchanged, identical to the baseline).
4. Verify (LIVE acceptance): Worker version label changes; `/api/home` returns a `budget` object; within 10 minutes `quorum_read_budget` has a `worker-scheduled` row and a `github-deriv` row; US30, XAUUSD, BTCUSD candles stay fresh (< 10 minutes); no `SCHEDULER_FAILED` in `quorum_workers`.

## Rollback
- Worker: Cloudflare dashboard, Deployments, roll back to version `8c9e56bf`, or paste the bundle from `e1e8163`. The old Worker ignores `quorum_read_budget`, so the table can stay.
- Workflow: revert the merge commit on main (restores the in-job restart step).
- Database: `DROP TABLE quorum_read_budget;` is the full rollback of the migration. No other table is touched. If anything else looks wrong, restore from the Time Travel bookmark.

## Known limits (stated, not hidden)
- Budget coverage is incomplete by design: Worker scheduled runs, Worker HTTP (a lower bound, flushed at most once a minute per isolate) and the two GitHub collectors. Dashboard, MCP and wrangler queries are not counted. Shown in `/api/home` as `budget.coverage`. The Cloudflare metrics page remains authoritative.
- Metering overhead: one UPSERT per scheduled run, one per collector pass (5 minutes), at most one per minute per isolate for HTTP.
