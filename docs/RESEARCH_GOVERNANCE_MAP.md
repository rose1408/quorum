# Research governance map (Batch 6 audit, 2026-12-28)

Engines audited: V8 / V9-V11 / V12 research code, VTA paper tests, rule runner, discovery, Evolution Lab (pine_lab, lab_runner, research_ledger).

| Control | Where enforced | State |
|---|---|---|
| Artifact identity | `evolution.register_strategy` (sha256 of full manifest: source text included) | Textual identity only: any comment or rename gave a new identity |
| Semantic identity | `quorum/identity.py` (new): comments, spacing, line numbers and variable names ignored; market, provider and timeframe included | Added as a primitive with tests. NOT yet wired into upload acceptance: wiring changes what is accepted, so it needs approval |
| Holdout reuse | `research_ledger.consume_holdout`: per lineage root, same symbol/provider/timeframe, overlapping range refused | Enforced, append-only. Lineage is by root artifact, so a re-upload with a different hash is a new root (the gap `identity.py` is for) |
| Rejection history | `rl_rejections` append-only, per artifact | Not shared across lineages or engines |
| Promotion gates | `research_ledger.advance` (trades >= 20, positive net and stress net, freeze before observation, human review flag) | Single gate for the Lab. VTA paper tests (`quorum_vta_*`) have no path to it: `tests/test_vta_isolation.py` |
| Multiple testing | Not controlled across engines or uploads | Open limitation: no shared trial counter; stated, not hidden |
| Provider / timeframe identity | holdout and dataset checks require equal triple | Enforced in the Lab; VTA tests are pinned to one feed each |
| Conflicting verdicts across engines | No shared verdict store | Open limitation |

No new engine and no change to any active strategy semantics. Follow-up needing approval: wire `semantic_fingerprint` into `h_validate_upload` to refuse or link duplicates, and add a cross-lineage rejection lookup.
