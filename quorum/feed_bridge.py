"""Import local read-only JSON snapshots into append-only research CSVs.

Accepts the Premium Fusion MT5 history envelope (epoch, OHLC, granularity_seconds)
or a normalized public chart snapshot (timeframe_seconds and candles).
Never contacts brokers or writes to the source application.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import tempfile
import time
from pathlib import Path

from .data import load_candles
from .types import Candle


def bind_source(destination, identity):
    """Bind automatic-provider datasets to an immutable identity fingerprint."""
    dest=Path(destination)
    marker=dest.with_suffix(dest.suffix+".source")
    digest=hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest()
    if marker.exists():
        if marker.read_text(encoding="utf-8").strip()!=digest:
            raise ValueError("provider dataset identity mismatch")
    else:
        if dest.exists():
            raise ValueError("existing dataset has no provider identity; use explicit migration")
        marker.parent.mkdir(parents=True,exist_ok=True)
        with marker.open("x",encoding="utf-8") as out:
            out.write(digest+"\n")
    return digest


def ingest(snapshot, destination, timeframe, now=None):
    now = int(time.time()) if now is None else now
    if not isinstance(timeframe, int) or timeframe <= 0:
        raise ValueError("invalid timeframe")
    if snapshot.get("granularity_seconds", snapshot.get("timeframe_seconds")) != timeframe:
        raise ValueError("timeframe mismatch")
    dest = Path(destination)
    rows = load_candles(str(dest)) if dest.exists() else []
    existing = {c.ts: c for c in rows}
    last = max(existing, default=-1)
    added = {}
    for raw in snapshot["candles"]:
        ts = raw.get("epoch", raw.get("ts", raw.get("time")))
        if isinstance(ts, bool) or not isinstance(ts, int) or ts <= 0:
            raise ValueError("expected UTC candle-open epoch seconds")
        vals = [float(raw[k]) for k in ("open", "high", "low", "close")]
        o, h, l, c = vals
        if not all(math.isfinite(v) and v > 0 for v in vals) or not l <= min(o,c) <= max(o,c) <= h:
            raise ValueError("invalid candle")
        if ts + timeframe > now:
            continue  # ignore open candles
        candle = Candle(ts, o, h, l, c)
        if ts in existing:
            if existing[ts] != candle:
                raise ValueError("historical candle revision refused")
            continue
        if ts <= last:
            raise ValueError("late historical insertion refused; use a new data lineage")
        if ts in added and added[ts] != candle:
            raise ValueError("conflicting duplicate candle")
        added[ts] = candle
    if not added:
        return 0
    dest.parent.mkdir(parents=True, exist_ok=True)
    name = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", newline="", encoding="utf-8", dir=dest.parent,
                                         delete=False) as f:
            name = f.name
            w = csv.writer(f)
            w.writerow(("time","open","high","low","close"))
            for c in sorted([*rows, *added.values()], key=lambda c: c.ts):
                w.writerow((c.ts,c.open,c.high,c.low,c.close))
        os.replace(name, dest)
    finally:
        if name and os.path.exists(name):
            os.unlink(name)
    return len(added)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("snapshot", type=Path)
    p.add_argument("csv", type=Path)
    p.add_argument("--timeframe", required=True, type=int)
    args = p.parse_args(argv)
    print("new closed candles:", ingest(json.loads(args.snapshot.read_text(encoding="utf-8")), args.csv, args.timeframe))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
