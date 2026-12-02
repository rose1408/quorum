# Quorum engineering instructions

- Work on Quorum only. It is independent of Premium Fusion AI.
- Preserve main until verified changes are reviewed; use the existing development branch and draft PR.
- Advisory research and paper trading only; no real-order routing, automatic operational promotion, or changes to safety permissions.
- Prefer Python standard library, local data and SQLite; no paid services without owner approval.
- Inspect existing code, keep evidence reproducible, avoid lookahead, validate costs and instrument metadata, and fail closed on unknown risk.
- Never commit credentials, private datasets, account identifiers or SQLite files.
- Run unit tests and system evaluations; report actual outcomes and blockers. Do not weaken valid tests to make CI green.
- Maintain docs/PROJECT_STATUS.md and docs/PROJECT_CONTINUATION_HANDOFF.md.
- Do not merge, deploy, select a license or perform destructive operations without owner authorization.
