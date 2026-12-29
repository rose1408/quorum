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
# Owner policy (2026-12-23): the owner is notified of a strategy only when it genuinely qualifies for MANUAL DEMO EVALUATION, i.e. after
# prospective evidence. A research-gate pass without prospective evidence (VERIFIED_RESEARCH_DISCOVERY) stays in rl_alerts and the daily report;
# it is never queued to the owner. Blockers are system health, not discovery, and keep their own cooldown.
OWNER_NOTIFICATION_KINDS = ("DEMO_REVIEW_ELIGIBLE", "CRITICAL_RESEARCH_BLOCKER")


class AlertPathError(RuntimeError):
    """The alert path itself failed (schema or read). Raised, never swallowed, so the job is visibly failed and retried."""


def _execution_blocked(b, artifact_id):
    """Last line of defence: a discovery or demo-eligibility notice is never queued unless execution specifications are VERIFIED for this candidate's
    exact instrument, provider and account profile. Evidence of another provider or account never applies. Fails closed when the artifact, its
    provider or its account binding cannot be established, or the evidence cannot be read."""
    from .step_index_spec import execution_status_for
    try:
        return not execution_status_for(b, artifact_id)["verified"]
    except Exception:
        return True


def enqueue(b, kind, *, artifact_id, key="", message, evidence_ref, now):
    """Returns 'QUEUED', 'DUPLICATE', 'COOLDOWN', 'BLOCKED_EXECUTION_UNVERIFIED' or 'BLOCKED_PACKAGE_INCOMPLETE'. Requires an evidence reference:
    no evidence, no notification. A demo-eligibility notice additionally needs a complete manual demo package."""
    if kind not in ALLOWED_KINDS:
        raise ValueError("unknown notification kind")
    if not evidence_ref and kind != "TEST_NOTIFICATION":
        raise ValueError("a notification must reference its evidence")
    if kind in GATED_KINDS and _execution_blocked(b, artifact_id):
        return "BLOCKED_EXECUTION_UNVERIFIED"
    package = None
    if kind == "DEMO_REVIEW_ELIGIBLE":
        from .demo_package import build_package
        package, missing = build_package(b, artifact_id)
        if missing:
            return "BLOCKED_PACKAGE_INCOMPLETE"
    dedupe = hashlib.sha256(f"{kind}|{artifact_id}|{key}".encode()).hexdigest()
    cool_key = f"{kind}|{artifact_id}"
    if b.query("SELECT 1 FROM lab_outbox WHERE dedupe_key=?", [dedupe]):
        return "DUPLICATE"
    cd = COOLDOWN[kind]
    if cd and b.query("SELECT 1 FROM lab_outbox WHERE cooldown_key=? AND created_at>?", [cool_key, now - cd]):
        return "COOLDOWN"
    body = {"kind": kind, "artifact_id": artifact_id, "message": message, "evidence_ref": evidence_ref, "orders_enabled": False}
    if package is not None:
        body["package"] = package
    payload = json.dumps(body, sort_keys=True, default=str)
    b.query("INSERT OR IGNORE INTO lab_outbox(outbox_id,kind,dedupe_key,cooldown_key,evidence_ref,payload_json,next_attempt_at,created_at) VALUES (?,?,?,?,?,?,?,?)",
            [dedupe[:24], kind, dedupe, cool_key, evidence_ref or "test", payload, now, now])
    return "QUEUED"


class EligibilityUnavailable(RuntimeError):
    """Current eligibility could not be read. Nothing is delivered on a guess; the items stay PENDING and are retried."""


def current_eligibility(b, artifact_id):
    """(eligible, reason). Eligible only while the prospective watch is REVIEW_ELIGIBLE AND the research ledger's latest state is REVIEW_ELIGIBLE.
    Suspended, halted, retired/rejected, missing or unknown all mean NOT eligible. Raises EligibilityUnavailable when the data cannot be read."""
    try:
        w = b.query("SELECT state FROM pp_watch WHERE artifact_id=?", [artifact_id])
        st = b.query("SELECT state FROM rl_states WHERE artifact_id=? ORDER BY seq DESC LIMIT 1", [artifact_id])
    except Exception as e:
        raise EligibilityUnavailable(type(e).__name__) from e
    if not w:
        return False, "NO_WATCH"
    if w[0]["state"] != "REVIEW_ELIGIBLE":
        return False, "WATCH_" + str(w[0]["state"])
    if not st or st[0]["state"] != "REVIEW_ELIGIBLE":
        return False, "LEDGER_" + (str(st[0]["state"]) if st else "NO_STATE")
    return True, "ELIGIBLE"


