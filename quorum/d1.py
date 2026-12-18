"""Minimal D1 access for the research runner: REST (production) or SQLite (tests/local), same interface.

query(sql, params) -> list of dict rows. Counts rows read/written so the runner can honour a daily budget.
Only the standard library is used (urllib); the API token is never logged.
"""
from __future__ import annotations
import json, sqlite3, urllib.request, urllib.error


class D1Error(Exception):
    pass


class D1QuotaError(D1Error):
    pass


def quote(v):
    """SQL literal for inlining statements into one atomic multi-statement request (D1 REST rolls the whole request back on error)."""
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        if v != v or v in (float("inf"), float("-inf")):
            raise D1Error("non-finite number")
        # Exact doubles without relying on SQLite's decimal-text parser (not correctly rounded on every platform, e.g. MSVC
        # builds): v = n/d with d a power of two, evaluated by IEEE division, which is exact for such a ratio.
        n, d = v.as_integer_ratio()
        if abs(n) < 2**53 and d <= 2**62:
            return f"({n}*1.0/{d})" if d > 1 else f"({n}*1.0)"
        return repr(v)
    if isinstance(v, bytes):
        return "x'" + v.hex() + "'"
    if isinstance(v, str):
        if "\x00" in v:
            raise D1Error("NUL in text")
        return "'" + v.replace("'", "''") + "'"
    raise D1Error("unsupported parameter type")


def render(sql, params):
    parts = sql.split("?")
    if len(parts) - 1 != len(params):
        raise D1Error("parameter count mismatch")
    out = parts[0]
    for p, rest in zip(params, parts[1:]):
        out += quote(p) + rest
    return out


class Row(tuple):
    """Row addressable by name or position and equal to a plain tuple, like sqlite3.Row/tuple rows."""
    def __new__(cls, mapping):
        r = super().__new__(cls, tuple(mapping.values()))
        r._names = tuple(mapping.keys())
        return r

    def __getitem__(self, k):
        return tuple.__getitem__(self, self._names.index(k)) if isinstance(k, str) else tuple.__getitem__(self, k)

    def keys(self):
        return list(self._names)


class Cursor:
    def __init__(self, rows, rowcount=-1):
        self._rows = [Row(r) for r in rows]
        self.rowcount = rowcount

    def __iter__(self):
        return iter(self.fetchall())

    def fetchone(self):
        return self._rows.pop(0) if self._rows else None

    def fetchall(self):
        rows, self._rows = self._rows, []
        return rows


def split_script(script):
    """Split on ';' outside quotes and outside CREATE TRIGGER ... BEGIN ... END blocks."""
    stmts, cur, q, depth, i = [], [], None, 0, 0
    text = script
    while i < len(text):
        c = text[i]
        if q:
            cur.append(c)
            if c == q:
                q = None
        elif c in "'\"":
            q = c
            cur.append(c)
        elif c == ";" and depth == 0:
            s = "".join(cur).strip()
            if s:
                stmts.append(s)
            cur = []
        else:
            cur.append(c)
            tail = "".join(cur).upper()
            if tail.endswith("BEGIN") and (len(tail) == 5 or not (tail[-6].isalnum() or tail[-6] == "_")):
                depth += 1
            elif tail.endswith("END") and depth and (len(tail) == 3 or not (tail[-4].isalnum() or tail[-4] == "_")):
                depth -= 1
        i += 1
    s = "".join(cur).strip()
    if s:
        stmts.append(s)
    return stmts


_READ = ("SELECT", "PRAGMA", "WITH")


class D1Connection:
    """sqlite3.Connection-compatible subset (execute/executescript/commit/rollback) over any backend with query(sql, params).

    Writes are buffered and sent as ONE atomic request at commit(); a read first flushes pending writes (so read-after-write
    works, and atomicity covers each run of consecutive writes). Production backend: RestD1. Local/tests: SqliteD1.
    """
    def __init__(self, backend):
        self.backend = backend
        self._pending = []

    def execute(self, sql, params=()):
        head = sql.lstrip().split(None, 1)[0].upper() if sql.strip() else ""
        if head in _READ:
            self.commit()
            return Cursor(self.backend.query(sql, params))
        self._pending.append(render(sql, tuple(params)))
        return Cursor([], rowcount=1)

    def executescript(self, script):
        self._pending.extend(split_script(script))
        self.commit()

    def commit(self):
        if self._pending:
            stmts, self._pending = self._pending, []
            self.backend.query(";\n".join(stmts), ())

    def rollback(self):
        self._pending = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type:
            self.rollback()
        else:
            self.commit()
        return False

    def close(self):
        self.commit()
        closer = getattr(self.backend, "close", None)
        if closer:
            closer()


class SqliteD1:
    calls = 0   # class default so subclasses and test doubles that skip __init__ still count
    def __init__(self, path=":memory:"):
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.reads = 0
        self.writes = 0
        self.calls = 0

    def query(self, sql, params=()):
        self.calls += 1
        if not params and sql.count(";") > 0 and len(split_script(sql)) > 1:
            self.db.execute("BEGIN")
            try:
                for st in split_script(sql):
                    self.db.execute(st)
                self.db.execute("COMMIT")
            except Exception:
                self.db.execute("ROLLBACK")
                raise
            return []
        cur = self.db.execute(sql, tuple(params))
        rows = [dict(r) for r in cur.fetchall()] if cur.description else []
        self.reads += len(rows)
        self.writes += max(cur.rowcount, 0)
        return rows

    def close(self):
        self.db.close()


class RestD1:
    calls = 0
    def __init__(self, account_id, database_id, token, opener=urllib.request.urlopen):
        self._url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/d1/database/{database_id}/query"
        self._token = token
        self._open = opener
        self.reads = 0
        self.writes = 0
        self.calls = 0

    def query(self, sql, params=()):
        self.calls += 1
        req = urllib.request.Request(
            self._url, data=json.dumps({"sql": sql, "params": list(params)}).encode(),
            headers={"Authorization": "Bearer " + self._token, "Content-Type": "application/json"}, method="POST")
        try:
            with self._open(req, timeout=30) as r:
                body = json.loads(r.read())
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8", "ignore").replace(self._token, "[redacted]")[:200]
            if "limit" in raw.lower() and ("read" in raw.lower() or "written" in raw.lower() or "free tier" in raw.lower()):
                raise D1QuotaError("D1_QUOTA_EXCEEDED") from None
            raise D1Error(f"D1_HTTP_{e.code}") from None
        if not body.get("success"):
            raise D1Error("D1_FAILED")
        res = body["result"][0]
        meta = res.get("meta", {})
        self.reads += int(meta.get("rows_read") or 0)
        self.writes += int(meta.get("rows_written") or 0)
        return res.get("results", [])
