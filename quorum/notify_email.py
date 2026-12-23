"""Private email delivery for the notification outbox (stdlib only, no paid service).

Runs inside the existing GitHub Actions lab runner. Settings come only from environment variables that the owner stores as
GitHub Actions secrets; nothing is read from D1 or the repository and nothing secret is ever logged or put in a message.

  QUORUM_SMTP_HOST   e.g. smtp.gmail.com           QUORUM_SMTP_PORT  default 587 (STARTTLS) or 465 (implicit TLS)
  QUORUM_SMTP_USER   mailbox login                 QUORUM_SMTP_PASS  app password (never the account password)
  QUORUM_MAIL_TO     the owner's private address   QUORUM_MAIL_FROM optional, defaults to QUORUM_SMTP_USER

Unset configuration means delivery is DISABLED and every outbox row simply stays PENDING (fail closed, no error spam).
Idempotency, retry back-off and the attempt cap are the outbox's own (lab_outbox.acknowledge). A message carries only the
research summary already stored in the outbox payload; orders are always reported as disabled.
"""
from __future__ import annotations
import json, smtplib, ssl
from email.message import EmailMessage

from . import lab_outbox

MAX_PER_RUN = 10          # bounded work per call
SUBJECTS = {"TEST_NOTIFICATION": "[Quorum TEST] notification delivery check",
            "VERIFIED_RESEARCH_DISCOVERY": "[Quorum] research discovery (advisory, paper only)",
            "DEMO_REVIEW_ELIGIBLE": "[Quorum] candidate eligible for demo review (advisory)",
            "CRITICAL_RESEARCH_BLOCKER": "[Quorum] research blocker needs attention",
            "DAILY_RESEARCH_REPORT": "[Quorum] daily research report"}


def config(env):
    host, user, pw, to = (env.get(k, "").strip() for k in ("QUORUM_SMTP_HOST", "QUORUM_SMTP_USER", "QUORUM_SMTP_PASS", "QUORUM_MAIL_TO"))
    if not (host and user and pw and to) or "@" not in to or any(c in to + host + user for c in "\r\n"):
        return None
    port = int(env.get("QUORUM_SMTP_PORT", "587") or 587)
    return {"host": host, "port": port, "user": user, "pass": pw, "to": to, "from": (env.get("QUORUM_MAIL_FROM") or user).strip()}


def compose(row, cfg):
    p = json.loads(row["payload_json"])
    msg = EmailMessage()
    subject = SUBJECTS.get(row["kind"], "[Quorum] notification")
    if row["kind"] == "DAILY_RESEARCH_REPORT" and str(p.get("evidence_ref", "")).startswith("daily_report:"):
        subject += " " + p["evidence_ref"].split(":", 1)[1]
    msg["Subject"] = subject
    msg["From"], msg["To"] = cfg["from"], cfg["to"]
    msg["X-Quorum-Outbox-Id"] = row["outbox_id"]            # lets a duplicate be recognised in the mailbox
    test = row["kind"] == "TEST_NOTIFICATION"
    if row["kind"] == "DAILY_RESEARCH_REPORT":
        msg.set_content(str(p.get("message", "")) + "\n\nOrders: DISABLED. Independent Quorum research, advisory only. This is not a trading instruction.")
        return msg
    body = (["*** TEST NOTIFICATION - NOT A STRATEGY DISCOVERY ***", ""] if test else []) + [str(p.get("message", "")), "",
            f"Evidence: {p.get('evidence_ref', 'n/a')}", f"Artifact: {p.get('artifact_id', 'n/a')}",
            "Orders: DISABLED. Independent Quorum research, advisory only. This is not a trading instruction."]
    if row["kind"] == "DEMO_REVIEW_ELIGIBLE" and isinstance(p.get("package"), dict):
        from .demo_package import render
        body += ["", render(p["package"])]
    msg.set_content("\n".join(body))
    return msg


def smtp_send(cfg, msg, factory=None):
    ctx = ssl.create_default_context()
    if cfg["port"] == 465:
        s = (factory or smtplib.SMTP_SSL)(cfg["host"], cfg["port"], timeout=30, context=ctx)
    else:
        s = (factory or smtplib.SMTP)(cfg["host"], cfg["port"], timeout=30)
    try:
        if cfg["port"] != 465:
            s.starttls(context=ctx)
        s.login(cfg["user"], cfg["pass"])
        s.send_message(msg)
    finally:
        try:
            s.quit()
        except Exception:
            pass


def record_status(backend, enabled, now):
    """Publish only 'configured or not' and a time to the dashboard (lab_control); never a host, address or secret."""
    try:
        backend.query("INSERT INTO lab_control(k,v,updated_at,updated_by) VALUES ('email_status',?,?,'runner') "
                      "ON CONFLICT(k) DO UPDATE SET v=excluded.v,updated_at=excluded.updated_at", [json.dumps({"enabled": bool(enabled), "checked_at": int(now)}), int(now)])
    except Exception:
        pass            # status is informational; it must never block delivery


def deliver(backend, now, env, send=smtp_send):
    """Send due outbox rows. Returns {'enabled': bool, 'sent': n, 'failed': n}. Failures are recorded without secrets."""
    cfg = config(env)
    record_status(backend, cfg is not None, now)
    if cfg is None:
        return {"enabled": False, "sent": 0, "failed": 0}
    sent = failed = 0
    for row in lab_outbox.due(backend, now, MAX_PER_RUN):
        try:
            send(cfg, compose(row, cfg))
        except Exception as e:                                 # the exception text can echo hostnames; keep only its class
            lab_outbox.acknowledge(backend, row["outbox_id"], "FAILED", now, f"EMAIL_{type(e).__name__}")
            failed += 1
            continue
        lab_outbox.acknowledge(backend, row["outbox_id"], "DELIVERED", now, "emailed")
        sent += 1
    return {"enabled": True, "sent": sent, "failed": failed}
