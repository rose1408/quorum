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


class SqliteD1:
    def __init__(self, path=":memory:"):
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.reads = 0
        self.writes = 0

    def query(self, sql, params=()):
        cur = self.db.execute(sql, tuple(params))
        rows = [dict(r) for r in cur.fetchall()] if cur.description else []
        self.db.commit()
        self.reads += len(rows)
        self.writes += max(cur.rowcount, 0)
        return rows

    def close(self):
        self.db.close()


class RestD1:
    def __init__(self, account_id, database_id, token, opener=urllib.request.urlopen):
        self._url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/d1/database/{database_id}/query"
        self._token = token
        self._open = opener
        self.reads = 0
        self.writes = 0

    def query(self, sql, params=()):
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
