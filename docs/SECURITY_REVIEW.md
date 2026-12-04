# Security and release review (development, 2026-11-30)

Scope: source inspection of new Quorum modules, not independent penetration test.
No execution API is implemented by these additions. MT5 uses initialize of an
explicit demo terminal, account/symbol metadata, completed candles, and
order_calc_profit (calculation only). No credentials are accepted by the
adapter. Deriv uses unauthenticated candle history only. Twelve Data key is
environment-only; provider error logs omit raw URLs and response contents.
Automated provider files are isolated by source and immutable identity
fingerprint. Dashboard binds to loopback, is read-only, validates Host, sets
CSP/no-store and escapes text. Scheduler uses local process locks; local OS
permissions protect the DB and manifests. Keep all local data outside Git.

## Release blockers

- No independent dependency/SBOM, secret-history scan, penetration test or
  Windows end-to-end verification. Optional dependencies not locked yet.
- Remote dashboard access is not authorized; do not expose port or use a tunnel.
- Live MT5 demo instrument evidence, actual fees and account currency need
  owner-side verification. Monetary estimates are paper-only, not execution.
- Public replay tests only demonstrate historical connectivity and plumbing.
  Prospective out-of-sample learning must be collected after strategy freeze.
- No consolidated paper portfolio, margin model or guaranteed gap loss cap.
- SQLite backup/restore, migration and long-duration recovery stress testing
  remain release gates. Single-host process locks are not distributed leases.
- Strategy comparisons are research-only; no operational promotion.

Do not merge or deploy until appropriate acceptance and owner authorization.

Subsequent hardening: v3 candidates require candle openings strictly after the
recorded creation time, and externally supplied paper outcomes must include an
opening time after freeze. Earlier lineages are retained but not reused for v3
prospective learning. A local SQLite online backup command now checks integrity
and refuses overwrite; restore drills and Windows host validation remain open.

Automated source/history checks cover a small set of prohibited call names and
credential patterns in reachable Git blobs. Windows runner matrix added. These
are not independent security certification, cannot detect all secret formats,
and do not validate MT5 terminal operation. Dashboard headers strengthened.

## Stage 8 review (2026-12-04, source inspection plus automated checks; not an independent penetration test)

Verified by code and tests
- Uploaded strategy text is never executed. `quorum/pine.py` tokenizes and parses into tuples and interprets them; there is no exec, eval, compile, import or subprocess on uploaded content (the repo scanner forbids exec/eval calls and passes). MQL5 and rules files are stored, never interpreted.
- Finding fixed: deeply nested hostile input (thousands of parentheses, unary operators, `not`, index chains, ternaries) raised an uncaught RecursionError. Now rejected cleanly by a nesting limit (60), a computation budget (20M evaluations), a program-size limit and arithmetic-failure handling. Regression tests: `HostileInputTests` in `tests/test_pine.py`.
- Upload path: file name reduced to a safe basename (no path separators, no hidden files), type allow-list, 256 KB limit, UTF-8 text only, NUL bytes refused, identical uploads map to one immutable artifact. Files are never written using the uploaded name.
- Evidence integrity: append-only triggers on research ledger tables, prospective trades and alerts. Revised history halts and rejects a watch. Holdout is single-use per strategy lineage.
- Dashboard (Python): loopback only, read-only, new pages escape all stored text (tested with script and image payloads).
- Secret scan of all reachable Git blobs: 0 findings. Forbidden-call scan of `quorum/`: 0 findings. No third-party Python or Node dependencies, so there is no SBOM to audit.
- Worker (Cloudflare) private routes (`/api/research`, `/api/advisory`, `/api/home`, `/api/strategy/*`, `/api/evolution/status`, cTrader routes) call the owner check first. The check requires an RS256 Access token with the exact issuer pattern, audience, owner email, valid time window and a verified signature against the issuer's keys, and denies on any error. The Worker accepts GET only (cTrader routes handled separately).

Open findings (low risk, no change made in this branch)
1. `/dashboard`, `/dashboard/classic` and `/advisory` serve static HTML without checking identity. They contain no research data (data comes from the gated APIs). Recommendation: put the whole hostname behind Cloudflare Access so the shells are gated too.
2. `/api/health` is public and discloses version label, focus markets and that trading is disabled. Recommendation: keep, or reduce to `{ok:true}`.
3. Content-Security-Policy allows inline scripts and styles because the shells are inline. Output is escaped; a nonce-based policy is a future hardening step.
4. The Access key set is fetched on every private request (no cache), which costs latency; tokens are pre-validated before the fetch so unauthenticated callers cannot trigger it without the audience and owner claims.
5. Not verified in this review: the cTrader route internals (demo-only, disabled by default per earlier work) and live endpoint behaviour from outside (the fetch tool could not reach the Worker). Do these in the live acceptance pass.
6. Unchanged earlier blockers: no independent penetration test, SQLite restore drills, Windows end-to-end verification.
