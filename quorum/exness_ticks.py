"""Exness tick-archive adapter: streaming ticks -> completed M5/M15 candles with bid/ask retained.

Research data plumbing only (no network, no account). Standard library only.

Guarantees
- Streaming: a ZIP member is read line by line; memory is bounded by the number of open bars, never by file size.
- Timestamps are UTC integer milliseconds parsed with integer arithmetic. Local-time or offset-less text is rejected.
- Bid/ask validated per tick; bad ticks are counted by reason and never repaired. Exact duplicate ticks are dropped
  and counted; time going backwards fails the import.
- The price convention (bid, ask or mid) is an explicit argument, never defaulted, and is recorded in the dataset
  provider id, so candles under different conventions can never be mistaken for each other. Bid and ask OHLC and spread
  statistics are kept on every bar regardless of the convention chosen.
- Empty periods are not filled. A bar exists only if at least one tick fell in it.
- The last bar of the data is the forming bar and is not emitted unless the caller says the stream is final.
- Provenance: SHA-256 of every source file (streamed), member names, adapter version, parameters. The manifest is
  content-hashed. Imports are resumable at file granularity; an unfinished bar carries over to the next file.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import zipfile
from datetime import date

ADAPTER_VERSION = "exness-ticks/1"
CONVENTIONS = ("bid", "ask", "mid")
TIMEFRAMES = (300, 900)            # M5, M15
PROVIDER = "EXNESS"
COUNTERS = ("ticks", "bad_non_numeric", "bad_non_positive", "bad_crossed", "duplicates", "spread_zero")


class TickError(ValueError):
    pass


def parse_ts_ms(text):
    """'2026-01-05T00:00:01.100Z' -> integer UTC milliseconds. Only an explicit UTC 'Z' timestamp is accepted."""
    t = text.strip().strip('"')
    if not t.endswith("Z") or "T" not in t:
        raise TickError("timestamp must be ISO-8601 UTC ending in Z: %r" % text[:40])
    d, _, c = t[:-1].partition("T")
    try:
        y, mo, dd = (int(x) for x in d.split("-"))
        hms, _, frac = c.partition(".")
        h, mi, s = (int(x) for x in hms.split(":"))
        if not (0 <= h < 24 and 0 <= mi < 60 and 0 <= s < 60 and 1 <= mo <= 12 and 1 <= dd <= 31):
            raise ValueError
        if frac and (not frac.isdigit() or len(frac) > 9):
            raise ValueError
        ms = int((frac + "000")[:3]) if frac else 0
        days = date(y, mo, dd).toordinal() - 719163           # days since 1970-01-01
    except (ValueError, TypeError):
        raise TickError("unreadable timestamp: %r" % text[:40])
    return ((days * 24 + h) * 60 + mi) * 60_000 + s * 1000 + ms


def _price(x):
    v = float(x)
    if not (v > 0) or v != v or v in (float("inf"),):
        raise ValueError
    return v


class Aggregator:
    """Feed ticks in time order; collect completed bars per timeframe plus quality counters."""

    def __init__(self, tfs=TIMEFRAMES):
        for tf in tfs:
            if tf not in TIMEFRAMES:
                raise TickError("only M5 and M15 are supported")
        self.tfs = tuple(tfs)
        self.open = {tf: None for tf in self.tfs}
        self.done = {tf: [] for tf in self.tfs}
        self.last = None            # (ts_ms, bid, ask) of the previous tick, for duplicate detection
        self.q = {"ticks": 0, "bad_non_numeric": 0, "bad_non_positive": 0, "bad_crossed": 0, "duplicates": 0,
                  "first_ts_ms": None, "last_ts_ms": None, "max_gap_ms": 0, "spread_zero": 0}
        self.day_ticks = {}

    def add(self, ts, bid, ask):
        if self.last is not None:
            lts, lb, la = self.last
            if ts < lts:
                raise TickError("ticks are not in time order (%d after %d)" % (ts, lts))
            if ts == lts and bid == lb and ask == la:
                self.q["duplicates"] += 1
                return
            if ts - lts > self.q["max_gap_ms"]:
                self.q["max_gap_ms"] = ts - lts
        self.last = (ts, bid, ask)
        q = self.q
        q["ticks"] += 1
        q["first_ts_ms"] = ts if q["first_ts_ms"] is None else q["first_ts_ms"]
        q["last_ts_ms"] = ts
        dkey = ts // 86_400_000
        self.day_ticks[dkey] = self.day_ticks.get(dkey, 0) + 1
        sp = ask - bid
        if sp == 0:
            q["spread_zero"] += 1
        mid = (bid + ask) / 2
        for tf in self.tfs:
            b = ts // (tf * 1000) * tf
            cur = self.open[tf]
            if cur is None or cur["t"] != b:
                if cur is not None:
                    self.done[tf].append(cur)
                cur = self.open[tf] = {"t": b, "n": 0, "sp_sum": 0.0, "sp_min": sp, "sp_max": sp,
                                       "bid": [bid, bid, bid, bid], "ask": [ask, ask, ask, ask], "mid": [mid, mid, mid, mid]}
            cur["n"] += 1
            cur["sp_sum"] += sp
            cur["sp_min"] = min(cur["sp_min"], sp)
            cur["sp_max"] = max(cur["sp_max"], sp)
            for k, p in (("bid", bid), ("ask", ask), ("mid", mid)):
                o = cur[k]
                o[1] = max(o[1], p)
                o[2] = min(o[2], p)
                o[3] = p

    def bad(self, reason):
        self.q["bad_" + reason] += 1

    def take(self, tf):
        out, self.done[tf] = self.done[tf], []
        return out

    def finish(self, tf):
        """Close the forming bar. Only for a stream known to be complete."""
        cur, self.open[tf] = self.open[tf], None
        return [cur] if cur else []


def _lines(path):
    """Yield (member_name, text_line) streaming from a .zip, .csv or .txt."""
    if path.lower().endswith(".zip"):
        with zipfile.ZipFile(path) as z:
            names = sorted(n for n in z.namelist() if n.lower().endswith((".csv", ".txt")))
            if not names:
                raise TickError("no .csv/.txt member in " + os.path.basename(path))
            for n in names:
                with z.open(n) as f:
                    for line in io.TextIOWrapper(f, encoding="utf-8-sig", newline=""):
                        yield n, line
    else:
        with open(path, encoding="utf-8-sig", newline="") as f:
            for line in f:
                yield os.path.basename(path), line


def sha256_file(path, block=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(block)
            if not b:
                return h.hexdigest()
            h.update(b)


def feed_file(agg, path, symbol=None):
    """Stream one file into the aggregator. Returns the sorted member names read."""
    cols, members = None, set()

    def rows():
        for member, line in _lines(path):
            members.add(member)
            yield line
    for row in csv.reader(rows()):
        if not row or not "".join(row).strip():
            continue
        low = [c.strip().strip('"').lower() for c in row]
        if cols is None or (low[:1] and low[0] in ("exness",) and "timestamp" in low):
            if "timestamp" in low and "bid" in low and "ask" in low:
                cols = (low.index("timestamp"), low.index("bid"), low.index("ask"), low.index("symbol") if "symbol" in low else None)
                continue
            if cols is None:
                raise TickError("tick file needs Timestamp, Bid and Ask columns; header was: " + ",".join(row)[:120])
        try:
            ts = parse_ts_ms(row[cols[0]])
        except IndexError:
            raise TickError("short row: " + ",".join(row)[:120])
        if symbol and cols[3] is not None and row[cols[3]].strip().strip('"') != symbol:
            raise TickError("file contains another symbol: %r (expected %s)" % (row[cols[3]], symbol))
        try:
            bid, ask = float(row[cols[1]]), float(row[cols[2]])
        except (ValueError, IndexError):
            agg.bad("non_numeric")
            continue
        if not (bid > 0 and ask > 0) or bid != bid or ask != ask:
            agg.bad("non_positive")
            continue
        if ask < bid:
            agg.bad("crossed")
            continue
        agg.add(ts, bid, ask)
    return sorted(members)


def to_candles(bars, price):
    """Bars -> [(epoch_s, o, h, l, c)] under an explicit convention."""
    if price not in CONVENTIONS:
        raise TickError("price convention must be one of %s and must be chosen explicitly" % (CONVENTIONS,))
    return [(b["t"], *b[price]) for b in bars]


def bar_record(b, price):
    t = b["t"]
    return {"t": t, "o": b[price][0], "h": b[price][1], "l": b[price][2], "c": b[price][3], "ticks": b["n"],
            "bid_ohlc": b["bid"], "ask_ohlc": b["ask"], "spread_min": b["sp_min"], "spread_mean": b["sp_sum"] / b["n"],
            "spread_max": b["sp_max"]}


def provider_id(price):
    if price not in CONVENTIONS:
        raise TickError("price convention must be explicit")
    return "%s_TICKS_%s" % (PROVIDER, price.upper())


def import_files(paths, *, symbol, price, out_dir, tfs=TIMEFRAMES, final=False):
    """Resumable import. Files are processed in the order given (chronological). State and output live in out_dir:
    state.json (completed files with SHA-256, carried forming bars), bars_<tf>.jsonl (append-only), manifest.json.
    Re-running with the same files skips completed ones (after re-verifying their hash); a changed file fails."""
    if price not in CONVENTIONS:
        raise TickError("price convention must be one of %s and must be chosen explicitly" % (CONVENTIONS,))
    os.makedirs(out_dir, exist_ok=True)
    sp = os.path.join(out_dir, "state.json")
    state = {"adapter": ADAPTER_VERSION, "symbol": symbol, "price": price, "tfs": list(tfs), "files": [], "carry": None}
    if os.path.exists(sp):
        with open(sp, encoding="utf-8") as f:
            state = json.load(f)
        if (state["symbol"], state["price"], state["tfs"]) != (symbol, price, list(tfs)):
            raise TickError("existing import in %s used different symbol/convention/timeframes; use a new directory" % out_dir)
    agg = Aggregator(tfs)
    if state["carry"]:
        c = state["carry"]
        agg.open = {int(k): v for k, v in c["open"].items()}
        agg.last = tuple(c["last"]) if c["last"] else None
    done = {f["name"]: f for f in state["files"]}
    for path in paths:
        name = os.path.basename(path)
        digest = sha256_file(path)
        if name in done:
            if done[name]["sha256"] != digest:
                raise TickError("%s changed since it was imported (sha256 mismatch); refusing to continue" % name)
            continue
        before = {k: agg.q[k] for k in COUNTERS}
        members = feed_file(agg, path, symbol)
        for tf in tfs:
            with open(os.path.join(out_dir, "bars_%d.jsonl" % tf), "a", encoding="utf-8") as f:
                for b in agg.take(tf):
                    f.write(json.dumps(bar_record(b, price), separators=(",", ":")) + "\n")
        state["files"].append({"name": name, "sha256": digest, "members": members, "bytes": os.path.getsize(path),
                               "quality": {k: agg.q[k] - before[k] for k in COUNTERS}})
        state["carry"] = {"open": {str(k): v for k, v in agg.open.items()}, "last": list(agg.last) if agg.last else None}
        with open(sp + ".tmp", "w", encoding="utf-8") as f:
            json.dump(state, f)
        os.replace(sp + ".tmp", sp)
    if final:
        for tf in tfs:
            with open(os.path.join(out_dir, "bars_%d.jsonl" % tf), "a", encoding="utf-8") as f:
                for b in agg.finish(tf):
                    f.write(json.dumps(bar_record(b, price), separators=(",", ":")) + "\n")
        state["carry"] = None
        state["finalised"] = True
    manifest = {"adapter": ADAPTER_VERSION, "provider": provider_id(price), "symbol": symbol, "price_convention": price,
                "timeframes": list(tfs), "timezone": "UTC", "files": state["files"], "finalised": bool(state.get("finalised")),
                "quality": {k: sum(f["quality"][k] for f in state["files"]) for k in COUNTERS},
                "max_gap_ms_this_run": agg.q["max_gap_ms"]}
    manifest["manifest_sha256"] = hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
    with open(os.path.join(out_dir, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=1, sort_keys=True)
    with open(sp, "w", encoding="utf-8") as f:
        json.dump(state, f)
    return manifest


def load_candles(out_dir, tf, price=None):
    """Read bars back as candles, strictly increasing, plus the stored spread fields."""
    out, last = [], None
    with open(os.path.join(out_dir, "bars_%d.jsonl" % tf), encoding="utf-8") as f:
        for line in f:
            r = json.loads(line)
            if last is not None and r["t"] <= last:
                raise TickError("stored bars are not strictly increasing")
            last = r["t"]
            out.append(r)
    return out


def dataset_args(out_dir, tf):
    """Arguments for DatasetStore.put from a finished import: candles under the recorded convention, plus a report that
    carries the manifest hash and the tick quality counters. Refuses an import that is not finalised."""
    from types import SimpleNamespace
    with open(os.path.join(out_dir, "manifest.json"), encoding="utf-8") as f:
        m = json.load(f)
    if not m.get("finalised"):
        raise TickError("import is not finalised; the last bar may still be forming")
    candles = [SimpleNamespace(ts=r["t"], open=r["o"], high=r["h"], low=r["l"], close=r["c"]) for r in load_candles(out_dir, tf)]
    report = {"raw_sha256": m["manifest_sha256"], "adapter": m["adapter"], "price_convention": m["price_convention"],
              "timezone": "UTC", "tick_quality": m["quality"], "source_files": [{"name": x["name"], "sha256": x["sha256"]} for x in m["files"]],
              "gap_filling": "none", "bar_count": len(candles)}
    return {"symbol": m["symbol"], "provider": m["provider"], "tf": tf, "candles": candles, "report": report,
            "source": "exness-tick-archive"}
