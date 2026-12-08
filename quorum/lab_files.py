"""Runner side of the chunked data uploads (cloud/lab.mjs `/api/lab/file/*`).

The Worker only stores verified pieces. Here the whole file is re-assembled, its SHA-256 and size re-checked against what the
owner declared, parsed under the declared (never guessed) timezone, and recorded with provenance. A candle file becomes an
immutable dataset plus a qualification report; a trade list becomes an immutable trade-list record. Anything unusable is
REJECTED with a reason, and the rejected file's pieces are kept (not silently discarded) until the owner aborts or the
stale-upload sweep runs. Fixture uploads (symbol FIXTURE_*) are labelled and can never match a real research target.
"""
from __future__ import annotations

import base64
import hashlib
import json

from .data_import import DatasetStore, ImportError_, parse_candles_csv, parse_tv_trades
from .data_qualification import assess

STALE_SECONDS = 86400


class FileRejected(ValueError):
    pass


def assemble(backend, row):
    """Reassemble the pieces and verify them against the declared size and SHA-256. Never trusts the Worker's checks alone."""
    chunks = backend.query("SELECT chunk_no, bytes, sha256, data FROM lab_file_chunks WHERE file_id=? ORDER BY chunk_no", [row["file_id"]])
    if [c["chunk_no"] for c in chunks] != list(range(row["chunk_count"])):
        raise FileRejected("pieces missing or duplicated")
    parts = []
    for c in chunks:
        raw = base64.b64decode(c["data"], validate=True)
        if len(raw) != c["bytes"] or hashlib.sha256(raw).hexdigest() != c["sha256"]:
            raise FileRejected(f"piece {c['chunk_no']} is corrupt")
        parts.append(raw)
    blob = b"".join(parts)
    if len(blob) != row["size_bytes"]:
        raise FileRejected("size differs from the declared size")
    if hashlib.sha256(blob).hexdigest() != row["sha256"]:
        raise FileRejected("SHA-256 differs from the declared hash")
    return blob


def import_file(backend, conn, row, now):
    """Process one PENDING_VALIDATION file. Returns a result dict; writes go through `conn` (fenced) so a stale worker cannot commit."""
    fid = row["file_id"]
    meta = json.loads(row["meta_json"] or "{}")
    fixture = bool(row["fixture"])

    def reject(reason):
        conn.execute("UPDATE lab_files SET status='REJECTED',reason=?,finished_at=? WHERE file_id=?", (reason[:300], now, fid))
        conn.commit()
        return {"status": "REJECTED", "reason": reason[:200]}

    try:
        blob = assemble(backend, row)
        text = blob.decode("utf-8-sig")        # strict: undecodable bytes are a rejection, not a replacement
    except (FileRejected, UnicodeDecodeError, ValueError) as e:
        return reject(f"file check failed: {e}")
    off = row["utc_offset_seconds"]
    try:
        if row["kind"] == "CANDLES":
            candles, rep = parse_candles_csv(text, tf=row["timeframe_seconds"], utc_offset_seconds=off)
            if not candles:
                return reject("no usable bars")
            provider = ("FIXTURE_" if fixture else "") + row["provider"] + "_" + (row["price_convention"] or "unknown").upper()
            qual = assess(candles, row["symbol"], provider, row["timeframe_seconds"], now)
            rep.update({"upload_file_id": fid, "filename": row["filename"], "price_convention": row["price_convention"],
                        "declared_utc_offset_seconds": off, "metadata": meta, "fixture": fixture, "qualification": qual,
                        "calendar_note": "no certified session calendar for this provider: every gap needs evidence"})
            store = DatasetStore(backend)
            res = store.put(symbol=row["symbol"], provider=provider, tf=row["timeframe_seconds"], candles=candles, report=rep,
                            source="upload:" + fid, now=now, by="owner")
            conn.execute("INSERT OR REPLACE INTO lab_quality_reports VALUES (?,?,?,?)",
                         (f"dataset:{res['dataset_id']}", now // 3600, json.dumps(qual, sort_keys=True), now))
            conn.execute("UPDATE lab_files SET status='IMPORTED',dataset_id=?,reason=?,finished_at=? WHERE file_id=?",
                         (res["dataset_id"], f"{qual['verdict']}: {qual['reason']}", now, fid))
            conn.execute("DELETE FROM lab_file_chunks WHERE file_id=?", (fid,))
            conn.commit()
            return {"status": "IMPORTED", "dataset_id": res["dataset_id"], "verdict": qual["verdict"], "bars": len(candles)}
        if row["kind"] == "TRADES":
            trades, rep = parse_tv_trades(text, utc_offset_seconds=off)
            conn.execute("INSERT OR IGNORE INTO lab_trade_lists VALUES (?,?,?,?,?,?,?,?,?,?)",
                         (fid, row["symbol"], row["provider"], len(trades), rep["open_at_export"], row["sha256"], off, int(fixture),
                          json.dumps(trades, separators=(",", ":")), now))
            conn.execute("UPDATE lab_files SET status='IMPORTED',reason=?,finished_at=? WHERE file_id=?",
                         (f"{len(trades)} closed trades; {rep['open_at_export']} open at export", now, fid))
            conn.execute("DELETE FROM lab_file_chunks WHERE file_id=?", (fid,))
            conn.commit()
            return {"status": "IMPORTED", "trades": len(trades)}
        return reject("unsupported kind")
    except ImportError_ as e:
        return reject(str(e))


def sweep_stale(backend, conn, now):
    """Uploads left UPLOADING for more than a day are aborted and their pieces freed (the budget must not leak).
    Idempotent plain SQL, so it needs no job fence; `conn` is accepted for symmetry and unused."""
    stale = backend.query("SELECT file_id FROM lab_files WHERE status='UPLOADING' AND created_at<?", [now - STALE_SECONDS])
    for r in stale:
        backend.query("UPDATE lab_files SET status='ABORTED',reason='stale upload',finished_at=? WHERE file_id=?", [now, r["file_id"]])
        backend.query("DELETE FROM lab_file_chunks WHERE file_id=?", [r["file_id"]])
    return len(stale)
