# Private package preparation (2026-12-22) — PREPARED, NOT WIRED

Branch `prep/private-module-loader`. Nothing here is imported by the runner, discovery, Worker or reports. No public implementation file was removed, production still uses the public modules, and no secret is read.

* `quorum/release_manifest.py` – build/verify a SHA-256 manifest (modules, public/private commits, test counts, optional bundle hash). Verify returns every reason the gate is closed.
* `quorum/private_loader.py` – fail-closed loader: location, version AND a pinned manifest hash are all required; every module is re-hashed when read and compiled from those same bytes; failure is `PRIVATE_MODULE_MISSING` with `strategy_work_done: false`; never a stub fallback. `NEUTRAL_STUB` guard `reject_stub`.
* `cloud/private-guard.mjs` – the same fail-closed checks for Worker rule modules and the bundle hash.
* `tools/leak_scan.py` – scans tracked/untracked files for credentials, data files, OHLC-like rows, unlabelled candle JSON and named derived-result text; reports path and rule only.

Wiring, removal of the public implementation files and any production switch need a separate owner approval and a rehearsed private-built deploy and rollback first.
