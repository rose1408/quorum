# Maintenance checklist

Weekly: read the daily reports for OWNER_ATTENTION; confirm the runner heartbeat; skim rejections.
Monthly: confirm scheduled workflows are still enabled (GitHub disables scheduled workflows in a public repository after 60 days of no repository activity; see the inactivity runbook in the private repo); review `docs/PROVIDER_CALENDARS.md` for upcoming holidays and add provider-confirmed evidence rows beforehand (never guessed ones).
Before every holiday window: obtain the provider's own closure/reopen times; record them as PRIMARY or OWNER_CONFIRMED evidence with a source. Without evidence the gap stays UNEXPLAINED_MISSING and the qualified tail restarts (by design).
Every release: run the full Python and JavaScript suites on the exact commit, real workerd validation, leak audit, rollback rehearsal; record the commit.
Never: reset family counters, reuse a spent holdout, relax a gate or threshold, mix providers, insert unverified evidence.

## Added with final-1
- Weekly: Actions billing page (allowance, usage, $0 spending limit still set); runner run table (stop reasons, oldest pending job).
- Each release: re-verify pinned action SHAs; confirm bundle SHA-256 and manifest pin; run full Python and JS suites and the leak scan; keep the previous Worker version id as the rollback target.
- Never: apply the calendar SQL, release the Gold holdout, or change a frozen strategy without separate owner approval.


## Merge readiness: production side-effect assessment (added 2026-12-29)
Before any merge touching `quorum/`, `cloud/`, `.github/workflows/` or a schema: run `python3 tools/runner_init_delta.py <main> <PR head>` and record the result in the PR (see `docs/PRODUCTION_SIDE_EFFECT_ASSESSMENT.md`). A change that the research runner would apply to production at its next start is a production change even though no deployment step exists.
