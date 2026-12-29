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
    # D1Connection reports rowcount 1 for every write and a SELECT-then-INSERT lets two concurrent callers both see "absent" and both report success.
    # The database itself decides: ON CONFLICT DO NOTHING ... RETURNING yields a row only for the caller whose insert actually happened (D1 is SQLite, which supports RETURNING).
    return _inserted(db, "INSERT INTO rl_alerts VALUES (?,?,?,?,?) ON CONFLICT(id) DO NOTHING RETURNING id", (ident, kind, artifact_id, message + NOTE, now))


def _inserted(db, sql, params):
    """True only when THIS statement inserted a row. Buffered writes are flushed first so ordering is preserved; a D1Connection is bypassed for the one statement
    because its buffered execute() cannot return rows."""
    if hasattr(db, "backend"):
        db.commit()
        return bool(db.backend.query(sql, list(params)))
    cur = db.execute(sql, tuple(params))
    rows = cur.fetchall()
    db.commit()
    return bool(rows)


def eligibility_notice_history(db, artifact_id):
    """What actually happened to the owner-facing eligibility notice: 'DELIVERED' (consumer acknowledged), 'QUEUED' (waiting or retrying), 'DEAD' (gave up),
    'WITHDRAWN_BEFORE_DELIVERY', 'RECORDED' (only an rl_alerts row exists; nothing was ever queued) or 'NONE'. An rl_alerts row is a record, never proof the owner was told."""
    try:
        r = db.execute("SELECT status FROM lab_outbox WHERE kind='DEMO_REVIEW_ELIGIBLE' AND cooldown_key=? ORDER BY created_at DESC LIMIT 1",
                       (f"DEMO_REVIEW_ELIGIBLE|{artifact_id}",)).fetchone()
        if r:
            return {"DELIVERED": "DELIVERED", "PENDING": "QUEUED", "DEAD": "DEAD", "WITHDRAWN": "WITHDRAWN_BEFORE_DELIVERY"}.get(r[0], "QUEUED")
    except Exception:
        pass                                  # no outbox table or unreadable: fall through to the weaker evidence below
    if db.execute("SELECT 1 FROM rl_alerts WHERE kind='DEMO_REVIEW_ELIGIBLE' AND artifact_id=?", (artifact_id,)).fetchone():
        return "RECORDED"
    return "NONE"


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
        history = eligibility_notice_history(db, artifact_id)
        if history != "DELIVERED":   # the owner was never actually told this strategy was eligible (recorded, queued, dead or withdrawn): a withdrawal notice would be confusing noise.
            # Everything stays on record. If a delivery was in flight, reconcile_withdrawals() issues the owner-facing notice once that delivery is acknowledged.
            return emit(db, "ELIGIBILITY_WITHDRAWN_RECORDED", artifact_id, f"Eligibility withdrawn; owner eligibility notice status at that time: {history}.", now=now, key="suspended")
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
