# Proprietary source removal: approval package (NOT executed)

Purpose: let the owner decide. Nothing is removed, no history is rewritten, no PR is opened for this.

## Preconditions (all must hold first)
1. Gate G2 passed, production runs final-1 and a full healthy UTC day has been observed (this is Gate G6, separate from deployment).
2. The private package verifies at runtime (release gate PASS, runner exit 3 path tested, private package present).
3. The private Worker/runner path is proven; rollback target retained.
Removing the public copies earlier would make the public Worker fail closed with `PRIVATE_MODULE_MISSING`.

## Scope (from the leak audit of the release tree)
Public strategy logic: `quorum/agents/ported.py`, `quorum/agents/scheduled.py`, `cloud/rules.mjs`, `cloud/stepq.mjs`, `cloud/us30.mjs`, `cloud/xau-v105-rules.mjs`, two Pine fixtures under `tests/fixtures/`, the tracked bundle `cloud/dist/worker.single.mjs` (generated), and Pine text inlined in `cloud/strategies.mjs`.
Restricted-derived text: verdict sentences in `cloud/strategies.mjs` and `research/offline-study-2026-12/`. These are deleted, never moved (restricted data must not enter the private repository).

## Method
`tools/make_public_removal.sh` (private repository) produces a reviewed patch; neutral stubs replace each module; `tools/stub_inert_check.mjs` proves the stubs are inert. Apply through a normal reviewed PR; the bundle is rebuilt and CI must pass. No force-push, no history rewrite (earlier commits stay visible; owner decides separately whether that matters).

## Risks
- History keeps the old files; removal does not retroactively protect them.
- The tracked bundle must be rebuilt from stubs, so the Worker built from the public tree alone becomes non-functional by design.
- Tests that depend on the fixtures need the stubs or private package present.

## Rollback
Revert the removal PR; the private package is unaffected.

## Decision requested later (not now)
Approve or decline removal after the preconditions are met.
