"""Deterministic aggregation of closed M5 candles into a coarser timeframe (M15 by default).

Rules (all verified against real collector data before this was used, see docs/PREMIUM_FUSION_M15.md):
- A bar's timestamp is its OPEN time. A target bar opens at floor(ts / target) * target.
- A target bar exists only if EVERY constituent source bar is present (3 for M5 -> M15). A bucket with any missing, extra or
  off-grid constituent is NOT produced and is listed as incomplete. Nothing is interpolated, carried forward or borrowed
  from another source.
- open = first constituent open, close = last constituent close, high/low = extremes, volume = sum (None if any is None).
- Output is a pure function of the input candles: same input, same output, same digest.
"""
from __future__ import annotations
import hashlib, json
from types import SimpleNamespace


def aggregate(candles, source_tf=300, target_tf=900):
    """candles: ascending objects with .ts .open .high .low .close (and optional .volume). Returns (bars, report)."""
    if target_tf % source_tf or target_tf <= source_tf:
        raise ValueError("target timeframe must be a larger whole multiple of the source timeframe")
    need = target_tf // source_tf
    buckets, off_grid, duplicates = {}, 0, 0
    for c in candles:
        if c.ts % source_tf:
            off_grid += 1
            continue
        b = c.ts - c.ts % target_tf
        slot = buckets.setdefault(b, {})
        if c.ts in slot:
            duplicates += 1
            continue
        slot[c.ts] = c
    bars, incomplete = [], []
    for b in sorted(buckets):
        slot = buckets[b]
        expected = [b + i * source_tf for i in range(need)]
        if any(t not in slot for t in expected):
            incomplete.append({"bucket": b, "have": sorted((t - b) // source_tf for t in slot), "need": need})
            continue
        parts = [slot[t] for t in expected]
        vols = [getattr(p, "volume", None) for p in parts]
        bars.append(SimpleNamespace(ts=b, open=parts[0].open, high=max(p.high for p in parts), low=min(p.low for p in parts),
                                    close=parts[-1].close, volume=None if any(v is None for v in vols) else sum(vols)))
    digest = hashlib.sha256(json.dumps([[x.ts, x.open, x.high, x.low, x.close] for x in bars], separators=(",", ":")).encode()).hexdigest()
    return bars, {"method": f"M{source_tf // 60}_TO_M{target_tf // 60}_ALL_CONSTITUENTS_REQUIRED", "source_bars": len(candles), "bars": len(bars),
                  "incomplete_buckets": len(incomplete), "incomplete": incomplete[-20:], "off_grid_source_bars": off_grid, "duplicate_source_bars": duplicates,
                  "first": bars[0].ts if bars else None, "last": bars[-1].ts if bars else None, "digest": digest, "interpolated": 0}


def crosscheck(derived, native, tol=0.0):
    """Compare derived bars with a provider's own bars of the same timeframe. Evidence only: it never replaces either set."""
    nat = {c.ts: c for c in native}
    compared = mismatched = 0
    examples = []
    for d in derived:
        n = nat.get(d.ts)
        if n is None:
            continue
        compared += 1
        diffs = [f for f in ("open", "high", "low", "close") if abs(getattr(d, f) - getattr(n, f)) > tol]
        if diffs:
            mismatched += 1
            if len(examples) < 5:
                examples.append({"ts": d.ts, "fields": diffs})
    derived_ts = {d.ts for d in derived}
    return {"derived": len(derived), "native": len(native), "compared": compared, "identical": compared - mismatched, "mismatched": mismatched,
            "native_without_derived": sum(1 for t in nat if t not in derived_ts), "examples": examples}
