"""Candle and TradingView trade-list import with provenance, integrity hashes and quality reports.

Rules
- Nothing is invented or repaired silently: bad rows are counted and reported, conflicting duplicates reject the file,
  naive timestamps need an explicit UTC offset which is recorded as an assumption.
- A dataset is identified by the hash of its exact canonical bars (+ symbol/provider/timeframe), so the same data always
  has the same id and different data never shares one. The raw upload's SHA-256 is kept as well.
- Bars are stored in D1 as compressed day-sized chunks (one row per chunk), because D1's free tier allows only ~100k
  rows written per day; 8 years of M5 is ~700k bars but only ~3,000 chunk rows. Writes are idempotent and resumable.
- "Parity" with TradingView is reported only from a real TradingView trade-list export; interpreter-to-reference agreement
  alone is never labelled parity.
"""
from __future__ import annotations

import base64, csv, datetime as dt, hashlib, io, json, math, re, zlib
from types import SimpleNamespace

MAX_UPLOAD_BYTES = 8_000_000
MAX_ROWS = 400_000
CHUNK_SECONDS = 86400
MAX_REJECT_EXAMPLES = 5

_TIME = ("time", "datetime", "date", "timestamp", "date/time", "date and time")


class ImportError_(ValueError):
    pass


def _canon(candles):
    return [[int(c.ts), c.open, c.high, c.low, c.close] for c in candles]


def dataset_id(symbol, provider, tf, candles):
    blob = json.dumps([symbol, provider, tf, _canon(candles)], separators=(",", ":"), sort_keys=True, allow_nan=False)
    return hashlib.sha256(blob.encode()).hexdigest()


def _parse_time(v, offset):
    v = v.strip()
    if re.fullmatch(r"\d{9,13}", v):
        n = int(v)
        return n // 1000 if n > 10**11 else n
    m = re.fullmatch(r"(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2})(:\d{2})?(Z|[+-]\d{2}:?\d{2})?", v)
    if not m:
        raise ValueError("unrecognised time")
    base = dt.datetime.fromisoformat(f"{m.group(1)}T{m.group(2)}{m.group(3) or ':00'}")
    tz = m.group(4)
    if tz:
        off = 0 if tz == "Z" else (1 if tz[0] == "+" else -1) * (int(tz[1:3]) * 3600 + int(tz[-2:]) * 60)
    else:
        off = offset
    return int(base.replace(tzinfo=dt.timezone.utc).timestamp()) - off


