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

Verified subsequent checkpoint 86c8234: 181 unit tests and 15 evaluations passed
on each of Python 3.10 and 3.12. Later adaptive, dashboard, provider and integration
tests require separate CI verification. Read-only Kraken and Twelve Data adapters
now exist; live credentials, provider entitlements and network operation remain
unverified. Deriv and MT5 native connectors are still outstanding.

Integrated cycle: native Deriv and MT5 demo adapters, terminal loss metadata,
monetary paper sizing helper, virtual accounts, matched-window comparisons,
persistent scheduler, and read-only dashboard routes implemented on development
branch. Live provider and MT5 verification, real prospective learning evidence,
complete feature-level dashboard and remote security are not yet accepted.

Public-data verification workflow added for Kraken and Deriv, explicitly
historical replay only; actual prospective performance and broker cost evidence
remain mandatory acceptance gates. Source-level security review in SECURITY_REVIEW.md.

Verified checkpoint 7ee643d: 193 unit tests and 15 evaluations passed on
Python 3.10 and 3.12. Public data workflow run 46351700306 succeeded on 60c4a05:
Kraken BTCUSD reported 720 closed candles; Deriv Step Index reported 999.
Two research replays each; zero forward observations/virtual trades in that run.
Costs were hypothetical; no prospective performance or profitability verified.
V3 now excludes backfilled candles predating candidate creation from prospective
learning and paper simulation. Backup command and regression tests added.

Finalization: prospective adaptive-vs-full-grid matched-window trials added;
virtual accounts now apply daily loss, marked drawdown and losing-streak gates;
suspended virtual positions continue protective exits. No actual prospective
comparative results claimed. Tests pending.

Added adaptive-vs-static prospective trials, Windows CI, narrow source/history
security checks, local readiness evidence CLI and Windows setup guide. Real
broker costs, all-market history, nonoverlapping prospective results and
independent security acceptance remain unverified.

Dashboard evidence filters and source metadata view added. Portfolio page now
shows actual aligned closed-return correlations with at least 30 observations;
missing/unmatched data is not interpreted as zero correlation. This remains
read-only research, not consolidated account exposure.

Cloud V5.1: owner selected four streams, Cloudflare + GitHub free-first. V3 deployed health confirmed, but both collector/candle tables empty; no accepted scheduled collection. Integrated V5.1 Worker includes public shell, owner-gated data API, chart, deterministic research families, chronological holdout, frozen prospective trials, independent hypothetical paper accounts, research heartbeats and migration. V5 cloud tests and narrow security CI passed. V5.1 CI pending. No production deployment of V5.1 or Cloudflare runtime/CPU acceptance yet. Deriv public mappings and private Access config must be verified. No full Python parity, broker-certified costs, learning edge or execution authorization.
