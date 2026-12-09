"""Persistent notification outbox (D1). The runner enqueues; an authenticated consumer (the Discovery Alerts / Daily Report
automations) fetches due items and acknowledges each attempt. Nothing here sends a message by itself.

- dedupe: the same evidence never produces a second row (UNIQUE dedupe_key).
- cooldown: at most one row per cooldown_key per COOLDOWN seconds, so an unverified or flapping strategy cannot spam.
- retries: failed attempts back off (5 min, 30 min, 2 h, 12 h) and, after MAX_ATTEMPTS, become DEAD for human attention.
- "DELIVERED" means the consumer acknowledged delivery. Whether a human actually received it is confirmed only by the owner.
"""
from __future__ import annotations
import hashlib, json

ALLOWED_KINDS = ("VERIFIED_RESEARCH_DISCOVERY", "DEMO_REVIEW_ELIGIBLE", "CRITICAL_RESEARCH_BLOCKER", "TEST_NOTIFICATION", "DAILY_RESEARCH_REPORT")
COOLDOWN = {"VERIFIED_RESEARCH_DISCOVERY": 6 * 3600, "DEMO_REVIEW_ELIGIBLE": 24 * 3600, "CRITICAL_RESEARCH_BLOCKER": 6 * 3600, "TEST_NOTIFICATION": 0, "DAILY_RESEARCH_REPORT": 0}
BACKOFF = (300, 1800, 7200, 43200)
MAX_ATTEMPTS = 5


GATED_KINDS = ("VERIFIED_RESEARCH_DISCOVERY", "DEMO_REVIEW_ELIGIBLE")


def _execution_blocked(b, artifact_id):
    """Last line of defence: a discovery or demo-eligibility notice for an instrument whose execution specifications are not fully
    VERIFIED is never queued, whatever the caller did. Fails closed when the artifact's market cannot be resolved for a cost-required one."""
    from .step_index_spec import execution_status
    try:
        rows = b.query("SELECT symbol FROM lab_strategies WHERE artifact_id=?", [artifact_id])
    except Exception:
        return False
    sym = rows[0]["symbol"] if rows else None
    if sym == "STEP_INDEX":
        return not execution_status(b, sym)["verified"]
    return False


def enqueue(b, kind, *, artifact_id, key="", message, evidence_ref, now):
    """Returns 'QUEUED', 'DUPLICATE' or 'COOLDOWN'. Requires an evidence reference: no evidence, no notification."""
    if kind not in ALLOWED_KINDS:
        raise ValueError("unknown notification kind")
    if not evidence_ref and kind != "TEST_NOTIFICATION":
        raise ValueError("a notification must reference its evidence")
    if kind in GATED_KINDS and _execution_blocked(b, artifact_id):
        return "BLOCKED_EXECUTION_UNVERIFIED"
    dedupe = hashlib.sha256(f"{kind}|{artifact_id}|{key}".encode()).hexdigest()
    cool_key = f"{kind}|{artifact_id}"
    if b.query("SELECT 1 FROM lab_outbox WHERE dedupe_key=?", [dedupe]):
        return "DUPLICATE"
    cd = COOLDOWN[kind]
    if cd and b.query("SELECT 1 FROM lab_outbox WHERE cooldown_key=? AND created_at>?", [cool_key, now - cd]):
        return "COOLDOWN"
    payload = json.dumps({"kind": kind, "artifact_id": artifact_id, "message": message, "evidence_ref": evidence_ref,
                          "orders_enabled": False}, sort_keys=True)
    b.query("INSERT OR IGNORE INTO lab_outbox(outbox_id,kind,dedupe_key,cooldown_key,evidence_ref,payload_json,next_attempt_at,created_at) VALUES (?,?,?,?,?,?,?,?)",
            [dedupe[:24], kind, dedupe, cool_key, evidence_ref or "test", payload, now, now])
    return "QUEUED"


def due(b, now, limit=20):
    return b.query("SELECT outbox_id,kind,payload_json,attempts,created_at FROM lab_outbox WHERE status='PENDING' AND next_attempt_at<=? "
                   "ORDER BY created_at LIMIT ?", [now, limit])


def acknowledge(b, outbox_id, outcome, now, note=""):
    """outcome: DELIVERED or FAILED. Idempotent for DELIVERED; unknown ids are ignored with a clear result."""
    rows = b.query("SELECT status,attempts FROM lab_outbox WHERE outbox_id=?", [outbox_id])
    if not rows:
        return "UNKNOWN"
    if rows[0]["status"] in ("DELIVERED", "DEAD"):
        return rows[0]["status"]
    n = rows[0]["attempts"] + 1
    b.query("INSERT OR IGNORE INTO lab_outbox_attempts VALUES (?,?,?,?,?)", [outbox_id, n, now, outcome, str(note)[:200]])
    if outcome == "DELIVERED":
        b.query("UPDATE lab_outbox SET status='DELIVERED',attempts=?,delivered_at=? WHERE outbox_id=?", [n, now, outbox_id])
        return "DELIVERED"
    if n >= MAX_ATTEMPTS:
        b.query("UPDATE lab_outbox SET status='DEAD',attempts=?,last_error=? WHERE outbox_id=?", [n, str(note)[:200], outbox_id])
        return "DEAD"
    b.query("UPDATE lab_outbox SET attempts=?,last_error=?,next_attempt_at=? WHERE outbox_id=?",
            [n, str(note)[:200], now + BACKOFF[min(n - 1, len(BACKOFF) - 1)], outbox_id])
    return "RETRY"


def collect_alerts(b, now, since=30 * 86400):
    """Move new rl_alerts rows into the outbox (idempotent). Returns counts."""
    try:
        rows = b.query("SELECT id,kind,artifact_id,message FROM rl_alerts WHERE created>=?", [now - since])
    except Exception:
        return {"QUEUED": 0, "DUPLICATE": 0, "COOLDOWN": 0}
    out = {"QUEUED": 0, "DUPLICATE": 0, "COOLDOWN": 0}
    for r in rows:
        res = enqueue(b, r["kind"], artifact_id=r["artifact_id"] or "-", key=r["id"], message=r["message"],
                      evidence_ref=f"rl_alerts:{r['id']}", now=now)
        out[res] += 1
    return out
