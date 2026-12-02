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
