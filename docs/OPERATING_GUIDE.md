# Operating guide

Quorum is advisory and paper-only. It never places orders.

## What runs by itself
Collectors (cloud + GitHub), the research runner on a schedule, the Worker (dashboard, APIs, MTF paper tests on a cron). No manual step is needed day to day.

## Health states (daily report, "Overall:")
HEALTHY; WAITING_FOR_DATA (feeds still building clean history); TEMPORARILY_DEGRADED (a provider cooldown or heavy D1 reads; recovers alone); EXTERNALLY_BLOCKED (waiting on a provider or on you); OWNER_ATTENTION (a stale/stopped runner or collector, or unreadable data). A stale or failed component is never reported as healthy.

## Automatic recovery (tested; see FAILURE_INJECTION_MATRIX.md)
Provider 429/outage -> cooldown and backoff; D1 quota -> reads are budgeted and degrade; restart -> leases expire and jobs resume; interrupted research never takes a second look at a spent holdout; duplicate runs cannot duplicate or reopen paper trades.

## Rules you can rely on
Original uploads are immutable; a challenger is a new artifact with lineage; a renamed duplicate shares the original's lineage, rejections and holdout use; no strategy semantic change is activated without evidence, comparison and your approval (docs/SEMANTIC_CHANGE_REGISTER.md).

## Maintenance (see MAINTENANCE_CHECKLIST.md)
