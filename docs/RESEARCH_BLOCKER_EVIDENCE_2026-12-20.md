# Online research blocker evidence, 2026-12-20 (production D1, read-only; about 07:25 UTC / 15:25 Manila)

## Step Index
- Spent holdout (DERIV_PUBLIC M5): one, ending 2026-12-09 09:00 UTC (17:00 Manila). Original family step-discovery-v1: all 60 candidates have ledger states, so FAMILY_EXHAUSTED is correct and unchanged.
- Fresh bars after the spent holdout: DERIV_PUBLIC 3,147 (3,097 after the 50-bar embargo), contiguous, quality verdict QUALIFIED, 0 defects. DERIV_CTRADER_DEMO 3,098 (3,048), 2 unexplained gaps (49 bars, Dec 12 17:55-23:30 UTC and a 41-bar one), verdict QUALIFIED_TAIL_ONLY, 2,100 qualified bars.
- Earliest opportunity: the first runner tick after step-regime-v1 (PR #91) is on main. Both collectors ONLINE; last bar 2026-12-20 ~07:15 UTC.

## Biquote streams (latest quality reports)
| stream | qualified | unresolved defects |
|---|---|---|
| XAUUSD M5 | 404 | 4: 1 unexplained (Sun 2026-11-29 23:00 UTC), 3 provider-has-no-data (Dec 1, Dec 6, Dec 17) |
| XAUUSD M15 | 919 | 3: 2 unexplained (Nov 26, Nov 29 23:00 UTC), 1 provider-has-no-data (Dec 6) |
| US30 M5 | 403 | 6: 1 unexplained (Nov 29), 5 provider-has-no-data |
| BTCUSD M5 | 807 | 4 provider-has-no-data (Dec 6, Dec 13 x2, Dec 17) |
Provider-has-no-data cannot be recovered from the same feed. Recovery needs a separate authorized source, kept separate by provider; none is available internally. No candles are fabricated and no gate changes.
DATA_REVISION_CONFLICT is NOT resolved: the collector still reports it for XAUUSD M15 and BTCUSD M5 (BIQUOTE_AGGREGATE); originals are preserved.

## Health false alarms
- V12_STALE_HISTORY on XAUUSD M5/M15 and US30 M5 came from a strict 15-minute rule that ignored the Friday close; now measured from the next calendar-expected bar for feeds with an evidence-backed calendar (XAUUSD/US30 Biquote only). Other feeds keep the strict rule. Holidays are not modelled and still alert.
- worker-news-collector FAILED_HTTP_429 is the Worker's standby fallback (last heartbeat Dec 17); github-news-collector is ONLINE. A failing standby is no longer reported while the primary is healthy.

## Dec 19 measurement
Runner reads 606,354 versus 1.0-1.03M on Dec 14-18; Dec 19 was a Saturday, so no saving is claimed.
