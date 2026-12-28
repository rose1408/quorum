"""Discovery alerts and the daily research report (Stage 7). Records events locally; no message is sent anywhere.

Three kinds only, so an alert always means something:
  VERIFIED_RESEARCH_DISCOVERY  a candidate passed every research gate (not a profit claim)
  DEMO_REVIEW_ELIGIBLE         prospective paper evidence is enough for a human to consider supervised demo testing
  CRITICAL_RESEARCH_BLOCKER    evidence integrity failed or a watch was halted
Quorum never promotes and never places orders; every alert says what a human must decide next.
"""
from __future__ import annotations

import hashlib
import sqlite3

KINDS = ("VERIFIED_RESEARCH_DISCOVERY", "DEMO_REVIEW_ELIGIBLE", "CRITICAL_RESEARCH_BLOCKER", "ELIGIBILITY_WITHDRAWN_RECORDED")
SCHEMA_STATEMENTS = (
    "CREATE TABLE IF NOT EXISTS rl_alerts(id TEXT PRIMARY KEY, kind TEXT NOT NULL, artifact_id TEXT, message TEXT NOT NULL, created INTEGER NOT NULL)",
    "CREATE TRIGGER IF NOT EXISTS rl_alerts_no_update BEFORE UPDATE ON rl_alerts BEGIN SELECT RAISE(ABORT,'alerts are append-only'); END",
    "CREATE TRIGGER IF NOT EXISTS rl_alerts_no_delete BEFORE DELETE ON rl_alerts BEGIN SELECT RAISE(ABORT,'alerts are append-only'); END",
)
SCHEMA = ";\n".join(SCHEMA_STATEMENTS) + ";\n"        # for executescript on a sqlite-style connection
# Rollback (only if ever needed): DROP TRIGGER rl_alerts_no_update; DROP TRIGGER rl_alerts_no_delete; DROP TABLE rl_alerts;


def ensure_schema(backend):
    """Explicit, idempotent creation of the alert table through any object with query(sql). Raises on failure: a missing alert table is never ignored."""
    for stmt in SCHEMA_STATEMENTS:
        backend.query(stmt)


NOTE = " Research evidence only: this is not a profit claim, and real trading stays disabled."


def emit(db: sqlite3.Connection, kind, artifact_id, message, *, now, key=""):
    if kind not in KINDS:
        raise ValueError("unknown alert kind")
    db.executescript(SCHEMA)
    ident = hashlib.sha256(f"{kind}|{artifact_id}|{key}".encode()).hexdigest()
    # D1Connection reports rowcount 1 for every write, so duplicates are detected by lookup, not by rowcount.
    if db.execute("SELECT 1 FROM rl_alerts WHERE id=?", (ident,)).fetchone():
        return False               # the same alert was already recorded
    db.execute("INSERT OR IGNORE INTO rl_alerts VALUES (?,?,?,?,?)", (ident, kind, artifact_id, message + NOTE, now))
    db.commit()
    return True


def from_round(db, report, *, now):
    """Turn a research_round report into at most one alert."""
    status, cid = report.get("status"), report.get("candidate")
    if status == "PASSED_RESEARCH_GATES":
        h, b = report["holdout"], report["baseline_holdout"]
        return emit(db, "VERIFIED_RESEARCH_DISCOVERY", cid,
                    f"{report['change']} passed training, one-time holdout, stress and regime checks. {report['why']} "
                    f"Holdout net {h['net']:.4f} vs original {b['net']:.4f} over {h['trades']} trades. Next: prospective paper testing; a human decides about demo.",
                    now=now)
    return False


def from_watch(db, artifact_id, result, status, *, now):
    if result == "REVIEW_ELIGIBLE":
        return emit(db, "DEMO_REVIEW_ELIGIBLE", artifact_id,
                    f"{status['trades']} prospective paper trades after the freeze were positive after costs and stress. "
                    "A human must review the evidence before any supervised demo test.", now=now, key="eligible")
    if result == "SUSPENDED":
        db.executescript(SCHEMA)
        told = db.execute("SELECT 1 FROM rl_alerts WHERE kind='DEMO_REVIEW_ELIGIBLE' AND artifact_id=?", (artifact_id,)).fetchone()
        if not told:   # the owner was never told this strategy was eligible: a withdrawal notice would be confusing noise. Record it only.
            return emit(db, "ELIGIBILITY_WITHDRAWN_RECORDED", artifact_id, "Eligibility withdrawn before any owner notice was issued.", now=now, key="suspended")
        return emit(db, "CRITICAL_RESEARCH_BLOCKER", artifact_id, "Demo eligibility withdrawn: the prospective record deteriorated after the candidate had become eligible. "
                    "Do not start or continue a demo test of this strategy version.", now=now, key="suspended")
    if result == "HALTED":
        return emit(db, "CRITICAL_RESEARCH_BLOCKER", artifact_id, f"Prospective watch halted: {status.get('reason')}.", now=now, key=str(status.get("reason")))
    return False


def daily_report(db, *, now, since=86400):
    db.executescript(SCHEMA)
    states = dict(db.execute("SELECT state,COUNT(*) FROM (SELECT artifact_id,state,MAX(seq) FROM rl_states GROUP BY artifact_id) GROUP BY state")) \
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='rl_states'").fetchone() else {}
    rej = db.execute("SELECT reason,COUNT(*) FROM rl_rejections GROUP BY reason ORDER BY 2 DESC").fetchall() \
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='rl_rejections'").fetchone() else []
    alerts = db.execute("SELECT kind,message FROM rl_alerts WHERE created>=? ORDER BY created", (now - since,)).fetchall()
    lines = ["Quorum daily research report", "Orders: disabled. Advisory research only.", ""]
    lines.append("Strategies by stage: " + (", ".join(f"{k}={v}" for k, v in sorted(states.items())) or "none yet"))
    lines.append("Most common rejection reasons: " + (", ".join(f"{r}={n}" for r, n in rej[:5]) or "none recorded"))
    lines.append("")
    lines.append(f"Alerts in the last {since // 3600} hours: {len(alerts)}")
    lines += [f"- {k}: {m}" for k, m in alerts]
    if not alerts:
        lines.append("- none. Most days nothing qualifies; that is the filters working.")
    return "\n".join(lines) + "\n"
