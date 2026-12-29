# Research governance map (Batch 6 audit, 2026-12-28)

Engines audited: V8 / V9-V11 / V12 research code, VTA paper tests, rule runner, discovery, Evolution Lab (pine_lab, lab_runner, research_ledger).

| Control | Where enforced | State |
|---|---|---|
| Artifact identity | `evolution.register_strategy` (sha256 of full manifest: source text included) | Textual identity only: any comment or rename gave a new identity |
| Semantic identity | `quorum/identity.py` `sfp-1`: comments, spacing, line numbers and variable names ignored (builtin series names never renamed); market, provider, timeframe and settings (execution assumptions, risk, parameters) included | WIRED (owner-approved 2026-12-28) into `pine_lab.research_round` via `ResearchLedger.register_identity` (append-only `rl_identity`, atomic single-statement link). A match is flagged SEMANTIC_MATCH and shares lineage; nothing is rejected, merged or deleted; unsupported scripts keep exact identity only |
| Holdout reuse | `research_ledger.consume_holdout`: per lineage root, same symbol/provider/timeframe, overlapping range refused | Enforced, append-only. Lineage is by root artifact, so a re-upload with a different hash is a new root (the gap `identity.py` is for) |
| Rejection history | `rl_rejections` append-only, per artifact | Not shared across lineages or engines |
| Promotion gates | `research_ledger.advance` (trades >= 20, positive net and stress net, freeze before observation, human review flag) | Single gate for the Lab. VTA paper tests (`quorum_vta_*`) have no path to it: `tests/test_vta_isolation.py` |
| Multiple testing | `ResearchLedger.lineage_accounting`: distinct hypotheses, experiments, rejections and holdouts per lineage, reported with every round | Accounting in place for the Lab; engines V8, V9-V11, V12, rule runner and discovery do not use the ledger (see below) |
| Provider / timeframe identity | holdout and dataset checks require equal triple | Enforced in the Lab; VTA tests are pinned to one feed each |
| Conflicting verdicts across engines | No shared verdict store | Open limitation |

No new engine and no change to any active strategy semantics. Follow-up needing approval: wire `semantic_fingerprint` into `h_validate_upload` to refuse or link duplicates, and add a cross-lineage rejection lookup.

## Cross-engine status (honest limits)
- The Evolution Lab path (all uploaded or imported strategies) is covered end to end: identity, lineage, holdout, rejection history, accounting, one promotion gate.
- V8, V9-V11, V12, the rule runner and discovery keep their own evidence tables and their own family counters (not reset, not merged: merging would rewrite history). They cannot feed the Lab's promotion gate: a candidate only reaches REVIEW_ELIGIBLE through `ResearchLedger.advance`, which needs the full chain. Moving a hypothesis from one of those engines into the Lab means uploading it, which registers its fingerprint; its earlier results in the other engine are not visible to the Lab. Closing that gap needs a shared registry written by each engine: a change to those engines, held for owner approval rather than assumed.
- VTA/MTF paper tests are exploratory, isolated, and structurally unable to promote (`tests/test_vta_isolation.py`).
- Fingerprint limits: equivalent rewrites (reordered operands, algebraic identities) are not detected; a collision is flagged, not rejected.

## Shared hypothesis registry (enforced; added 2026-12-28)

Tables (additive, append-only, same D1 as the Worker): `rl_identity` (artifact to lineage root, fingerprint version `sfp-1`/`spec-1`, relation
NEW / SEMANTIC_MATCH / EXACT_ONLY, engine), `rl_reservations` (atomic holdout reservations; denied rows stay as audit) and `rl_exp_claims`
(atomic experiment claims: CLAIM / DONE / ABORT). SQL: `cloud/governance-schema.sql` (identical to the Python schema, tested).

| Decision point | Enforcement | On registry failure |
|---|---|---|
| Register an experiment (Lab `research_round`) | one winner per (lineage, kind, dataset, params): `HYPOTHESIS_ALREADY_INVESTIGATED` / `INVESTIGATION_IN_PROGRESS`; abandoned claims expire after 1 h | refused, no work started |
| Access a holdout (Lab, Discovery) | existing clash check, then earliest overlapping reservation per lineage and market wins; an overlapping holdout of an identity-less legacy record from another root denies as `HISTORICAL_LINEAGE_UNCERTAIN` | denied (fail closed) |
| Promote (STRESS_TESTED and later; V8 / V12 shadow starts) | registered, not corrupt, no lineage rejection | denied; Worker mode `UNMIGRATED` (tables absent) allows and says so |
| Multiple-testing accounting (Discovery) | Sidak look count = max(discovery count, shared cross-engine holdout looks), pooled by instrument + provider only | discovery returns `GOVERNANCE_UNAVAILABLE` |
| Rule runner, VTA | static specs registered once per UTC day (`registerStatic`); VTA stays exploratory, never promotable | registration is best-effort; collection unaffected |

Limits (documented, not hidden): a match is a normalized structural match, not proof of equivalence; Pine versus JSON-spec equivalence and algebraic
rewrites are not detected; Sidak pooling is conservative for overlapping hypotheses and p-values are approximate; the Lab's holdout gate still uses its
fixed margins and only reports the look count (enforcing the correction would change that gate and needs owner approval). Existing records are never
rewritten; legacy records without identity stay `LEGACY_UNREGISTERED` and block fresh holdout allocation where lineage is uncertain.
Migration checkpoint: creating the three tables in production is a production migration and needs separate owner approval.
