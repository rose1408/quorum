# Quorum AI architecture map (2026-12-23)

One map of what actually runs, what is historical, and what must not be duplicated. Status words follow `docs/COMPLETION_LEDGER.md`. Evidence: source paths in this repository and read-only production D1 observations on 2026-12-23 (worker heartbeats, table row counts). No component here places orders; trading is disabled everywhere.

## Runtime layers

| Layer | Where it runs | Source | Live evidence (2026-12-23) |
|---|---|---|---|
| Worker (dashboard, APIs, cron) | Cloudflare Worker `quorum-ai`, D1 `RESEARCH_DB` | `cloud/worker.mjs` plus inlined `rules`, `stepq`, `us30`, `rule-runner`, `vta*`, `news-core`, `advisory`, `home`, `lab`, `app`; `cloud/dist/worker.single.mjs` is the generated single-file build; production also loads `ctrader.mjs`, `research-v12.mjs`, `v12-acceptance.mjs` | `cloud-market-collector` heartbeat current |
| Lab runner (research jobs, qualification, alerts, outbox) | GitHub Actions `lab-runner.yml` (cron `23,53 * * * *`), D1 over HTTP | `quorum/lab_runner.py`, `lab_jobs.py`, `lab_outbox.py`, `daily_report.py`, `notify_email.py` | `lab-runner` RUNNING; jobs DONE |
| Collectors | GitHub Actions `deriv-collector.yml` (`17 */4 * * *`, loop), `news-collector.yml` (every 15 min); Worker cron collector | `cloud/collector/*.mjs`, `cloud/worker.mjs` collectors | github-deriv ONLINE, github-news ONLINE |
| Local engines (optional, owner computer) | Windows | `quorum/local_research.py`, `scan.py` | not required; on hold |

## Research lineages (what each is for, and whether it is live)

| Lineage | Purpose | Tables | Scheduler | Status |
|---|---|---|---|---|
| V8 research and discovery cycles | Step Index and offline research turns, shadow accounts, discovery events | `quorum_v8_jobs` (277), `quorum_cloud_trials`, `quorum_shadow_*`, `quorum_discovery_events` | Worker `scheduled` (`researchCycle`, `discoveryCycle`, `shadowCycle`) | LIVE |
| V9 to V11 | Earlier schema generations (`v9`, `v91`, `v10`, `v11`) | fold into the V8/V12 tables above | none of their own | HISTORICAL: schemas retained, no separate scheduler |
| V12 supervisors | Variant research with contiguous-history requirement | `quorum_v12_jobs` (95), `quorum_v12_history`, `quorum_v12_repairs` | Worker `v12Supervisor` | LIVE for the four active instruments; supervisors for DE30, USTEC and Deriv XAUUSD are parked (stale heartbeats by design) |
| Runner discovery (step, SMC, regime families) | Candidate generation with train/holdout/stress/neighbour gates | `rl_*`, `evolution_*` (255 artifacts) | runner `DISCOVERY_ROUND`, `RESEARCH_ROUND` | LIVE |
| Strategy Evolution Lab | Owner strategy upload, baseline, bounded challengers | `lab_strategies` (2 uploads), `lab_uploads`, `lab_files`, `evolution_*` | runner jobs | LIVE; no promoted challenger |
| Rule runner | Fixed rule sets evaluated on closed candles (signals only) | `quorum_rule_state` (6), `quorum_rule_signals` | Worker `evaluateRules` | LIVE, advisory |
| VTA / MTF paper tests | Live-only paper tests of owner rule sets | `quorum_vta_state` (7), `quorum_vta_signals`, `quorum_vta_trades` | Worker `evaluateVta` | LIVE, paper only |
| Prospective paper watch | Post-freeze observation of a frozen candidate | `pp_watch` (0), `pp_trades` | runner `PAPER_STEP` | READY, no candidate has qualified |

## Shared governors (single sources of truth)

- **Qualification**: `quorum/data_qualification.py`, `lab_quality_reports`. Every engine reads the same verdicts.
- **Holdouts and rejections**: `rl_holdouts` (append-only, 2 spent), `rl_rejections`, `rl_experiments`; family cap and exhaustion in the discovery modules. No engine writes a holdout outside this ledger.
- **D1 budget**: `quorum_read_budget` by source, `readBudgetLevel` (NORMAL, CONSTRAINED, CRITICAL) with shedding order in the Worker; runner daily row budget in `lab_jobs`.
- **Notifications**: only `lab_outbox` (`quorum/lab_outbox.py`). Owner policy: the owner is notified only for DEMO_REVIEW_ELIGIBLE (needs verified execution evidence and a complete manual demo package) and CRITICAL_RESEARCH_BLOCKER; research-gate passes without prospective evidence stay in `rl_alerts` and the daily report.
- **Read diagnostics**: `quorum_query_profile` holds statement categories (`CAT|...`) and, since this release, route and caller-class rows (`ROUTE|route|caller`).

## Known overlaps and decisions

1. V8, V12 and the runner families search overlapping ideas on shared data. Each keeps its own counters. Decision: preserve them (separate lineages, separate tables); the shared holdout ledger prevents any holdout reuse, and the runner applies the Sidak penalty per lineage. No lineage may bypass `rl_holdouts`.
2. Disabled providers and instruments (DE30, USTEC, Kraken pairs, Deriv XAUUSD/US30) remain as parked rows for evidence; they are not removed.
3. The dead `stale=true` branch in the Worker scheduler (Step Index turn) is always true; it is left unchanged in this release because removing it changes no behaviour and the file is production code; recorded for a later cleanup.
4. `worker-news-collector` shows FAILED_HTTP_429 since 2026-12-17; superseded by `github-news-collector`. Display only.
