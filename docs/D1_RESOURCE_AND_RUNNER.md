# D1 resource investigation and runner verification (2026-12-08)

## Evidence so far (Cloudflare account analytics; no D1 query was issued after the quota error)
- D1's free quota (5M rows read/day, reset 00:00 UTC) is **per account**. On Dec 8 another application's database (music-inc-demo-db) read about
  4.46M rows; Quorum read about 0.74M. Quorum was not the heaviest reader. That application was not touched and is not Quorum's to change.
- Query **counts** and **rows read** are different measures. Analytics gives both (`readQueries` vs `rowsRead`). A step of about +1,000 queries/hour from
  01:00 UTC Dec 8 is a count change; Quorum's rows read stayed near 85k/hour. Whether a code change or a workload caused the step is **not yet attributed**.
  Quorum PRs #15-#20 merged later in the day than 01:00 UTC; the hourly series shows no step at their merge times. No evidence ties the Premium Fusion upload to the load.
- Attribution after the reset uses only bounded reads: `quorum_read_budget` by source for Dec 7-8, the `quorum_query_profile` signatures, `lab_jobs` counts by kind/hour,
  `quorum_workers` heartbeats. Until then no cause is claimed.

## Changes made (Python only, merged by the normal gates)
| Change | Why |
|---|---|
| Quota backoff 10 min, 20, 40, 60 (cap), shortened to land 30 s after UTC midnight | no retry storm; one probe per backoff step |
| Transient D1/API errors outside a job back off 30 s to 15 min | claim/scheduling failures no longer crash or spin |
| Heartbeat write skipped unless status changed or 5 min passed | removes ~60% of idle-time writes |
| `RUNNER_MODE=drain` (workflow default): do due work, exit; exit at once on quota | no continuous run, no idle polling, probe once per schedule |
Optional research is the only thing the runner does; collectors are separate workflows and never shed. The runner cannot reserve D1 capacity
**against other applications** and does not claim to: its own 1,000,000 rows/day budget limits only itself.

## Runner duration: intentional wait versus computation
The old loop ran up to 290 minutes by design (stay inside GitHub's 6-hour limit, restart job after 240 s). Its work is short bursts (each job capped at 600 s)
separated by 120 s idle sleeps, so nearly all of the 4 h 50 min was waiting. Exact compute seconds per run need `lab_jobs` started/finished times
(after the reset) and are not claimed here. The repository is public, so standard GitHub-hosted runner minutes are free; the saving from drain mode is D1 queries
and idle processes, not billing. GitHub Actions usage figures themselves are not readable from this environment (owner can read them under Settings, Billing).
Scheduling after the change: cron 17 and 47 past each hour, concurrency group `lab-runner` (one active run, none cancelled), 55-minute timeout, 45-minute loop.
Recovery: jobs hold expiring leases and are fenced, so a lost run never loses work; a skipped schedule is covered by the second cron. Rollback: set `RUNNER_MODE` to `continuous`.

## Isolation options (documentation only; nothing migrated, nothing paid)
1. Separate Cloudflare account for Quorum: gives Quorum its own free quota; needs a new account, token and data move (owner decision, no cost).
2. Keep one account and accept shared quota: current state; Quorum limits itself, other applications can still exhaust the account.
3. Paid Workers plan: lifts the limit, but is paid and therefore not enabled.
4. Reduce other applications' reads: belongs to their owner.

## Correction 2026-12-09: drain mode replaced by interval mode
Evidence: after PR #21 the scheduled drain runs depended on GitHub cron. No scheduled run occurred between 00:32 and 04:00 UTC on Dec 9 (about seven were due), a test
notification waited, and the dashboard read the finished run's STOPPED heartbeat as unhealthy. This repository's collector workflow already records that GitHub cron
has not fired reliably. Fix: the runner stays alive (290-minute window, restart job and cron safety net restored) and checks for due work every 600 seconds
(`RUNNER_IDLE_SECONDS`, clamped to 30-600) instead of every 120. That keeps the heartbeat under the 900-second health rule, bounds delivery latency to about 10 minutes,
and cuts idle polling about fivefold. Quota backoff, transient-error backoff and heartbeat throttling are unchanged. `RUNNER_MODE=drain` remains available for an external trigger.

## Attribution of the +1,000 queries/hour step (2026-12-09)
Evidence (Cloudflare analytics plus `quorum_read_budget`): with no runner active on Dec 9 01:00-04:00 UTC, Quorum's baseline was 1,755-1,901 read queries
and 57-66k rows per hour (Dec 7 baseline: about 1,930 queries and 75-90k rows per hour). On Dec 8 01:00-04:00 UTC it ran 2,995-3,315 queries and 139-192k rows per hour.
`worker-http` reads were 0 on Dec 6 and Dec 7, 279,718 on Dec 8 and 10,389 on Dec 9 (no dashboard open). Lab job creation was identical before and after the step.
Conclusion supported by this evidence: the extra load was dashboard traffic. Open `/lab` tabs refreshed `/api/lab/overview` (about 13 D1 queries) every 60 seconds.
Fix: the page polls every 5 minutes, never while hidden, and refreshes once on return; the Worker memoises the overview for 60 s (writes and `?fresh=1` bypass it).
Not claimed: which specific tabs or devices were open. After this deploys, `worker-http` per-day reads with a dashboard open should stay near the Dec 9 level.
