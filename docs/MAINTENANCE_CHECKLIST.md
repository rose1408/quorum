# Maintenance checklist

Weekly: read the daily reports for OWNER_ATTENTION; confirm the runner heartbeat; skim rejections.
Monthly: confirm scheduled workflows are still enabled (GitHub disables scheduled workflows in a public repository after 60 days of no repository activity; see the inactivity runbook in the private repo); review `docs/PROVIDER_CALENDARS.md` for upcoming holidays and add provider-confirmed evidence rows beforehand (never guessed ones).
Before every holiday window: obtain the provider's own closure/reopen times; record them as PRIMARY or OWNER_CONFIRMED evidence with a source. Without evidence the gap stays UNEXPLAINED_MISSING and the qualified tail restarts (by design).
Every release: run the full Python and JavaScript suites on the exact commit, real workerd validation, leak audit, rollback rehearsal; record the commit.
Never: reset family counters, reuse a spent holdout, relax a gate or threshold, mix providers, insert unverified evidence.
