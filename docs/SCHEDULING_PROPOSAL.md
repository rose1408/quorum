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
