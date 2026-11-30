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
