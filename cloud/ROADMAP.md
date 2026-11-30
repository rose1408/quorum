# Quorum cloud completion gates

Scope: Quorum only, free-first, owner-only, real trading disabled. Code complete and production acceptance are different gates. Do not mark prospective performance complete until measured.

| Workstream | Current state | Completion evidence |
|---|---|---|
| Data backfill | V8.1 bounded recent-to-seven-day historical paging | Live older-page readback, no duplicate or revised evidence, bounded CPU and rate usage |
| Session calendar | Unverified | Provider-specific calendar with holiday/DST fixtures, closure distinct from outage |
| Alternative Exness feed | Blocked on supported cloud feed | Verified broker/public data entitlement, separate provenance, no PC dependence |
| Statistical validation | Screening only | Frozen hypothesis protocol, sufficient independent sample, multiple-testing correction, uncertainty report |
| Virtual laboratory | Multi-bar cohort simulation | Persistent per-bar account/position state, restart and gap tests, partial exits, combined exposure caps, no real orders |
| Strategy lifecycle | Review-only leaderboard | Immutable qualification and suspension decisions with independent evidence, no auto execution |
| Cloud supervisor | Bounded checkpoint jobs | Resource telemetry, job leases and stall recovery, observed CPU/storage budget |
| Backup and recovery | D1 Time Travel available | Isolated restore drill and integrity check; never restore production merely to test |
| Dashboard and notification | Implemented, V8 browser acceptance pending | Owner browser check; actual event delivery and visible evidence |
| PC-off operation | Pending longitudinal acceptance | Heartbeats and closed-candle evidence across a declared unattended interval |

The existing Python research engine is a reference; cloud parity is not claimed. A passing synthetic test is not proof of market performance. No paid service or external credential is assumed.
