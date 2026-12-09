# Private email notifications (implemented, disabled until you add secrets)

Delivery runs inside the existing GitHub Actions lab runner (`quorum/notify_email.py`, called by the hourly ALERT_CHECK job).
It sends each due `lab_outbox` row to **your own address** over TLS SMTP. No paid service, no Worker change, no Cloudflare Access change.
The ChatGPT Discovery Alerts and Daily Research Report automations are untouched.

What is kept: outbox dedupe and cooldown, the 5 min / 30 min / 2 h / 12 h retry back-off, the 5-attempt cap then DEAD, append-only attempt log,
at most 10 emails per run. Emails carry only the stored research summary and always state "Orders: DISABLED". Failure notes store only the
exception class, never a host, address or password. With any secret missing, delivery is disabled and rows stay PENDING.

## What you must do (minimum; about five minutes; never paste a secret in chat)
1. Use a mailbox you control that allows SMTP. Gmail example: turn on 2-Step Verification, create an **App password** (Google Account, Security, App passwords).
2. GitHub, repository `rose1408/quorum`, Settings, Secrets and variables, Actions, **New repository secret**, one each:
   `QUORUM_SMTP_HOST` (smtp.gmail.com), `QUORUM_SMTP_USER` (the mailbox address), `QUORUM_SMTP_PASS` (the app password),
   `QUORUM_MAIL_TO` (where alerts should arrive). Optional: `QUORUM_SMTP_PORT` (587 default; 465 uses implicit TLS), `QUORUM_MAIL_FROM`.
3. On the Quorum dashboard press **Send test notification**. Within about an hour (next ALERT_CHECK) a message titled "[Quorum TEST] ..." should arrive and the
   outbox row becomes DELIVERED. Delivery is verified only when you confirm that you received it.
Revoke by deleting the app password; delivery then fails closed (rows retry, then DEAD) with no data leaving.

## Not verified yet
No test email has been sent: the secrets do not exist and the runner cannot reach D1 until the daily quota resets. Unit tests use a fake sender.

## Daily research report (DAILY_RESEARCH_REPORT)
Owner-approved 2026-12-09. A separate outbox kind, sent through the same Gmail SMTP path, retry limits and idempotency as every other
notification. Due 08:00 Philippine time (00:00 UTC); the first hourly ALERT_CHECK on or after that moment queues it, and the dedupe key is the
date so a restart or second runner cannot create a second one. It is sent every day, including days with no research and no qualified
strategy. Sections: market data and qualification, research (rounds, experiments, stages, rejections), prospective paper testing,
infrastructure (heartbeats, collector errors, Quorum's own D1 rows with the shared-allowance caveat, notifications), and outstanding
blockers derived only from stored facts (an unreadable fact is reported as unavailable, never as zero). It contains no secrets,
addresses, source code or settings. Discovery alerts remain separate and require every demo-eligibility gate. The ChatGPT automations are
not disabled by this change.