def withdraw_before_delivery(b, row, reason, now):
    """Keep the queued notice and its history; mark it WITHDRAWN with an append-only attempt row so it can never be delivered as valid eligibility."""
    n = int(row["attempts"]) + 1
    b.query("INSERT OR IGNORE INTO lab_outbox_attempts VALUES (?,?,?,?,?)", [row["outbox_id"], n, now, "WITHDRAWN_BEFORE_DELIVERY", reason[:200]])
    b.query("UPDATE lab_outbox SET status='WITHDRAWN',attempts=?,last_error=? WHERE outbox_id=? AND status='PENDING'", [n, "ELIGIBILITY_" + reason[:150], row["outbox_id"]])


def due(b, now, limit=20):
    """Items to deliver now. A DEMO_REVIEW_ELIGIBLE notice is re-checked against CURRENT eligibility immediately before it is handed out; one whose
    candidate has since been suspended, halted, retired or rejected is withdrawn (history kept) and never returned. If eligibility cannot be read,
    EligibilityUnavailable is raised and nothing eligibility-related is delivered."""
    rows = b.query("SELECT outbox_id,kind,payload_json,attempts,created_at FROM lab_outbox WHERE status='PENDING' AND next_attempt_at<=? "
                   "ORDER BY created_at LIMIT ?", [now, limit])
    out = []
    for r in rows:
        if r["kind"] != "DEMO_REVIEW_ELIGIBLE":
            out.append(r)
            continue
        try:
            aid = json.loads(r["payload_json"]).get("artifact_id")
        except Exception:
            aid = None
        ok, why = current_eligibility(b, aid) if aid else (False, "NO_ARTIFACT")
        if ok:
            out.append(r)
        else:
            withdraw_before_delivery(b, r, why, now)
    return out


def reconcile_withdrawals(b, now):
    """If an eligibility notice WAS delivered and the candidate was withdrawn (before or after that acknowledgement), the owner must be told: issue the
    owner-facing withdrawal notice exactly once. Idempotent; never fires for a notice that was only recorded, queued or withdrawn before delivery."""
    from .d1 import D1Connection
    from .research_alerts import emit
    rows = b.query("SELECT cooldown_key FROM lab_outbox WHERE kind='DEMO_REVIEW_ELIGIBLE' AND status='DELIVERED'")
    made = 0
    for r in rows:
        aid = r["cooldown_key"].split("|", 1)[1]
        ok, why = current_eligibility(b, aid)
        if ok or not (why.startswith("WATCH_SUSPENDED") or why.startswith("WATCH_HALTED") or why.startswith("LEDGER_")):
            continue
        conn = D1Connection(b)
        if emit(conn, "CRITICAL_RESEARCH_BLOCKER", aid, "Demo eligibility withdrawn after the eligibility notice was delivered. "
                "Do not start or continue a demo test of this strategy version.", now=now, key="suspended"):
            made += 1
    return made


def acknowledge(b, outbox_id, outcome, now, note=""):
    """outcome: DELIVERED or FAILED. Idempotent for DELIVERED; unknown ids are ignored with a clear result."""
    rows = b.query("SELECT status,attempts FROM lab_outbox WHERE outbox_id=?", [outbox_id])
    if not rows:
        return "UNKNOWN"
    if rows[0]["status"] in ("DELIVERED", "DEAD", "WITHDRAWN"):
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
    """Move new rl_alerts rows into the outbox (idempotent). Alerts that policy keeps away from the owner are counted as RECORDED_ONLY.
    Raises AlertPathError if the alert schema cannot be ensured or read: that failure must be visible, not silent."""
    from .d1 import D1QuotaError
    from .research_alerts import ensure_schema
    try:
        ensure_schema(b)
        rows = b.query("SELECT id,kind,artifact_id,message FROM rl_alerts WHERE created>=?", [now - since])
    except D1QuotaError:
        raise
    except Exception as e:
        raise AlertPathError(f"alert path unavailable ({type(e).__name__}): {str(e)[:150]}") from e
    try:
        reconcile_withdrawals(b, now)
    except D1QuotaError:
        raise
    except Exception:
        pass                        # reconciliation is additive; its failure never blocks collecting new alerts
    out = {"QUEUED": 0, "DUPLICATE": 0, "COOLDOWN": 0, "RECORDED_ONLY": 0}
    for r in rows:
        if r["kind"] not in OWNER_NOTIFICATION_KINDS:
            out["RECORDED_ONLY"] += 1
            continue
        res = enqueue(b, r["kind"], artifact_id=r["artifact_id"] or "-", key=r["id"], message=r["message"],
                      evidence_ref=f"rl_alerts:{r['id']}", now=now)
        out[res] = out.get(res, 0) + 1
    return out
