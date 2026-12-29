# Market data audit (Batch 3), read-only production observation 2026-12-28 ~11:00 UTC

Source: SELECT-only queries of `quorum_workers`, `quorum_markets`, `lab_quality_reports` (about 3,000 rows read). Nothing was written. These are observations, not fixes.

## Enabled collection (quorum_markets)
XAUUSD BIQUOTE_AGGREGATE M5+M15, US30 BIQUOTE_AGGREGATE M5, BTCUSD BIQUOTE_AGGREGATE M5, STEP_INDEX DERIV_PUBLIC M5 and DERIV_CTRADER_DEMO M5. Disabled: USTEC, DE30 (retired, as required), XAUUSD/US30 DERIV_PUBLIC, Kraken spot pairs (kept separate from CFD feeds). Feeds are not combined.

## Collectors and workers (heartbeat age at observation)
| Worker | Status | Age | Reading |
|---|---|---|---|
| cloud-market-collector | ONLINE | 5 s | healthy (earlier PROVIDER_COOLDOWN was transient) |
| github-deriv-collector | ONLINE | 2 min | healthy |
| github-news-collector | ONLINE | 12 min | healthy |
| worker-news-collector | FAILED_HTTP_429 | 4.4 days | standby copy, covered by the GitHub primary (daily report already treats it so) |
| lab-runner | RUNNING | 8 min | healthy |
| cloud-history-backfill | HISTORY_TARGET_REACHED | 27 min | complete for its target |
| research USTEC/DE30 | OFFLINE_AWAITING_CLOSED_DATA, 24 days old | | retired markets; stale records are history, not outages |

## Latest data qualification (lab_quality_reports)
| Dataset | Verdict | Reason |
|---|---|---|
| STEP_INDEX DERIV_PUBLIC M5, M15 | QUALIFIED | all gaps explained |
| STEP_INDEX DERIV_CTRADER_DEMO M5 | NOT_QUALIFIED | unresolved defects and tail too short |
| BTCUSD BIQUOTE M5, M15 | QUALIFIED_TAIL_ONLY | defects before the qualified start |
| XAUUSD BIQUOTE M5, M15 | NOT_QUALIFIED | unresolved defects and tail too short |
| US30 BIQUOTE M5, M15 | NOT_QUALIFIED | unresolved defects and tail too short |

Change since 2026-12-23: Gold M5/M15 moved from QUALIFIED_TAIL_ONLY to NOT_QUALIFIED. Cause is not established by this audit (new unresolved gaps are the stated reason); the V12 workers for Gold and US30 are in `AWAITING_CONTIGUOUS_HISTORY` / `SHADOW_GAP_SUSPENDED`, consistent with that. No candles were created or repaired.

## Consequences for the six paper tests
They read `quorum_candles` directly and do not depend on the qualification verdict. Gaps while a trade is open are now flagged (`MISSING_CANDLES_WHILE_OPEN`, PR #113) so results resting on missing data cannot qualify for promotion. They are exploratory either way.

## Not verified here (needs data or owner input)
Instrument tick size/contract size for Premium Fusion gold, session calendars and DST for US30 (code tests exist: `tests/test_market_calendar`, `cloud/*calendar*`), daily-close holiday behaviour of the stretch fade (characterised in PR #113), BTC continuous coverage, Step Index native execution metadata. Provider limits: BiQuote gaps and revisions; Deriv exports unprocessed pending authorisation; Exness data restricted.
## Internally fixable next
Investigate why Gold/US30 gaps became unresolved (look at `quorum_candles` gap classes per day via the existing quality report `classes`); do not repair across providers.
