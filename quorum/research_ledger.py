"""Persistent research evidence model (Stage 3.2/3.3). Research only: no orders, no promotion.

Everything here is append-only (SQLite triggers refuse UPDATE and DELETE on evidence tables), so a past
experiment, a rejected strategy or a consumed holdout cannot be rewritten or quietly retried.

Pipeline for one strategy artifact (see evolution.py for immutable artifacts):
  DRAFT -> VALIDATED -> BACKTESTED -> STRESS_TESTED -> PROSPECTIVE_TESTING -> REVIEW_ELIGIBLE
  any state -> REJECTED (terminal). REVIEW_ELIGIBLE means "a human may consider a supervised demo", nothing more.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3

STATES = ("DRAFT", "VALIDATED", "BACKTESTED", "STRESS_TESTED", "PROSPECTIVE_TESTING", "REVIEW_ELIGIBLE")
TERMINAL = "REJECTED"
MIN_PROSPECTIVE_TRADES = 20

SCHEMA = """
CREATE TABLE IF NOT EXISTS rl_datasets(
  id TEXT PRIMARY KEY, symbol TEXT NOT NULL, provider TEXT NOT NULL, timeframe INTEGER NOT NULL,
  first_ts INTEGER NOT NULL, last_ts INTEGER NOT NULL, bars INTEGER NOT NULL,
  calendar_version TEXT, source TEXT NOT NULL, created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS rl_states(
  seq INTEGER PRIMARY KEY AUTOINCREMENT, artifact_id TEXT NOT NULL, root_id TEXT NOT NULL,
  state TEXT NOT NULL, at INTEGER NOT NULL, evidence TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS rl_holdouts(
  seq INTEGER PRIMARY KEY AUTOINCREMENT, root_id TEXT NOT NULL, artifact_id TEXT NOT NULL,
  symbol TEXT NOT NULL, provider TEXT NOT NULL, timeframe INTEGER NOT NULL,
  start_ts INTEGER NOT NULL, end_ts INTEGER NOT NULL, dataset_id TEXT NOT NULL, at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS rl_experiments(
  seq INTEGER PRIMARY KEY AUTOINCREMENT, artifact_id TEXT NOT NULL, kind TEXT NOT NULL,
  outcome TEXT NOT NULL, dataset_id TEXT, at INTEGER NOT NULL, detail TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS rl_rejections(
  seq INTEGER PRIMARY KEY AUTOINCREMENT, artifact_id TEXT NOT NULL, reason TEXT NOT NULL,
  at INTEGER NOT NULL, detail TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS rl_identity(
  seq INTEGER PRIMARY KEY AUTOINCREMENT, artifact_id TEXT NOT NULL UNIQUE, engine TEXT NOT NULL, fp_version TEXT NOT NULL,
  semantic_fp TEXT, source_sha256 TEXT NOT NULL, lineage_root TEXT NOT NULL, relation TEXT NOT NULL, linked_to TEXT, at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS rl_identity_fp ON rl_identity(fp_version, semantic_fp);
CREATE TABLE IF NOT EXISTS rl_reservations(
  seq INTEGER PRIMARY KEY AUTOINCREMENT, token TEXT NOT NULL UNIQUE, engine TEXT NOT NULL, artifact_id TEXT NOT NULL, lineage_root TEXT NOT NULL,
  symbol TEXT NOT NULL, provider TEXT NOT NULL, timeframe INTEGER NOT NULL, start_ts INTEGER NOT NULL, end_ts INTEGER NOT NULL, at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS rl_exp_claims(
  seq INTEGER PRIMARY KEY AUTOINCREMENT, exp_key TEXT NOT NULL, token TEXT NOT NULL UNIQUE, phase TEXT NOT NULL, engine TEXT NOT NULL,
  artifact_id TEXT NOT NULL, at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS rl_exp_claims_key ON rl_exp_claims(exp_key, seq);
"""
APPEND_ONLY = ("rl_datasets", "rl_states", "rl_holdouts", "rl_experiments", "rl_rejections", "rl_identity", "rl_reservations", "rl_exp_claims")


class ResearchError(ValueError):
    """A rule of the research process was violated; the attempt is recorded where possible."""


def _json(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)


class ResearchLedger:
    def __init__(self, connection: sqlite3.Connection):
        self.db = connection
        self.db.executescript(SCHEMA)
        for table in APPEND_ONLY:
            for verb in ("UPDATE", "DELETE"):
                self.db.execute(
                    f"CREATE TRIGGER IF NOT EXISTS {table}_no_{verb.lower()} BEFORE {verb} ON {table} "
                    f"BEGIN SELECT RAISE(ABORT,'research evidence is append-only'); END")

    # ---- dataset provenance -------------------------------------------------------------------
    def register_dataset(self, *, symbol, provider, timeframe, candles, source, now,
                         calendar_version=None) -> str:
        """Identify a dataset by the hash of its exact bars plus market, provider, timeframe, calendar."""
        rows = [(int(c.ts), c.open, c.high, c.low, c.close) for c in candles]
        if not rows or any(b[0] <= a[0] for a, b in zip(rows, rows[1:])):
            raise ResearchError("dataset must be non-empty and strictly chronological")
        ident = hashlib.sha256(_json([symbol, provider, timeframe, calendar_version, rows]).encode()).hexdigest()
        self.db.execute("INSERT OR IGNORE INTO rl_datasets VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (ident, symbol, provider, timeframe, rows[0][0], rows[-1][0], len(rows),
                         calendar_version, source, now))
        return ident

    def dataset(self, dataset_id):
        row = self.db.execute("SELECT symbol,provider,timeframe,first_ts,last_ts,bars,calendar_version,source "
                              "FROM rl_datasets WHERE id=?", (dataset_id,)).fetchone()
        if row is None:
            raise ResearchError("unknown dataset")
        keys = ("symbol", "provider", "timeframe", "first_ts", "last_ts", "bars", "calendar_version", "source")
        return dict(zip(keys, row))

    # ---- lifecycle ----------------------------------------------------------------------------
    def state(self, artifact_id):
        row = self.db.execute("SELECT state FROM rl_states WHERE artifact_id=? ORDER BY seq DESC LIMIT 1",
                              (artifact_id,)).fetchone()
        return row[0] if row else None

    def _history(self, artifact_id):
        return [(s, json.loads(e)) for s, e in self.db.execute(
            "SELECT state,evidence FROM rl_states WHERE artifact_id=? ORDER BY seq", (artifact_id,))]

    def open(self, artifact_id, *, root_id=None, now):
        """Start tracking an immutable artifact at DRAFT. root_id is the original uploaded baseline."""
        if self.state(artifact_id) is not None:
            raise ResearchError("artifact already tracked")
        self.db.execute("INSERT INTO rl_states(artifact_id,root_id,state,at,evidence) VALUES (?,?,?,?,?)",
                        (artifact_id, root_id or artifact_id, "DRAFT", now, "{}"))

    def register_identity(self, artifact_id, *, source_sha256, semantic_fp, now, engine="lab", fp_version="sfp-1", new_root=None):
        """Record exact and normalized identity once per artifact and return its lineage. A normalized match (same fingerprint version) links the new artifact to the
        EARLIEST lineage so rejection history, holdout use and trial counts are shared. A match is evidence of structural similarity only: relation SEMANTIC_MATCH
        means 'flagged, not proven equivalent'; nothing is rejected, merged or deleted. The link is decided inside one INSERT...SELECT, so concurrent registrations
        cannot create two lineages for one fingerprint."""
        self.db.execute(
            "INSERT OR IGNORE INTO rl_identity(artifact_id,engine,fp_version,semantic_fp,source_sha256,lineage_root,relation,linked_to,at) "
            "SELECT ?,?,?,?,?, COALESCE((SELECT lineage_root FROM rl_identity WHERE fp_version=? AND semantic_fp=? AND ? IS NOT NULL ORDER BY seq LIMIT 1), ?), "
            "CASE WHEN ? IS NULL THEN 'EXACT_ONLY' WHEN EXISTS(SELECT 1 FROM rl_identity WHERE fp_version=? AND semantic_fp=?) THEN 'SEMANTIC_MATCH' ELSE 'NEW' END, "
            "(SELECT artifact_id FROM rl_identity WHERE fp_version=? AND semantic_fp=? AND ? IS NOT NULL ORDER BY seq LIMIT 1), ?",
            (artifact_id, engine, fp_version, semantic_fp, source_sha256, fp_version, semantic_fp, semantic_fp, new_root or artifact_id,
             semantic_fp, fp_version, semantic_fp, fp_version, semantic_fp, semantic_fp, now))
        return self.identity(artifact_id)

    def identity(self, artifact_id):
        row = self.db.execute("SELECT engine,fp_version,semantic_fp,source_sha256,lineage_root,relation,linked_to FROM rl_identity WHERE artifact_id=?",
                              (artifact_id,)).fetchone()
        if row is None:
            return None
        d = dict(zip(("engine", "fp_version", "semantic_fp", "source_sha256", "lineage_root", "relation", "linked_to"), row))
        d["same_source_sha"] = bool(d["linked_to"]) and self.db.execute(
            "SELECT 1 FROM rl_identity WHERE artifact_id=? AND source_sha256=?", (d["linked_to"], d["source_sha256"])).fetchone() is not None
        return d

    def lineage_accounting(self, lineage_root):
        """Multiple-testing accounting for one lineage: distinct hypotheses (fingerprints), artifacts, experiments, rejections, spent holdouts."""
        q = lambda sql, *a: self.db.execute(sql, a).fetchone()[0]
        return {"lineage_root": lineage_root,
                "artifacts": q("SELECT COUNT(*) FROM rl_identity WHERE lineage_root=?", lineage_root),
                "distinct_hypotheses": q("SELECT COUNT(DISTINCT COALESCE(semantic_fp,source_sha256)) FROM rl_identity WHERE lineage_root=?", lineage_root),
                "experiments": q("SELECT COUNT(*) FROM rl_experiments WHERE artifact_id IN (SELECT artifact_id FROM rl_identity WHERE lineage_root=?) "
                                 "OR artifact_id IN (SELECT artifact_id FROM rl_states WHERE root_id=?)", lineage_root, lineage_root),
                "rejections": q("SELECT COUNT(*) FROM rl_rejections WHERE artifact_id IN (SELECT artifact_id FROM rl_states WHERE root_id=?)", lineage_root),
                "holdouts_spent": q("SELECT COUNT(*) FROM rl_holdouts WHERE root_id=?", lineage_root)}

    def _root(self, artifact_id):
        row = self.db.execute("SELECT root_id FROM rl_states WHERE artifact_id=? LIMIT 1", (artifact_id,)).fetchone()
        if row is None:
            raise ResearchError("artifact is not tracked")
        return row[0]

    def advance(self, artifact_id, to_state, evidence, *, now):
        current = self.state(artifact_id)
        if current is None:
            raise ResearchError("artifact is not tracked")
        if current == TERMINAL:
            raise ResearchError("rejected strategies cannot be revived; create a new version")
        if to_state not in STATES or STATES.index(to_state) != STATES.index(current) + 1:
            raise ResearchError(f"illegal transition {current} -> {to_state}")
        self._gate(artifact_id, to_state, evidence, now)
        self.db.execute("INSERT INTO rl_states(artifact_id,root_id,state,at,evidence) VALUES (?,?,?,?,?)",
                        (artifact_id, self._root(artifact_id), to_state, now, _json(evidence)))

    def _gate(self, artifact_id, to_state, ev, now):
        def need(cond, msg):
            if not cond:
                raise ResearchError(msg)
        if to_state in ("STRESS_TESTED", "PROSPECTIVE_TESTING", "REVIEW_ELIGIBLE"):
            from . import governance
            try:
                promo = governance.promotion_permission(self.db, artifact_id)
            except Exception as exc:
                raise ResearchError("GOVERNANCE_UNAVAILABLE: promotion refused because shared governance could not be consulted") from exc
            need(promo["allowed"], f"{promo['code']}: {promo['message']}")
        if to_state == "VALIDATED":
            need(ev.get("parser_ok") is True and ev.get("parity_ok") is True,
                 "validation needs a clean parse and verified signal parity")
        elif to_state == "BACKTESTED":
            d = self.dataset(ev.get("training_dataset", ""))
            need(ev.get("net_r") is not None and ev.get("trades", 0) > 0, "backtest evidence missing")
            ev["_train_end"] = d["last_ts"]
        elif to_state == "STRESS_TESTED":
            need(ev.get("stress_net_r") is not None, "stress evidence missing")
            need(self.db.execute("SELECT 1 FROM rl_holdouts WHERE artifact_id=?", (artifact_id,)).fetchone(),
                 "holdout must be consumed through consume_holdout before stress testing is recorded")
        elif to_state == "PROSPECTIVE_TESTING":
            need(isinstance(ev.get("frozen_at"), int) and ev["frozen_at"] <= now, "freeze timestamp required")
            need(ev.get("data_end", 0) <= ev["frozen_at"], "frozen data may not extend past the freeze")
            need(ev.get("session_calendar_version") is not None or ev.get("always_open") is True,
                 "record the session calendar version (or always_open for 24/7 markets)")
        elif to_state == "REVIEW_ELIGIBLE":
            frozen = next((e["frozen_at"] for s, e in self._history(artifact_id) if s == "PROSPECTIVE_TESTING"), None)
            need(frozen is not None, "no freeze on record")
            need(ev.get("first_observation_ts", 0) > frozen, "prospective evidence must start after the freeze")
            need(ev.get("trades", 0) >= MIN_PROSPECTIVE_TRADES, f"needs >= {MIN_PROSPECTIVE_TRADES} prospective trades")
            need(ev.get("net_r", 0) > 0 and ev.get("stress_net_r", 0) > 0 and not ev.get("halt"),
                 "prospective result must be positive after costs and stress")
            need(ev.get("human_review_required") is True, "human review flag must be set; Quorum never promotes")

    def reject(self, artifact_id, reason, detail, *, now):
        if self.state(artifact_id) is None:
            raise ResearchError("artifact is not tracked")
        self.db.execute("INSERT INTO rl_rejections(artifact_id,reason,at,detail) VALUES (?,?,?,?)",
                        (artifact_id, reason, now, _json(detail)))
        if self.state(artifact_id) != TERMINAL:
            self.db.execute("INSERT INTO rl_states(artifact_id,root_id,state,at,evidence) VALUES (?,?,?,?,?)",
                            (artifact_id, self._root(artifact_id), TERMINAL, now, _json({"reason": reason})))

    def record_experiment(self, artifact_id, kind, outcome, detail, *, now, dataset_id=None):
        """Log every experiment, including failures and null results."""
        self.db.execute("INSERT INTO rl_experiments(artifact_id,kind,outcome,dataset_id,at,detail) VALUES (?,?,?,?,?,?)",
                        (artifact_id, kind, outcome, dataset_id, now, _json(detail)))

    # ---- holdout discipline -------------------------------------------------------------------
    def consume_holdout(self, artifact_id, *, training_dataset, holdout_dataset, now, engine="lab"):
        """The holdout may be looked at once per strategy lineage and must lie strictly after the training data."""
        root = self._root(artifact_id)
        tr, ho = self.dataset(training_dataset), self.dataset(holdout_dataset)
        for k in ("symbol", "provider", "timeframe"):
            if tr[k] != ho[k]:
                raise ResearchError("training and holdout must be the same market, provider and timeframe")
        if ho["first_ts"] <= tr["last_ts"]:
            self.reject(artifact_id, "LEAKAGE", {"train_end": tr["last_ts"], "holdout_start": ho["first_ts"]}, now=now)
            raise ResearchError("holdout overlaps or precedes training data (leakage)")
        clash = self.db.execute(
            "SELECT artifact_id FROM rl_holdouts WHERE root_id=? AND symbol=? AND provider=? AND timeframe=? "
            "AND start_ts<=? AND end_ts>=?",
            (root, ho["symbol"], ho["provider"], ho["timeframe"], ho["last_ts"], ho["first_ts"])).fetchone()
        if clash:
            self.record_experiment(artifact_id, "holdout", "REFUSED_REUSE", {"first_used_by": clash[0]},
                                   now=now, dataset_id=holdout_dataset)
            raise ResearchError("this holdout range was already used by this strategy lineage")
        from . import governance
        try:
            decision = governance.holdout_permission(self.db, artifact_id, root, ho, engine=engine, now=now)
        except Exception as exc:                                        # registry unavailable or corrupt: protected data stays closed
            raise ResearchError("GOVERNANCE_UNAVAILABLE: holdout access refused because shared governance could not be consulted") from exc
        if not decision["allowed"]:
            self.record_experiment(artifact_id, "holdout", "REFUSED_" + decision["code"], decision.get("detail", {}), now=now, dataset_id=holdout_dataset)
            raise ResearchError(f"{decision['code']}: {decision['message']}")
        self.db.execute("INSERT INTO rl_holdouts(root_id,artifact_id,symbol,provider,timeframe,start_ts,end_ts,dataset_id,at) "
                        "VALUES (?,?,?,?,?,?,?,?,?)",
                        (root, artifact_id, ho["symbol"], ho["provider"], ho["timeframe"],
                         ho["first_ts"], ho["last_ts"], holdout_dataset, now))

    # ---- reporting ----------------------------------------------------------------------------
    def summary(self):
        counts = dict(self.db.execute(
            "SELECT state,COUNT(*) FROM (SELECT artifact_id,state,MAX(seq) FROM rl_states GROUP BY artifact_id) GROUP BY state"))
        return {"states": counts,
                "rejections": self.db.execute("SELECT COUNT(*) FROM rl_rejections").fetchone()[0],
                "experiments": self.db.execute("SELECT COUNT(*) FROM rl_experiments").fetchone()[0],
                "orders_enabled": False}