def parse_candles_csv(text, *, tf, utc_offset_seconds=0):
    """Return (candles, report). Raises ImportError_ for unusable files (size, header, conflicting duplicates)."""
    raw = text.encode("utf-8")
    if len(raw) > MAX_UPLOAD_BYTES:
        raise ImportError_("file too large")
    if "\x00" in text:
        raise ImportError_("binary content")
    rd = csv.reader(io.StringIO(text))
    try:
        head = [h.strip().lower() for h in next(rd)]
    except StopIteration:
        raise ImportError_("empty file") from None
    col = {}
    for i, h in enumerate(head):
        if h in _TIME and "t" not in col:
            col["t"] = i
        for k in ("open", "high", "low", "close"):
            if h == k:
                col[k] = i
    if len(col) < 5:
        raise ImportError_("header must contain a time column and open, high, low, close")
    rows, rejected, examples = {}, {}, []
    n_in = dups = reordered = 0
    last_ts = None

    def reject(reason, line):
        rejected[reason] = rejected.get(reason, 0) + 1
        if len(examples) < MAX_REJECT_EXAMPLES:
            examples.append({"line": line, "reason": reason})

    for line, r in enumerate(rd, 2):
        if not r or not any(x.strip() for x in r):
            continue
        n_in += 1
        if n_in > MAX_ROWS:
            raise ImportError_("too many rows")
        try:
            ts = _parse_time(r[col["t"]], utc_offset_seconds)
            o, h, l, c = (float(r[col[k]]) for k in ("open", "high", "low", "close"))
        except (ValueError, IndexError):
            reject("unparseable_row", line)
            continue
        if not all(map(math.isfinite, (o, h, l, c))) or min(o, h, l, c) <= 0:
            reject("non_finite_or_non_positive", line)
            continue
        if not (l <= min(o, c) and h >= max(o, c)):
            reject("inconsistent_ohlc", line)
            continue
        if ts % tf:
            reject("not_on_timeframe_grid", line)
            continue
        if last_ts is not None and ts < last_ts:
            reordered += 1
        last_ts = ts
        if ts in rows:
            if rows[ts] != (o, h, l, c):
                raise ImportError_(f"line {line}: conflicting duplicate bar at {ts}")
            dups += 1
            continue
        rows[ts] = (o, h, l, c)
    candles = [SimpleNamespace(ts=t, open=v[0], high=v[1], low=v[2], close=v[3]) for t, v in sorted(rows.items())]
    gaps = [(a.ts, b.ts, (b.ts - a.ts) // tf - 1) for a, b in zip(candles, candles[1:]) if b.ts - a.ts > tf]
    report = {
        "rows_in": n_in, "bars": len(candles), "rejected": rejected, "reject_examples": examples,
        "exact_duplicates_dropped": dups, "out_of_order_rows": reordered,
        "first": candles[0].ts if candles else None, "last": candles[-1].ts if candles else None,
        "gap_count": len(gaps), "missing_bars_unclassified": sum(g[2] for g in gaps),
        "largest_gaps": sorted(gaps, key=lambda g: -g[2])[:5],
        "assumptions": {"timeframe_seconds": tf, "naive_time_utc_offset_seconds": utc_offset_seconds,
                        "session_calendar": "not applied: gaps are unclassified (weekends/holidays/outages not distinguished)"},
        "raw_sha256": hashlib.sha256(raw).hexdigest(),
    }
    report["verdict"] = ("INVALID" if not candles else "CLEAN" if not (rejected or gaps or dups or reordered)
                         else "USABLE_WITH_WARNINGS")
    return candles, report


SCHEMA = [
    """CREATE TABLE IF NOT EXISTS lab_datasets(
        dataset_id TEXT PRIMARY KEY, symbol TEXT NOT NULL, provider TEXT NOT NULL, timeframe_seconds INTEGER NOT NULL,
        bars INTEGER NOT NULL, first_ts INTEGER NOT NULL, last_ts INTEGER NOT NULL, chunks INTEGER NOT NULL,
        raw_sha256 TEXT, source TEXT NOT NULL, quality_json TEXT NOT NULL, imported_at INTEGER NOT NULL, imported_by TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS lab_dataset_chunks(
        dataset_id TEXT NOT NULL, chunk_no INTEGER NOT NULL, first_ts INTEGER NOT NULL, last_ts INTEGER NOT NULL,
        n INTEGER NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(dataset_id, chunk_no))""",
    "CREATE TRIGGER IF NOT EXISTS lab_datasets_no_update BEFORE UPDATE ON lab_datasets BEGIN SELECT RAISE(ABORT,'datasets are immutable'); END",
    "CREATE TRIGGER IF NOT EXISTS lab_datasets_no_delete BEFORE DELETE ON lab_datasets BEGIN SELECT RAISE(ABORT,'datasets are immutable'); END",
    "CREATE TRIGGER IF NOT EXISTS lab_chunks_no_update BEFORE UPDATE ON lab_dataset_chunks BEGIN SELECT RAISE(ABORT,'dataset chunks are immutable'); END",
    "CREATE TRIGGER IF NOT EXISTS lab_chunks_no_delete BEFORE DELETE ON lab_dataset_chunks BEGIN SELECT RAISE(ABORT,'dataset chunks are immutable'); END",
    # Append-only recovery lineage: a stored chunk that fails its integrity check is never edited. A recovery row carries the
    # replacement payload plus the checksum/length/offset of the quarantined original. The dataset id (a content hash of every
    # candle) is still verified after assembly, so a wrong replacement cannot load, and the dataset identity (and any holdout
    # right attached to it) is unchanged. Rows are versioned so a faulty attempt is superseded by a later revision, never edited.
    """CREATE TABLE IF NOT EXISTS lab_dataset_chunk_recoveries(
        dataset_id TEXT NOT NULL, chunk_no INTEGER NOT NULL, revision INTEGER NOT NULL, payload TEXT NOT NULL,
        payload_sha256 TEXT NOT NULL, original_payload_sha256 TEXT NOT NULL, original_len INTEGER NOT NULL,
        corruption_json TEXT NOT NULL, created_at INTEGER NOT NULL, created_by TEXT NOT NULL,
        PRIMARY KEY(dataset_id, chunk_no, revision))""",
    "CREATE TRIGGER IF NOT EXISTS lab_recoveries_no_update BEFORE UPDATE ON lab_dataset_chunk_recoveries BEGIN SELECT RAISE(ABORT,'chunk recoveries are append-only'); END",
    "CREATE TRIGGER IF NOT EXISTS lab_recoveries_no_delete BEFORE DELETE ON lab_dataset_chunk_recoveries BEGIN SELECT RAISE(ABORT,'chunk recoveries are append-only'); END",
]


def _chunks(candles):
    out, cur, key = [], [], None
    for c in candles:
        k = c.ts // CHUNK_SECONDS
        if key is not None and k != key:
            out.append(cur)
            cur = []
        key = k
        cur.append(c)
    if cur:
        out.append(cur)
    return out


class DatasetStore:
    """backend: anything with query(sql, params) (SqliteD1 or RestD1)."""

    def __init__(self, backend):
        self.b = backend
        for sql in SCHEMA:
            backend.query(sql)

    def put(self, *, symbol, provider, tf, candles, report, source, now, by, max_chunks=500):
        """Idempotent and resumable. Returns {'dataset_id', 'written_chunks', 'complete'}; call again to continue."""
        if not candles:
            raise ImportError_("no bars")
        did = dataset_id(symbol, provider, tf, candles)
        chunks = _chunks(candles)
        have = {r["chunk_no"] for r in self.b.query("SELECT chunk_no FROM lab_dataset_chunks WHERE dataset_id=?", [did])}
        todo = [i for i in range(len(chunks)) if i not in have][:max_chunks]
        for i in todo:
            ch = chunks[i]
            payload = base64.b64encode(zlib.compress(json.dumps(_canon(ch), separators=(",", ":")).encode(), 9)).decode()
            self.b.query("INSERT OR IGNORE INTO lab_dataset_chunks VALUES (?,?,?,?,?,?)",
                         [did, i, ch[0].ts, ch[-1].ts, len(ch), payload])
        complete = len(have) + len(todo) >= len(chunks)
        if complete:  # the header row is written last: its presence means every chunk is there
            self.b.query("INSERT OR IGNORE INTO lab_datasets VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         [did, symbol, provider, tf, len(candles), candles[0].ts, candles[-1].ts, len(chunks),
                          report.get("raw_sha256"), source, json.dumps(report, sort_keys=True), now, by])
        return {"dataset_id": did, "written_chunks": len(todo), "complete": complete}

    def load(self, did):
        meta = self.b.query("SELECT * FROM lab_datasets WHERE dataset_id=?", [did])
        if not meta:
            raise ImportError_("dataset not found or incomplete")
        m = meta[0]
        out = []
        sup = {}
        for r in self.b.query("SELECT chunk_no, revision, payload, payload_sha256 FROM lab_dataset_chunk_recoveries "
                              "WHERE dataset_id=? ORDER BY revision", [did]):
            if hashlib.sha256(r["payload"].encode()).hexdigest() == r["payload_sha256"]:
                sup[r["chunk_no"]] = r["payload"]          # highest revision whose own checksum holds
        for r in self.b.query("SELECT chunk_no, payload FROM lab_dataset_chunks WHERE dataset_id=? ORDER BY chunk_no", [did]):
            payload = sup.get(r["chunk_no"], r["payload"])
            for ts, o, h, l, c in json.loads(zlib.decompress(base64.b64decode(payload))):
                out.append(SimpleNamespace(ts=ts, open=o, high=h, low=l, close=c))
        if dataset_id(m["symbol"], m["provider"], m["timeframe_seconds"], out) != did:
            raise ImportError_("dataset integrity check failed")
        m = dict(m)
        m["superseded_chunks"] = sorted(sup)
        return out, m


# ------------------------------------------------------------------ TradingView trade list
def parse_tv_trades(text, *, utc_offset_seconds):
    """Parse TradingView's 'List of trades' CSV export. The chart's time zone must be supplied (TradingView exports it
    without an offset). Returns (trades, report); trades use the same keys as quorum.pine results."""
    if len(text.encode()) > MAX_UPLOAD_BYTES:
        raise ImportError_("file too large")
    rd = csv.DictReader(io.StringIO(text))
    if not rd.fieldnames:
        raise ImportError_("empty file")
    names = {n.strip().lower(): n for n in rd.fieldnames}
    need = [k for k in ("trade #", "type") if k not in names]
    tcol = next((names[k] for k in ("date/time", "date and time", "time") if k in names), None)
    pcol = next((names[k] for n, k2 in [(0, 0)] for k in names if k.startswith("price")), None)
    if need or not tcol or not pcol:
        raise ImportError_("not a TradingView trade list (need Trade #, Type, Date/Time, Price)")
    legs = {}
    for r in rd:
        try:
            n = int(r[names["trade #"]])
            kind = r[names["type"]].strip().lower()
            ts = _parse_time(r[tcol], utc_offset_seconds)
            price = float(r[pcol].replace(",", ""))
        except (ValueError, KeyError, AttributeError):
            raise ImportError_("unparseable trade row") from None
        m = re.fullmatch(r"(entry|exit) (long|short)", kind)
        if not m:
            raise ImportError_(f"unknown trade type {kind!r}")
        legs.setdefault(n, {})[m.group(1)] = (ts, price, m.group(2))
    trades, open_ = [], 0
    for n in sorted(legs):
        e, x = legs[n].get("entry"), legs[n].get("exit")
        if not e:
            raise ImportError_(f"trade {n} has no entry")
        if not x:
            open_ += 1  # still open at export time: excluded from comparison, reported
            continue
        trades.append({"side": e[2], "entry_ts": e[0], "entry_price": e[1], "exit_ts": x[0], "exit_price": x[1]})
    return trades, {"trades": len(trades), "open_at_export": open_,
                    "assumptions": {"utc_offset_seconds": utc_offset_seconds},
                    "export_sha256": hashlib.sha256(text.encode()).hexdigest()}


MIN_PARITY_TRADES = 30


def parity_report(*, source, candles, tf, tv_trades, tv_report, dataset, price_tol=1e-6, time_tol=0, spread=0.0, inputs=None):
    """Compare the interpreter with a real TradingView export on the SAME bars. Only this function may produce the
    'EXTERNALLY_VERIFIED' status, and only for an all-trades match on at least MIN_PARITY_TRADES trades."""
    from .pine import run_pine, parity
    res = run_pine(source, candles, tf, inputs=inputs, spread=spread)
    first = tv_trades[0]["entry_ts"] if tv_trades else None
    last = max((t["exit_ts"] for t in tv_trades), default=None)
    # compare only inside the window the export covers (its first entry to its last exit)
    mine = [t for t in res.trades if first is not None and t["entry_ts"] >= first and t["exit_ts"] <= last]
    p = parity(mine, tv_trades, price_tol=price_tol, time_tol=time_tol)
    if not tv_trades:
        status = "NO_EXTERNAL_DATA"
    elif p["ok"] and len(tv_trades) >= MIN_PARITY_TRADES:
        status = "EXTERNALLY_VERIFIED"
    elif p["ok"]:
        status = "MATCH_BUT_TOO_FEW_TRADES"
    else:
        status = "MISMATCH"
    return {"status": status, "compared": p["compared"], "differences": p["differences"],
            "source_sha256": hashlib.sha256(source.encode()).hexdigest(), "dataset_id": dataset,
            "tv_export_sha256": tv_report["export_sha256"], "tolerances": {"price": price_tol, "time_seconds": time_tol},
            "caveat": "Valid only if the candles are the same feed, timeframe and session as the TradingView chart that produced the export."}
