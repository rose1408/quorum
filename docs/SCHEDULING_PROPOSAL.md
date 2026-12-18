# Scheduling proposal: protected research capacity and maintenance consolidation (PROPOSED, nothing implemented)

Status: design for investigation, approved for review only. No scheduling change is made until a full UTC day of per-category measurements (table `quorum_runner_profile`, from the first complete UTC day after the runner restarts on PR #87) has been reviewed. The 1,000,000-row daily cap, the gates and every research protection are untouched by this proposal.

## 1. Problem (measured 2026-12-18)
Claims are strictly oldest first and stop at the cap, so a backlog of hourly data-quality and alert jobs can use the whole day's allowance and delay the discovery and research rounds created later (see docs/RUNNER_BUDGET_INVESTIGATION_2026-12-18.md).

## 2. Illustrative allocation (owner's preliminary figures, not approved settings)
| Category | Share of 1,000,000 rows | Rows |
|---|---|---|
| Data quality | 35% | 350,000 |
| Autonomous discovery | 30% | 300,000 |
| Strategy evolution (research rounds) | 20% | 200,000 |
| Alerts and maintenance | 10% | 100,000 |
| Emergency reserve | 5% | 50,000 |
Final figures are to be recommended from measured per-category use after the first complete measured day. The existing observation that data-quality checks read roughly 0.5M rows a day (about 140 jobs of 1,200 to 6,000 bars) already exceeds 35%, so the measured share may justify a smaller data-quality budget only if consolidation (section 4) removes redundant reads first.

## 3. Mechanism (design)
1. Each claim chooses the category with the lowest used-share-to-target ratio among categories that have a runnable job, then the oldest job within it. Ties and empty categories fall through, so no capacity is idle.
2. Borrowing: a category may exceed its share only with capacity that other categories have not used, and only after the share-holder has had its turn that UTC day (a category with pending work and unused share is served first). Borrowed capacity is reclaimable: borrowing never pushes another category's remaining protected share below its unused amount, and the reserve is claimed only by jobs flagged mandatory.
3. Estimated job cost: before claiming, use a rolling median of that category's measured rows per job (from `quorum_runner_profile` divided by jobs) so a job is not started if it would exceed the day's cap; a category without history uses a conservative documented default.
4. Starvation prevention: any pending job older than a fixed age (for example 6 hours) is eligible for the reserve; a category with pending jobs and zero claims for a configured window is served next regardless of ratio.
5. Mandatory data-quality dependencies: discovery and research read the data-quality verdict of their stream. If the latest verdict for a stream is older than its freshness bound, that stream's data-quality job is mandatory and is served from the reserve, so research never runs on unverified data and the share rules cannot bypass a gate.
6. Cap: the runner's existing `budget_ok` check stays the last word; shares only order work inside the cap.

## 4. Consolidating redundant pending maintenance (design)
- When several hourly data-quality (or alert) jobs for the same stream are pending, run only the newest. Each job assesses the stream's current stored window, so the newest job covers what the older ones would have said about the present.
- History is not deleted and nothing is fabricated: every older job gets an explicit terminal state `SUPERSEDED` with `superseded_by` (the job id that covered it) and the time, written as a separate append-only record. The per-hour verdict series then shows a recorded gap ("superseded by job X") instead of an invented result.
- Stale-data detection stays hourly in a different form: a cheap freshness probe (latest epoch per stream, one row per stream) is not superseded, so a stream going stale is noticed within the hour even when its full check is consolidated. A full check also runs whenever the probe sees new defects, a newly closed gap, or a changed provider status.
- Never consolidated: jobs of different streams or providers, any job requested by the owner, and the check that gates an artifact currently under holdout evaluation.

## 5. What measurements decide
Rows per job by category and stream, the share of data-quality reads that repeat an unchanged verdict, cache hit rate (`cache_hits` against `cache_misses`), backlog depth at each reset, and how often a stream's verdict changes between hourly checks. Decision rule: consolidate only where the verdict was unchanged in at least the large majority of checks over several days AND the freshness probe covers stale-data detection; otherwise keep hourly.

## 6. Review steps before implementation
Measured day reviewed; final shares recommended; owner approval; tests for fair claiming, borrowing, mandatory dependencies, superseded records, restart and duplicate-claim safety; six required checks; then a production watch with the previous behaviour available by reverting one merge.

## 7. Corrections after review (these replace the conflicting parts of sections 3 and 4)
1. **Cost estimates are not upper bounds.** A median is a typical cost, not a limit. Admission uses a conservative estimate: the larger of the 95th percentile of that job kind's measured rows over the last several days and the largest value seen for the same stream, plus a fixed safety margin; a kind without history uses a documented high default. A job that runs past its estimate is allowed to finish only if the remaining allowance after it still covers the protected reserve for mandatory jobs; otherwise it is stopped at a safe point by a per-job read cap (a read-limited job fails as retryable and its partial reads are still counted). Unexpectedly expensive jobs are reported in `quorum_runner_profile` through a count of jobs that exceeded their estimate (to be added with the implementation, measured first).
2. **Consumed capacity cannot be reclaimed.** Borrowing is therefore limited to what remains after setting aside a forward reserve: before any category borrows, the scheduler keeps enough unused allowance for the mandatory jobs still expected that UTC day (stale-stream data-quality checks, the alert check that delivers the daily report, and recovery work), computed from the hours remaining and their measured cost. Borrowed rows are never "returned"; the guarantee is that the reserve is not spent, not that borrowed rows come back. Borrowing stops at a fixed fraction of the day's cap (to be set from measurements).
3. **Research capacity and mandatory checks together.** Each category has a protected minimum that other categories cannot borrow below, and mandatory data-quality jobs for a stream are admitted before research on that stream regardless of ratio; the research minimum is protected from borrowing by non-mandatory work only, so neither side weakens the other.
4. **Freshness probe limits.** A latest-candle probe sees staleness and a new last bar. It cannot see a revised historical bar, a repaired gap, or a gap in the middle of the window. Comprehensive window checks therefore keep running on a fixed periodic schedule (at least every few hours per stream, an interval to be set from measurements) and whenever the probe, the repair log or a collector reports a revision, gap repair or provider status change. Consolidation only removes extra checks inside that interval.
5. **Alert jobs.** Alert checks are not superseded in the first implementation. They may be reconsidered only after tests prove that one later run always delivers every event the skipped runs would have, including events with a time window shorter than the gap, and the owner approves.
6. **Required tests before implementation:** UTC day rollover (shares and spent counters reset; a job straddling midnight is charged to the day it ran); restart in the middle of a day (spent shares are read back from the stored table, never assumed zero); concurrent claims by two runners (one claim wins, share accounting not double counted); exhausted category allocations (the category waits, borrowing rules apply, reserve untouched); an estimate that is exceeded by a large factor; superseded records are append-only (no update or delete), reference the covering job, and never create a verdict row; a stale stream is detected with consolidation active; the daily cap check stays the last word.
