# Proprietary asset separation: inventory, dependency map and plan (2026-12-18)

Status: **plan only.** Nothing was moved, deleted, republished or rewritten, repository visibility is unchanged, and no history was touched. Each step below needs the owner's separate approval.

## 1. Inventory (tracked in the public repository)
| Asset | Class | What it exposes |
|---|---|---|
| `cloud/strategies.mjs` (14 KB) | Proprietary logic + derived results | Full Pine text of the two US30 owner rules and rule descriptions; an evidence sentence derived from restricted MT5 history ("+0.36% per trade ... 8 years", t and p values) |
| `quorum/agents/ported.py` (22 KB) | Proprietary logic | Python port of Premium Fusion v1.05 and Step Q rules with parameters |
| `cloud/rules.mjs`, `cloud/xau-v105-rules.mjs`, `cloud/stepq.mjs` | Proprietary logic | JavaScript ports of the same rules |
| `cloud/us30.mjs`, `quorum/agents/scheduled.py` | Proprietary logic | US30 Monday-dip and all-day-long clock rules |
| `tests/fixtures/us30_*.pine` | Proprietary logic | The owner's two US30 rules as Pine |
| `research/offline-study-2026-12/` (23 tracked files) | Derived results + analysis scripts | Study scripts, market profiles, result summaries derived from restricted MT5 files (no candle series; data folder is gitignored and its copies are now deleted from the workspace) |
| `cloud/fixtures/*.json`, `fusion_real*` etc. | Synthetic (safe) | Seeded synthetic candles, labelled SYNTHETIC |
| `docs/PREMIUM_FUSION_*.md`, `docs/OWNER_*` | Audit metadata | Procedures and owner evidence summaries; review for restricted derived figures before any change |
| Everything else (runner, qualification, gates, ledger, collectors, dashboard, local engine, tests) | Generic infrastructure | Safe to remain public |

## 2. Dependency map (who needs what)
- `quorum/agents/ported.py` is imported by `lab_runner`, `step_discovery`, `step_execution`, `providers`, `lab_files`, `ctrader_*` and the agents package: the runner and discovery use it as the baseline rule set and the cTrader parity code uses it for Step Q.
- `quorum/agents/scheduled.py` is imported by `lab_runner`, `data`, `newsgen`, `families`, `risk_manager` and `agents/__init__`.
- `cloud/rules.mjs` is imported by `rule-runner.mjs` and `stepq.mjs`; `stepq.mjs` and `us30.mjs` by `rule-runner.mjs`; `rule-runner.mjs` is called by the Worker's scheduled run and inlined into `dist/worker.single.mjs` by `build-single.mjs`. `cloud/xau-v105-rules.mjs` has no importer (candidate for removal after confirming).
- `cloud/strategies.mjs` is imported by `worker.mjs`, `build-single.mjs` and `home.test.mjs`; it feeds the owner dashboard `/api/home` and `/api/strategy/*`, both owner-authenticated, but the file itself is public.
- CI: the six required checks run the whole Python and JavaScript suites, which import all of the above; parity tests compare the JavaScript ports with the Python ports using the synthetic fixtures.

## 3. Minimal separation, in order (each step keeps CI and deployments working)
1. **Quick win, no behaviour change:** replace the evidence sentence and the Pine text in `cloud/strategies.mjs` with a short description and a pointer ("Pine text is stored privately"), keep the ids the dashboard and tests use, and serve the Pine from D1 (`lab_strategies`, already owner-authenticated) instead of from code. Tests that assert Pine text would be rewritten against stored text or a synthetic stand-in.
2. **Move the strategy ports out of the public tree without breaking imports:** keep module names but load the proprietary rule modules from a private package installed at run time (private repository, `pip install` by the runner with a deploy key, and a build-time copy for the Worker bundle). The public repository keeps a stub with the same interface that returns a clearly labelled neutral rule, so every one of the six checks still runs on synthetic fixtures. This is the largest step and needs its own PR and a deploy check.
3. **`research/offline-study-2026-12/`:** move to the private repository as is. Nothing imports it.
4. **History:** the previous versions stay readable in Git history and in forks/caches until history is rewritten or the repository is made private. That is a separate decision with its own risk (force-push, branch protection, open PRs).
5. **Alternative that avoids the above:** make the repository private later. On GitHub Free this affects Actions minutes and branch-protection enforcement (previously assessed), so it is a cost decision, not a code one.

## 4. Risks to check before step 1 or 2
Worker bundle (`dist/worker.single.mjs`) is generated from these files and is tracked, so it must be regenerated in the same PR. The collectors and the research runner pull code from `main`; a broken stub would stop them, so the stub must pass the existing parity tests first. D1 holds the owner's real strategy text already; access to it is through `/api/lab/*`, which requires the owner's Cloudflare Access login (code-reviewed; live check not possible from this session because its network allowlist blocks the Worker host).
