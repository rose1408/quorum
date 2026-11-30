# Quorum independent research foundation

This is a local, paper/advisory-only foundation. No order routing, API trading keys,
or automatic strategy promotion. The Python worker requires an always-on host
or a scheduler invoking it; this repository does not itself run continuously.

## Run
```
python -m unittest discover -s tests
python -m quorum.evals
python -m quorum.learning quorum.local.json --once
python -m quorum.learning quorum.local.json --interval 3600
```

Copy the example manifest to quorum.local.json, supply your own local closed-candle
CSV exports from MT5 or the existing feed collectors, and enter verified venue
costs in price units. Exported timestamps are candle OPEN times and must be UTC
or have a known fixed offset; handle DST before ingestion. Do not commit private
datasets, account details, tokens or SQLite state. No Premium Fusion files are
modified. The local export interface is not a live provider API adapter.

The worker fingerprints each dataset, records all candidate experiments and
holdout votes in SQLite, rejects revised/truncated histories in the same lineage,
and measures the preceding frozen candidate against newly appended bars.
This is adaptive parameter research, not proof of profitable learning. Forward
observations are exploratory and may have few or unresolved trades. They do not
promote a candidate or authorize trading. The next milestone needs immutable
candidate cohorts across many forward windows, paper-fill import, drift halts,
a persistent champion/challenger protocol and validated broker contract sizing.
The worker currently processes markets sequentially and research errors are
recorded per symbol. Use a single worker per database. A source/config revision
starts a new lineage; retain prior records for audit.

Current profiles: step, xau, us30, forex, metals, synthetic, crypto, generic.
All data is provided by the operator; native provider fetching and broker
verification are not implemented. Monetary sizing still assumes account
currency equals quote currency and one unit moves one monetary unit per price
point; do not interpret these research sizes as broker lots. Gap buffers are
not guarantees. License selection is an owner decision; public is not the
same as open source.

## Local data bridge and forward cohorts
```
python -m quorum.feed_bridge research-data/mt5-history.json research-data/STEP.csv --timeframe 300
```
The bridge accepts the read-only Premium Fusion MT5 candle-history JSON envelope
or normalized chart JSON with UTC epoch timestamps, skips open candles, refuses
historical revisions and atomically appends to the local CSV. Use a single
writer per destination and verify source/symbol before invoking it. It is not
an authenticated downloader. The existing owner-only application is untouched.
The worker keeps earlier qualified candidates frozen, checks cumulative new bars,
and records a first 30-trade forward assessment as rejected or candidate for
manual review. No automatic champion promotion. Retraining is throttled by
retrain_bars (default 288). This is exploratory, not statistically independent
across multiple cohorts. External closed paper outcomes can be imported via
--import-paper and inspected with --paper-status CANDIDATE_ID; these are
operator-supplied net R and slippage R and do not automatically halt the older
scan CLI. Future work: enforce persistent halt across every advisory path,
validate contract conversions and integrate authenticated data acquisition.

## Adaptive policy and local dashboard (development)
The v2 lineage records every accepted dataset checkpoint, including cycles where
retraining is deferred. Historical revisions are refused. Forward evidence is
locked on the first 30 resolved trades. Research-family budgets adapt only from
completed nonoverlapping forward observations recorded before the current holdout.
A rotating exploration family prevents permanent exclusion. Rolling holdouts are
exploratory, not independent confirmation. Paper drift creates a persistent
candidate suspension in the worker; the legacy standalone scan is research only.
Run the local read-only dashboard using:
```
python -m quorum.dashboard --db quorum.sqlite3
```
It binds only to loopback and shows database counts and last recorded cycles, not
live worker heartbeats. No remote access, operational promotion, or order routing.

