# Step Index regime family (step-regime-v1)

Evidence (production D1, read-only, 2026-12-20): Step Index discovery on STEP_INDEX/DERIV_PUBLIC/M5 returns FAMILY_EXHAUSTED daily because all 60 step-discovery-v1 candidates have ledger states. Candidate identity does not depend on data, so fresh data cannot reopen them. That is the intended anti-overfitting protection and is unchanged. smc-sr-v1 does not apply to Step Index.

What this adds: a separate, pre-registered, bounded family of 30 candidates with different logic (trend pullback, range fade, squeeze breakout, momentum exhaustion, regime switch; 3 parameter sets x 2 exits each). Same gates as every other discovery: training screen, neighbour check, one holdout look per round with the global multiple-look penalty, spread/slippage stress, both timing nulls, 200 fresh bars minimum, embargo.

Unchanged: step-discovery-v1 pool and counters, spent holdouts (shared: a holdout spent by either family blocks both until 200 fresh bars exist), rejected candidates, history, budgets, qualification gates, disabled trading. No automatic orders. Scheduling: one extra DISCOVERY_ROUND job per day for Step Index (about 10k rows, within the existing daily cap).

Expected: while the latest holdout is spent the round returns AWAITING_FRESH_HOLDOUT until 200 new qualified bars exist; then it tests up to 20 candidates per round, at most two or three rounds to exhaust the 30. A pass is exploratory evidence only; Step Index is synthetic.

## Early exhaustion check (status precedence)

For `step-discovery-v1` and `step-regime-v1` the discovery job now reads the family's candidate ledger before it loads or qualifies any candle
(`step_discovery.exhaustion_status`). Candidate identities are hashes of the candidate definitions, so they can be derived without data and their latest
states read in one query. Only when every candidate is tracked and its latest state is REJECTED does the job return `FAMILY_EXHAUSTED` early
(`exhaustion_check: "EARLY"`). Incomplete (untracked or DRAFT), interrupted (VALIDATED/BACKTESTED) and unavailable (read error, empty pool, unknown
state) ledgers all continue into the unchanged, fully gated path.

Intentional precedence change: for an exhausted family `FAMILY_EXHAUSTED` is now reported ahead of `DATA_NOT_QUALIFIED`, `INSUFFICIENT_DATA`,
`EXECUTION_COST_UNVERIFIED` and `AWAITING_FRESH_HOLDOUT`, because nothing is owed to a family with no untested candidates whatever the data looks like.
`FAMILY_NOT_APPLICABLE` is also resolved before data is loaded. No gate for an untested candidate is changed, no holdout is touched.
