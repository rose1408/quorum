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

## 5. Architectural direction (approved in principle 2026-12-18; PROPOSED only, nothing implemented, no migration approved)
Requirements the implementation must meet, each with a test before any file moves:
1. **Fail closed.** If the private strategy package is missing, unreadable, of the wrong version or fails its checksum, the runner, discovery and Worker refuse to start any strategy work that needs it and record `PRIVATE_MODULE_MISSING`. They never fall back to a stub.
2. **Stubs cannot become production strategies.** Public stubs carry a fixed marker (`NEUTRAL_STUB`) and produce no trade signals. Registration, the runner, the Worker rule loader and the report writer reject any strategy carrying the marker unless the run is explicitly a test fixture run. A test fails if a stub reaches the production registry.
3. **Equivalent tests for the real implementations.** The private repository holds parity tests (Python against JavaScript) and the existing behaviour tests, run on synthetic fixtures in the private repository's own checks. The public repository's six checks keep testing interfaces and gates against stubs. A release step must show both suites green on the same commit pair.
4. **Credentials unreachable from untrusted pull requests.** The deploy key lives only as a secret scoped to a protected environment of workflows that run on `main` or on the owner's manual trigger. Workflows triggered by pull requests (including forks and Dependabot) get no secret and run on stubs only. No `pull_request_target` checkout of pull request code with secrets.
5. **Private Worker bundles never enter the public repository.** The public repository's tracked `cloud/dist/worker.single.mjs` is built from stubs only and is not deployed to production. The production bundle is built privately, never committed publicly, and its SHA-256 is recorded in the ledger.
6. **No transfer of restricted data.** Restricted historical data and results derived from it stay on the owner's computer. The private repository holds code only, not data and not derived result files, unless the owner gives written permission for that content and that service.

Required changes to the sequence in section 3: the public tracked bundle becomes stub-only in step 2 (this alters the current manual deployment path, so the owner must agree to the new deploy procedure before step 2).

## 6. Rollback procedure
- Each step is a single squash-merge, reverted with one revert PR.
- Worker: redeploy the previous Worker version from the dashboard (Workers, quorum-ai, Deployments, select the earlier version, Rollback). The previous bundle hash is recorded before each deployment.
- Runner: the runner pins the private package by version; rolling back means pinning the previous version.
- The private repository copy is kept until the step has run healthy for a full UTC day.
- Data: the steps change no database schema and no rows, so D1 needs no rollback; the Time Travel bookmark is still taken before a Worker deployment.

## 7. Impact on free infrastructure
Status key: PROPOSED = not built; IMPLEMENTED = exists today. Everything in sections 5 to 9 is PROPOSED. Implemented today: the public repository, its six required checks, branch protection, native secret scanning, and manual Worker deployment of a public bundle.
- A private repository is free on GitHub Free. Correction to the earlier draft: it said the private repository would use no Actions minutes, which contradicts running parity tests there. The proposal is that the private repository does run its checks on GitHub Actions, inside the free monthly private-repository allowance (the owner should confirm the current figure on the GitHub billing page; budget is zero dollars, so spending must be set to zero and the checks must stop, not bill, when the allowance ends). Its test suite is small (rule parity on synthetic fixtures only) and runs on Linux only.
- If the allowance is exhausted the private checks stop and the release gate below blocks deployment; nothing bills.
- The public repository's Actions allowance is unchanged while it stays public. Making it private is a separate decision.
- Cloudflare: no new resources; budgets unchanged. New operating burden: one read-only deploy key and one extra release step. No paid service.

### Zero-cost test environment and enforceable release gate (PROPOSED)
1. **Environment:** the private repository's own GitHub Actions workflow (Linux, free allowance) checks out the private package together with the public repository at an exact commit, runs the Python and JavaScript parity and behaviour tests on synthetic fixtures, builds the production bundle, and writes a release manifest: public commit, private commit, test counts, bundle SHA-256, timestamp. No restricted data is used or uploaded. The manifest is an artifact of that run, not committed to the public repository.
2. **Gate:** GitHub Free does not enforce branch protection on private repositories, so the gate is procedural and checked by the person or agent who deploys: a deployment is allowed only if (a) the manifest shows all tests passed, (b) the manifest's public commit has six green required checks, (c) the SHA-256 of the file about to be uploaded equals the manifest's bundle hash, and (d) the hash is recorded in the completion ledger before the upload. The runner enforces the same rule automatically: it installs the private package only at the pinned version and checksum and fails closed otherwise.
3. **Fallback if Actions is unavailable:** the same release script runs on the owner's computer, writing the same manifest.

## 8. CI compatibility
- The six required checks (tests 3.10/3.12 on Ubuntu and Windows, parser-tests, source-history) keep their names and run on stubs and synthetic fixtures, with no secrets.
- The parity tests between the Python and JavaScript ports move with the real implementations and must be satisfied by a stub-compatible interface test in the public repository.
- Before step 2 merges, the six checks must pass on a branch containing the stubs, and a second run with the private package present must pass in the private checks.

## 9. Historical exposure limitations
- Moving files does not remove earlier versions: they remain in Git history, forks, clones, caches and pull request diffs of the public repository.
- Zero secret-scanning alerts says nothing about strategy logic, because it is not a secret pattern.
- Only a history rewrite (force-push, affecting branch protection, open pull requests and existing clones) or making the repository private reduces future exposure, and neither fully recalls what was already copied. Neither is approved or proposed now.
- Any rotation of values that may have been exposed is the owner's call; the plan stores no credentials in the repository.

## 10. Private bundle integrity and secure production deployment (PROPOSED)
- The private build records the SHA-256 of each module and of the final bundle in the manifest; the deployer recomputes the hash of the file actually uploaded and compares before uploading, and after deployment compares the deployed code with the manifest.
- The production bundle is never placed in the public repository, a public artifact or a pull request. It is transferred only between the private build and the Cloudflare dashboard, by the owner or by an authorized connected agent.
- The runner's private-package install uses a read-only deploy key held as a protected secret available only to runs on `main` or a manual trigger.
- The Worker deployment package must include every module the bundle imports (see the PR #84 deployment: four modules were required); the manifest lists them all and the deployer confirms each one.
