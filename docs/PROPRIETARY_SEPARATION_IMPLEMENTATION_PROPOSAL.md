# Proprietary strategy separation: exact implementation proposal (PROPOSED, nothing implemented)

Nothing in this document has been built. No repository has been created, no file moved, no visibility changed, no history rewritten. It follows the architecture in docs/PROPRIETARY_SEPARATION_PLAN.md and needs the owner's explicit approval, step by step.

## A. Objects
- Private repository `rose1408/quorum-private` (private, GitHub Free). Contents: private strategy modules (Python rule ports, JavaScript rule ports, the owner's two US30 rule texts, `research/` scripts), private tests, the release script, nothing else. No data files and no derived result files.
- Public repository: keeps stubs with identical interfaces, all generic infrastructure, the six required checks.

## B. Estimated private GitHub Actions consumption (estimate, to be measured)
- One private workflow `private-release`, Linux only, triggered by `workflow_dispatch` and by pushes to `main` of the private repository. No schedule, no pull request trigger.
- Contents: checkout public (pinned commit) and private, Python parity and behaviour tests on synthetic fixtures, JavaScript rule tests, bundle build, manifest. Estimated 4 to 6 minutes per run (the public full suite takes about 10 minutes on Linux because it is larger; the private subset is the rule modules and parity tests only).
- Expected use: about 10 to 20 runs a month, so roughly 40 to 120 Linux minutes a month. GitHub Free currently includes 2,000 minutes a month for private repositories (the owner should confirm this on the billing page; the allowance can change). Windows minutes count double and are not used.
- Measurement: after the first month the ledger records actual minutes from the billing usage page.

## C. Zero-spend enforcement
1. Billing: the owner keeps a zero-dollar budget with "stop usage when the budget is reached" on all GitHub products (already set per the owner's 2026-12-18 update). No payment method beyond what exists is added.
2. Workflow limits: `timeout-minutes: 15`, `concurrency` with cancel-in-progress, no matrix, no schedule.
3. Out of allowance: runs stop; the release gate (section E) blocks deployment; fallback is the same release script run on the owner's computer, writing the same manifest. Nothing bills.

## D. Private testing
- The private tests are the existing parity and behaviour tests moved with the code, run on seeded synthetic fixtures only. No restricted data or derived results leave the owner's computer.
- The public checks keep testing interfaces and gates against stubs, and include tests that a `NEUTRAL_STUB` strategy is rejected by registration, the runner, the Worker rule loader and report writers.
- Fail-closed tests: with the private package absent, wrong version or wrong checksum, the runner and Worker report `PRIVATE_MODULE_MISSING` and run no strategy work.

## E. Release manifest and gate
Manifest (JSON, artifact of the private run, never in the public repository): public commit, private commit, test counts, per-module SHA-256, final bundle SHA-256, list of all modules in the deployment package, timestamp.
Gate before any Worker deployment: (1) manifest says all tests passed; (2) the public commit has six green required checks; (3) the SHA-256 of the file to be uploaded equals the manifest's; (4) every module in the package matches the manifest; (5) the hash is written to the completion ledger first. After deployment the deployed code is compared against the manifest. GitHub Free does not enforce branch protection on private repositories, so the gate is checked by whoever deploys (owner or the authorized connected agent) and by the runner's pinned-version check.

## F. Credentials
Read-only deploy key as a secret in a protected environment of workflows on `main` or manual trigger only; no `pull_request_target`; untrusted pull requests, forks and Dependabot get no secret and run on stubs.

## G. Order and rollback
1. Replace the Pine text and evidence sentence in `cloud/strategies.mjs` with a pointer and serve Pine from D1.
2. Create the private repository; add stubs and the fail-closed loader to the public repository (six checks green); wire the key; first private release.
3. Move `research/`.
4. Separate decisions: history rewrite or making the public repository private.
Rollback per step: revert the single merge; redeploy the previous Worker version from the dashboard (version IDs are recorded before each deployment); pin the previous private package version for the runner; the private copy is kept until a step has run healthy for a full UTC day. No database schema change.

## H. Limits
Earlier versions stay in public Git history, forks and caches until a history rewrite or privatisation, which are not part of steps 1 to 3 and not approved.

## I. Verification checklist and exact sequence for approval (added 2026-12-18)
Before step 1 the following must be verified, each with evidence recorded in the ledger:
1. Actual private Actions allowance on the owner's GitHub billing page (not assumed).
2. Spending limit zero with "stop usage when the budget is reached" on Actions, and no payment method needed.
3. Credential isolation: deploy key is read-only, stored only as a secret of a protected environment; no `pull_request_target`; fork and Dependabot runs receive no secrets (test with a throwaway pull request that tries to print the secret name).
4. Release manifest: a dry run produces the manifest from synthetic fixtures only; a deliberate one-byte change to a module makes the gate fail.
5. Real-implementation parity: Python and JavaScript ports tested against each other on synthetic fixtures in the private checks.
6. Fail-closed: with the private package removed, the runner and Worker report PRIVATE_MODULE_MISSING and do no strategy work; a stub is rejected by production registration.
7. Secure deployment: the production package is built privately, hashes match the manifest, every module the bundle imports is listed, and the previous version ID is recorded for rollback.
Exact sequence (each is a separate PR needing explicit approval): (a) Pine text and evidence sentence out of `cloud/strategies.mjs` into D1, bundle regenerated, deployed by the connected agent; (b) create the private repository and add stubs plus the fail-closed loader to the public repository; (c) private release workflow and first manifest; (d) switch the runner and Worker to the private package; (e) move `research/`; (f) separate decisions on history rewrite or private visibility. No step is started without approval, and nothing is migrated now.

## J. GitHub Free private repository: control availability (checked 2026-12-18, GitHub documentation)
- Environments, environment secrets, and deployment branch rules are available for public repositories on all plans, but for private repositories they require GitHub Pro, Team or Enterprise. On Free, "protected environment" controls for a private repository are therefore NOT available, and the earlier text in sections E and F that relies on a protected environment must not be assumed. Required reviewers and wait timers are limited the same way.
- Controls that do not depend on a paid plan and are the replacement design: repository-level Actions secrets (available on private repositories); private repository with the owner as the only collaborator and Actions set to run only on pushes to `main` and manual dispatch, with no `pull_request`, `pull_request_target` or `workflow_run` triggers at all; "Require approval for all outside collaborators" and fork workflow settings set to the strictest value; a deploy key with read access to that single repository only; workflow `permissions` set to read; third-party actions pinned by commit; and the release gate in section E checked by the deployer. Because there is no environment protection, any person with write access can read the secret by editing a workflow, so write access stays with the owner only.
- Testing isolation: use a harmless sentinel value (for example the text `SENTINEL-NOT-A-SECRET`) stored under a differently named secret in a scratch private repository, never the real deploy key; a throwaway workflow tries to read it from a pull request, a fork and a Dependabot run and the result is recorded. No real deployment secret is used in any isolation test.
- Ordering rule: the private implementation, its parity tests, the fail-closed loader and the secure deployment procedure are verified end to end (including a rehearsal that deploys the private-built bundle and rolls back) before any required public implementation file is removed; removal is the last step and is reversible by one revert.
