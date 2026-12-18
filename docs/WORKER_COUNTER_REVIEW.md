# Worker read-category counters: review of attribution quality (2026-12-18)

What the counters are: per-isolate in-memory tallies keyed `source|operation:table[:shape]`, written to `quorum_query_profile` as `CAT|source|category` rows (upsert, additive). They are best-effort diagnostics, not an exact ledger. The authoritative totals remain `quorum_read_budget`.

| Question | Finding |
|---|---|
| Concurrent Worker instances | Each isolate keeps its own tally and writes additive upserts (`calls=calls+excluded.calls`), so several instances sum correctly. A tally is cleared before it is written, so one isolate does not write the same counts twice. |
| Instance eviction | Counts not yet written when an isolate is evicted are lost. Loss is bounded by one flush interval per isolate and always an undercount. |
| Flush timing | A new isolate's first flush is immediate (its clock starts at zero), then at most hourly. Observed scheduled flushes arrive about every 10 to 15 minutes because isolates are short-lived, not hourly. This is intended: it limits loss. |
| Lost increments | (1) Only the top 10 categories by rows are written per flush; the rest of that interval is dropped. (2) The in-memory map keeps at most 60 categories and prunes the smallest. (3) If the write fails, the tally is already cleared and is not retried. (4) Queries made on the unwrapped database object are not counted. All are undercounts. |
| Bounded writes | At most 10 upserts per flush, and rows are keyed by (day, signature), so stored rows stay below about 60 a day regardless of traffic. The number of writes per day depends on isolate churn: observed about one flush per 10 to 15 minutes, so on the order of 1,000 to 1,500 writes a day; the earlier estimate of 240 was too low. Well inside D1 limits but not negligible next to about 2,000 scheduled writes a day. |
| Attribution | The `http` or `scheduled` tag is set where the database is wrapped, so each statement is attributed to the entry point that issued it. A request that only reads through the unwrapped object is missing. The category is derived from the SQL text pattern only; shapes for `quorum_candles` are heuristic (`other` catches the rest). |
| Privacy | Only the category string, call count, row count and a timestamp are stored. Test coverage shows a parameter value (a symbol) never reaches the stored rows. SQL text is reduced to operation, table and a shape label; no literals. |
| Latency | The hourly flush runs on the request path (one batch of at most 10 statements). It could use `ctx.waitUntil`; not changed here. |

Conclusion: HTTP category data is partial and best-effort. Do not read it as exact HTTP attribution, and do not compare it with `worker-http` totals as if they must match; use it only to rank the dominant query categories.
