"""Persistent prospective paper testing for Pine research candidates (Stage 5). Advisory only: no orders, no broker.

A candidate that passed the lab's gates is frozen at a timestamp. From then on every new closed bar is replayed through the
interpreter (deterministic, so replay equals continuous operation) and only trades that ENTER strictly after the freeze count.
Observed trades are stored append-only. If history before the freeze is ever revised, or a replay disagrees with a stored
trade, the watch halts and the candidate is rejected: evidence that cannot be reproduced is not evidence.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3

from .agents.data_quality import DataQualityAgent
from .pine import parse
from .pine_lab import metrics, evaluate, jsonable, positions, STRESS_SPREAD_MULT
from .research_ledger import MIN_PROSPECTIVE_TRADES

MAX_DRAWDOWN = 0.08       # cumulative-return drawdown that halts a watch
MAX_LOSS_STREAK = 6
SCHEMA = """
CREATE TABLE IF NOT EXISTS pp_watch(
  artifact_id TEXT PRIMARY KEY, symbol TEXT NOT NULL, provider TEXT NOT NULL, timeframe INTEGER NOT NULL,
  spread REAL NOT NULL, frozen_at INTEGER NOT NULL, history_hash TEXT NOT NULL, calendar_version TEXT,
  session_market INTEGER NOT NULL, state TEXT NOT NULL, reason TEXT, last_ts INTEGER, last_issue TEXT, updated INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS pp_trades(
  artifact_id TEXT NOT NULL, entry_ts INTEGER NOT NULL, exit_ts INTEGER NOT NULL, side TEXT NOT NULL,
  entry_price REAL NOT NULL, exit_price REAL NOT NULL, ret REAL NOT NULL, stress_ret REAL NOT NULL,
  PRIMARY KEY(artifact_id, entry_ts));
CREATE TRIGGER IF NOT EXISTS pp_trades_no_update BEFORE UPDATE ON pp_trades BEGIN SELECT RAISE(ABORT,'prospective trades are append-only'); END;
CREATE TRIGGER IF NOT EXISTS pp_trades_no_delete BEFORE DELETE ON pp_trades BEGIN SELECT RAISE(ABORT,'prospective trades are append-only'); END;
"""


def _hash(candles):
    return hashlib.sha256(json.dumps([(c.ts, c.open, c.high, c.low, c.close) for c in candles]).encode()).hexdigest()


class PaperWatch:
    def __init__(self, db: sqlite3.Connection, ledger, store):
        self.db, self.ledger, self.store = db, ledger, store
        db.executescript(SCHEMA)

    def _instrument(self, artifact_id):
        """Owner-supplied instrument metadata recorded with the strategy at registration (never guessed)."""
        return json.loads(self.store.load(artifact_id).manifest_json).get("settings", {}).get("instrument")

    def _program(self, artifact_id):
        manifest = json.loads(self.store.load(artifact_id).manifest_json)
        if manifest["language"] != "pine":
            raise ValueError("only Pine candidates can be watched")
        return parse(manifest["source"])

    def start(self, artifact_id, candles, *, now, spread, calendar_version=None, session_market=False):
        if self.ledger.state(artifact_id) != "STRESS_TESTED":
            raise ValueError("only a candidate that passed the research gates (STRESS_TESTED) can start prospective testing")
        manifest = json.loads(self.store.load(artifact_id).manifest_json)
        tf_ = manifest["timeframe"]
        history = [c for c in candles if c.ts + tf_ <= now]   # only bars that had closed at the freeze
        if not history:
            raise ValueError("no history at freeze time")
        if session_market and calendar_version is None:
            raise ValueError("a session market needs a recorded calendar version")
        self.ledger.advance(artifact_id, "PROSPECTIVE_TESTING",
                            {"frozen_at": now, "data_end": history[-1].ts, "session_calendar_version": calendar_version,
                             "always_open": not session_market}, now=now)
        self.db.execute("INSERT INTO pp_watch VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (artifact_id, manifest["symbol"], manifest["provider"], manifest["timeframe"], spread, now, _hash(history),
                         calendar_version, int(session_market), "ACTIVE", None, history[-1].ts, None, now))
        self.db.commit()

    def status(self, artifact_id):
        row = self.db.execute("SELECT state,reason,frozen_at,last_ts,last_issue FROM pp_watch WHERE artifact_id=?", (artifact_id,)).fetchone()
        n = self.db.execute("SELECT COUNT(*) FROM pp_trades WHERE artifact_id=?", (artifact_id,)).fetchone()[0]
        return None if row is None else dict(zip(("state", "reason", "frozen_at", "last_ts", "last_issue"), row), trades=n)

    def _halt(self, artifact_id, reason, now, detail):
        self.db.execute("UPDATE pp_watch SET state='HALTED',reason=?,updated=? WHERE artifact_id=?", (reason, now, artifact_id))
        self.ledger.reject(artifact_id, reason, detail, now=now)
        self.db.commit()
        return "HALTED"

    def step(self, artifact_id, candles, *, now):
        w = self.db.execute("SELECT symbol,provider,timeframe,spread,frozen_at,history_hash,session_market,state FROM pp_watch WHERE artifact_id=?",
                            (artifact_id,)).fetchone()
        if w is None:
            raise KeyError(artifact_id)
        symbol, provider, tf, spread, frozen, hist_hash, session, state = w
        if state not in ("ACTIVE", "REVIEW_ELIGIBLE"):      # HALTED and SUSPENDED are terminal; an eligible watch keeps being observed
            return state
        eligible = state == "REVIEW_ELIGIBLE"
        closed = [c for c in candles if c.ts + tf <= now]          # only fully closed bars
        if _hash([c for c in closed if c.ts + tf <= frozen]) != hist_hash:
            return self._halt(artifact_id, "HISTORY_REVISED", now, {"frozen_at": frozen})
        fresh = [c for c in closed if c.ts > frozen]
        report = DataQualityAgent(session_market=bool(session)).check(closed)
        if not report.ok:
            self.db.execute("UPDATE pp_watch SET last_issue=?,updated=? WHERE artifact_id=?", ("; ".join(report.issues)[:300], now, artifact_id))
            self.db.commit()
            return "PAUSED_DATA_QUALITY"   # fail closed: no new evidence while the data is doubtful
        parsed = self._program(artifact_id)
        # Whole positions only: the exit fragments of one entry are one prospective trade, and a position still partly open waits.
        base = positions(evaluate(parsed, closed, tf, spread=spread, instrument=self._instrument(artifact_id))[0])
        stress = positions(evaluate(parsed, closed, tf, spread=spread * STRESS_SPREAD_MULT, instrument=self._instrument(artifact_id))[0])
        stress_by_entry = {t["entry_ts"]: t for t in stress}
        observed = [t for t in base if t["entry_ts"] > frozen]
        stored = {r[0]: r for r in self.db.execute("SELECT entry_ts,exit_ts,exit_price FROM pp_trades WHERE artifact_id=?", (artifact_id,))}
        for t in observed:
            old = stored.get(t["entry_ts"])
            if old is not None and (old[1], old[2]) != (t["exit_ts"], t["exit_price"]):
                return self._halt(artifact_id, "REPLAY_MISMATCH", now, {"entry_ts": t["entry_ts"]})
            if old is None:
                s = stress_by_entry.get(t["entry_ts"])
                self.db.execute("INSERT INTO pp_trades VALUES (?,?,?,?,?,?,?,?)",
                                (artifact_id, t["entry_ts"], t["exit_ts"], t["side"], t["entry_price"], t["exit_price"], t["ret"],
                                 s["ret"] if s else t["ret"]))
        rows = self.db.execute("SELECT ret,stress_ret,entry_ts FROM pp_trades WHERE artifact_id=? ORDER BY entry_ts", (artifact_id,)).fetchall()
        self.db.execute("UPDATE pp_watch SET last_ts=?,last_issue=NULL,updated=? WHERE artifact_id=?", (closed[-1].ts if closed else frozen, now, artifact_id))
        m = metrics([{"ret": r[0]} for r in rows])
        streak = 0
        for r in reversed(rows):
            if r[0] < 0:
                streak += 1
            else:
                break
        deteriorated = m["max_drawdown"] >= MAX_DRAWDOWN or streak >= MAX_LOSS_STREAK or (m["trades"] >= 10 and m["avg"] <= 0)
        if eligible:
            # Eligibility is never permanent: the same deterioration tests, plus a non-positive net or stress net, withdraw it. The research ledger is
            # append-only and keeps the REVIEW_ELIGIBLE record; the effective status is pp_watch.state, which every dashboard and notice reads.
            sm = metrics([{"ret": r[1]} for r in rows])
            if deteriorated or m["net"] <= 0 or sm["net"] <= 0:
                detail = {**jsonable(m), "stress_net": sm["net"], "loss_streak": streak}
                self.db.execute("UPDATE pp_watch SET state='SUSPENDED',reason='ELIGIBILITY_WITHDRAWN',updated=? WHERE artifact_id=?", (now, artifact_id))
                self.ledger.record_experiment(artifact_id, "eligibility_withdrawn", "SUSPENDED", detail, now=now)
                self.db.commit()
                return "SUSPENDED"
            self.db.commit()
            return "REVIEW_ELIGIBLE"
        if deteriorated:
            return self._halt(artifact_id, "PROSPECTIVE_HALT", now, {**jsonable(m), "loss_streak": streak})
        if m["trades"] >= MIN_PROSPECTIVE_TRADES:
            sm = metrics([{"ret": r[1]} for r in rows])
            if m["net"] > 0 and sm["net"] > 0:
                self.ledger.advance(artifact_id, "REVIEW_ELIGIBLE",
                                    {"first_observation_ts": rows[0][2], "trades": m["trades"], "net_r": m["net"],
                                     "stress_net_r": sm["net"], "halt": False, "human_review_required": True}, now=now)
                self.db.execute("UPDATE pp_watch SET state='REVIEW_ELIGIBLE',updated=? WHERE artifact_id=?", (now, artifact_id))
                self.db.commit()
                return "REVIEW_ELIGIBLE"
            return self._halt(artifact_id, "PROSPECTIVE_NOT_POSITIVE", now, {"net": m["net"], "stress_net": sm["net"]})
        self.db.commit()
        return "ACTIVE"
