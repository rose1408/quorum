# Hourly data-quality backlog: possible redundancy (observation only, scheduling unchanged)

Source: read-only D1 queries, 2026-12-18, jobs created on 2026-12-16 UTC (a normal full day). No change to job priorities, job creation or any gate is made or proposed to be made before measurement.

| Stream (symbol:provider:timeframe) | Hourly data-quality jobs done | Distinct outcomes (verdict + reason + unresolved count) | Bars read per job |
|---|---|---|---|
| BTCUSD:BIQUOTE_AGGREGATE:300 | 23 | 2 | 3,920 to 4,200 |
| STEP_INDEX:DERIV_CTRADER_DEMO:300 | 23 | 2 | 2,768 to 3,049 |
| STEP_INDEX:DERIV_PUBLIC:300 | 23 | 1 | 5,732 to 6,012 |
| STEP_INDEX:DERIV_PUBLIC:900 | 4 (slow target, every 6 hours) | 1 | 1,910 to 2,003 |
| US30:BIQUOTE_AGGREGATE:300 | 23 | 1 | 3,447 to 3,714 |
| XAUUSD:BIQUOTE_AGGREGATE:300 | 23 | 1 | 3,446 to 3,714 |
| XAUUSD:BIQUOTE_AGGREGATE:900 | 23 | 1 | 1,254 to 1,343 |

Reading: on that day five of seven streams produced the same quality outcome in every hourly check, and two produced two outcomes. Each check reads the stream's stored window (thousands of bars). Together the data-quality jobs account for roughly half a million of the runner's daily rows (about 140 jobs times about 3,700 bars); the rest is other work and is not attributed yet.

What this suggests, not proves:
- Many hourly checks repeat an unchanged answer. A consolidation might be possible, for example re-checking only when new bars or new defects exist, or a longer interval for streams whose outcome has been stable.
- A check is also what notices a stream going stale or a new defect, so a longer interval delays that notice by up to the interval. Whether the delay is acceptable is an owner decision.
- When the cap is reached, queued checks of one day run first after the reset and delay that day's discovery and research rounds (see docs/RUNNER_BUDGET_INVESTIGATION_2026-12-18.md).

Before any change: the new runner counters (table `quorum_runner_profile`) give rows per job category per day, so the share of data-quality checks, alerts, discovery and research can be read directly instead of estimated. The next complete UTC day with those counters is the comparison base. Nothing here changes scheduling.

## Diagnostic write semantics (at-most-once)
Runner counters are written with additive upserts. A write whose answer is lost may already have been applied, so a failed or unanswered write is never retried: the tally is dropped and counted in `dropped`. Counters can therefore undercount (a lost write, a restart before a flush, a dropped bucket) and never overcount. Pending tallies are limited to 40 (day, category) keys, and after 3 consecutive failed flushes the runner stops attempting diagnostic writes until it restarts (about every 290 minutes), so a missing table or prolonged D1 outage costs at most a handful of calls.
