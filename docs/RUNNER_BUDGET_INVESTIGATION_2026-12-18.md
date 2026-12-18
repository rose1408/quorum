# Runner daily-read-allowance investigation, 2026-12-18 (evidence only; no budget or code change)

Source: read-only queries of the production D1 database on 2026-12-18 about 07:00 UTC. The Python runner has no per-query counters (the counters are Worker-only), so the cause can be narrowed but not proven.

## Facts
- Runner reads (github-lab-runner, rows_read): Dec 13 862,344; Dec 14 1,006,021; Dec 15 1,007,238; Dec 16 1,019,443; Dec 17 1,021,782; Dec 18 1,003,521. The 1,000,000-row daily cap was reached every day from Dec 14 on; the cap is unchanged. Dec 18 therefore matches the baseline in total.
- Last budget update (the moment of the final flush before the pause): Dec 17 at 23:25 UTC; Dec 18 at 04:20 UTC. So the cap was reached earlier on Dec 18, not at a higher total.
- Jobs finished on Dec 18 (UTC): 117 DATA_QUALITY and 19 ALERT_CHECK, all with finish times between 00:00:34 and 00:07:36 UTC. Their keys are hourly buckets created the previous day (for example bucket 499297 is 2026-12-17 01:00 UTC), so they were the backlog of the previous day, run just after the budget reset.
- Jobs created on Dec 18 and still PENDING with zero attempts: 38 DATA_QUALITY, 6 ALERT_CHECK, 7 DISCOVERY_ROUND, 2 RESEARCH_ROUND, 2 AGGREGATION_CHECK (oldest created about 02:17 UTC). The runner status is PAUSED_BUDGET. Zero attempts means no failing or retrying job loop.
- Each completed data-quality job reads about 4,000 candles (result bars 3,335 to 3,985); 136 jobs a day account for the order of one million rows with the per-job reads seen in results (about 7,000 rows each including related reads).
- On Dec 13 to 17 the discovery and research rounds completed every day. On Dec 18 they had not run when the allowance ran out.

## Conclusion
The daily allowance is consumed by the data-quality and alert jobs themselves, about 136 to 160 a day, each re-reading its candle window. On Dec 18 the previous day's queued jobs ran first at the reset and used the whole allowance, so the new day's research jobs (created from 02:17 UTC) wait for the next reset. No runaway, failure loop or unexpected consumer was found. This does not prove that the incremental cache of PR #81 is ineffective in production: with no runner-side counters its effect cannot be separated from the job reads. An earlier note in the ledger that the runner was at 8,392 rows at about 03:40 UTC conflicts with these timestamps and should be disregarded.

## Not done (needs approval, because the owner asked for no speculative optimisation)
- A bounded runner-side counter by job kind (like the Worker counters, no parameters) would show reads per job kind. It is the evidence step before any change to job order, to the amount each data-quality job reads, or to the allowance. Neither the allowance nor job order has been changed.
- Observation for the owner: the cap is reached before research jobs run on days with a backlog. Whether to give research rounds priority over data-quality backlog, or to stop re-checking buckets that are already settled, is a decision for after measurement.

## Starvation mechanism and proposed remedy (PROPOSED; not implemented)
Mechanism (read from `quorum/lab_jobs.py`): jobs are claimed strictly oldest first (`ORDER BY created_at`), with no category share, and nothing is claimed once the day's 1,000,000-row cap is reached. A backlog of older hourly data-quality and alert jobs therefore runs before the discovery and research rounds created later, and on a day when the backlog uses the allowance the research rounds wait for the next reset (observed 2026-12-18: 9 discovery, research and aggregation jobs pending with zero attempts).

Proposed remedy, to be built only after a full day of per-category measurements and with the owner's approval because it changes job order: (1) inside the same cap, give each category a daily share and claim from the category furthest below its share (research and discovery get a protected minimum; data quality keeps enough for stale-data detection); (2) optionally, when several pending data-quality jobs exist for the same stream, run the newest and mark older ones superseded, because each job is a snapshot of the stream's current state (this removes redundant reads, but the per-hour verdict history in `lab_quality_reports` would have gaps for superseded buckets, so it needs a decision); (3) neither changes the cap, gates, holdout rules or qualification standards.
