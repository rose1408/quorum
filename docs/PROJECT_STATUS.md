# Quorum development status — 2026-11-30

Draft PR #1, branch quorum-research-foundation. Main unchanged.
Baseline CI at 2a8504c: Python 3.10 and 3.12 each ran 180 tests; one failure
(test_position_limit_and_open_positions); evaluations skipped. The regression
was addressed by explicit existing exposure reconciliation; new CI pending.

Implemented, verification pending: cost-inclusive risk, exposure reconciliation,
local feed bridge, market profiles, persistent experiments, dataset checkpoints,
frozen forward evidence, adaptive family budgeting, paper suspension and local
read-only dashboard. This is NOT an operational continuous learning deployment.

Outstanding: native authenticated providers and rate limits; instrument-specific
contract conversions and verified cost metadata; stronger session calendars;
independent forward cohorts and equivalent champion/challenger comparisons;
paper simulator; worker leasing/heartbeats/recovery; authentication for remote
dashboard; full security audit and real-data validation. No real orders.
