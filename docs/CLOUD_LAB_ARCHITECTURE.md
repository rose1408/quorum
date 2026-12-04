# Cloud architecture for the Strategy Evolution Lab (decision record, 2026-12-04)

## Decision
Research execution runs in **GitHub Actions** (existing infrastructure, free, already holds the D1 secrets), using a self-restarting loop like `deriv-collector.yml`. **D1 is the single source of truth.** The Cloudflare Worker only stores, authenticates and displays; it never runs the Python engine.

## Options evaluated
| Option | Verdict |
|---|---|
| Cloudflare Worker running the research | Rejected: the engine is Python; Workers CPU/time limits are small; a port would create a second, divergent source of truth. |
| Cloudflare Containers / Python Workers | Rejected: paid or beta; needs approval. |
| GitHub Actions loop runner (Python 3, stdlib only) | **Chosen**: free for this repo, runs with the owner's computer off, same secrets and restart-chain pattern as the collectors. |
| User's computer | Not used (must work with it off). |

## Components (this increment)
- `quorum/d1.py`: D1 REST client (stdlib) with row accounting, token redaction, quota error; SQLite twin for tests.
- `quorum/lab_jobs.py`: D1-backed job queue. Idempotency key unique per (kind, key): no duplicate experiments. Leases expire, so a crashed runner's job is retried; attempts are capped and exhausted jobs stay FAILED on record. A runner daily row budget (1M of 5M free reads) stops work before quota harm. Job kinds are a closed list; no job carries code.
- Uploaded strategies are data: stored with content hash, interpreted only by the sandboxed Pine interpreter (no exec/eval).

## Not yet done (honest status)
- The existing ledgers (`rl_*`, `pp_*`, `evolution_*`) are still SQLite; they must be ported to D1 tables so the runner's evidence persists between GitHub runs.
- Runner workflow (`lab-runner.yml`) and Worker routes/upload storage/dashboard pages are not written.
- Deploying any Worker change from this work needs separate owner authorization.