## Opt-in provider adapters (unverified live connectivity)
The worker supports intraday Kraken spot crypto and Twelve Data forex requests
with explicit symbol mappings, bounded network retries, no redirects, source-
specific dataset paths and closed-candle filtering. For example a BTCUSD
manifest entry may use provider/source "kraken_spot", timeframe_s 300, profile
"crypto", csv "research-data/kraken_spot/BTCUSD-300.csv", utc_offset 0 and explicit
venue cost assumptions. Twelve Data requires QUORUM_TWELVEDATA_API_KEY set only
in the local environment and an appropriate plan/owner-approved request budget.
Use provider/source "twelve_data_forex" and the same path pattern. Neither adapter
has been tested against the live endpoint in this development environment.
Kraken returns at most 720 recent bars including one open candle; longer historical
research still needs exports or accumulated data. Twelve Data requests are capped
at 5,000 rows; daily/weekly timezone handling is intentionally not implemented.
See https://docs.kraken.com/api-reference/market-data/get-ohlc-data and
https://support.twelvedata.com/en/articles/5745849-timezones.

## Native read-only provider setup
Optional extras: pip install -e ".[deriv]" or on Windows pip install -e ".[mt5]".
Deriv public history uses the documented unauthenticated Options WebSocket,
explicit provider_symbol, UTC and isolated source-specific files. MT5 requires
an already logged-in DEMO terminal, explicit absolute terminal_path, exact
expected_company and expected_server and provider_symbol. It never logs in or
sends orders. Read-only profit calculations cross-check the reported loss tick
value in account currency. The resulting observations are stored separately.
The monetary sizing helper in instruments.py is paper-only and requires fresh
terminal-confirmed values plus explicitly supplied fees and adverse price buffer.
It is not yet connected to legacy scan decisions. Actual terminal verification
must be performed locally; do not commit terminal settings or account data.

## Independent virtual paper accounts and research comparisons
Frozen candidates now receive independent virtual quote-unit accounts with
next-open fills, conservative stop/target ordering, modeled costs, realized
equity, open positions, durable trade rows and drift/drawdown suspension.
These are not broker lots or external paper fills and are not portfolio results.
The research champion is an observational baseline, not an operational strategy.
A challenger can qualify for manual review only after both candidates are frozen
and forward-qualified, on the same subsequent 1,000-bar interval with at least
20 completed trades each. No automatic operational promotion. These thresholds
are initial research policy, not a statistically validated guarantee.

## Persistent scheduler
Run `python -m quorum.scheduler quorum.local.json --db quorum.sqlite3`.
It persists due times, retry backoff and job heartbeat in a separate control DB;
uses a single subprocess at a time and a shared OS writer lock; terminates jobs
on timeout. Use --pause/--resume to change scheduling (pause does not interrupt
a running job) or --once for a single pass. Do not run multiple direct data writers.
The local dashboard now has all 15 named page routes with read-only evidence tables.
Charts, editable configuration, full portfolio aggregation, and remote authentication
remain incomplete. Heartbeats represent recent observations only.

The public-data workflow downloads public data into temporary storage and runs
a chronological replay. It is not a real prospective test and uses hypothetical
costs. Local use: python -m quorum.public_verify kraken_spot (or deriv_public).
Optional monetary_paper manifest fields: currency, risk_fraction,
adverse_price_buffer, fees_per_lot, remaining_budget. Estimates are persisted only
for available MT5 terminal-confirmed proposals; never execution-authorized.

V3 learning lineages intentionally exclude pre-freeze historical backfill from
forward evidence and virtual paper accounts. Prior research is retained but not
used in this lineage. External paper JSON rows now require opened and closed
UTC epoch seconds (opened strictly after candidate creation and dataset cutoff).
Back up each local DB separately: python -m quorum.backup quorum.sqlite3 research-data/backup.sqlite3
The destination must not exist and the parent directory must already exist.

Adaptive search now freezes a full-grid control when the search budget actually
changes. Both arms must use the same future 1,000-bar window. Outcomes are
persisted, descriptive only, and require at least 20 closed trades in each arm.
Virtual accounts are isolated; daily loss, marked drawdown and loss-streak gates
apply; a suspended candidate cannot enter new positions but existing positions
continue protective exit simulation.
