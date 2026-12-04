# Cloudflare Access service token for the Quorum automations

Purpose: let the two notification automations (Quorum Discovery Alerts, Quorum Daily Research Report) read the notification
outbox and the daily report without a human login. Nothing here asks you to paste a credential into chat or commit one to Git.

## What the token can and cannot do (verified by tests in `cloud/auth.test.mjs` and `cloud/lab.test.mjs`)
- Can: `GET /api/lab/outbox/pending`, `POST /api/lab/outbox/ack`, `GET /api/lab/report/daily`.
- Cannot: the dashboard, `/lab`, strategy export, upload, pause/resume, test notification, `/api/ctrader/*` (cTrader demo),
  `/api/evolution/status`, or anything else. The shared owner gate checks the owner's e-mail, which a service token does not carry.
- The Worker has no order-placing route and real trading is disabled; the token cannot change that.
- If `QUORUM_AUTOMATION_CLIENT_ID` is unset the automation path denies everything (fail closed).

## Steps (Cloudflare dashboard, about five minutes)
1. Cloudflare dashboard, **Zero Trust**, **Access controls**, **Service credentials**, **Service Tokens**, **Create Service Token**.
2. Name it `quorum-automation`. Set the shortest duration you are willing to renew (for example 1 year; a 90-day token is safer if you will diarise the renewal). Select **Generate token**.
3. The page shows **Client ID** (ends in `.access`) and **Client Secret** once. Copy both straight into your password manager. Do not paste them into chat, a file in the repo, a GitHub issue or a workflow. The secret cannot be shown again; if lost, rotate the token.
4. Zero Trust, Access controls, **Applications**, open the application that protects the Quorum Worker host, **Policies**, **Add a policy**:
   name `quorum-automation`, **Action = Service Auth**, **Include = Service Token**, choose `quorum-automation`. Do not use Allow, Everyone or Any valid service token. Save. (Service Auth is a separate action from your owner Allow policy, so the owner policy is unchanged.)
5. Worker settings: Workers & Pages, `quorum-ai`, **Settings**, **Variables and Secrets**, add a plain-text variable
   `QUORUM_AUTOMATION_CLIENT_ID` = the Client ID from step 3. The Client ID is an identifier, not a secret; the Client Secret never goes in the Worker.
6. Where the secret lives: only in the secret store of the automation that calls the Worker (its own encrypted secret or credential setting), sent as headers
   `CF-Access-Client-Id` and `CF-Access-Client-Secret` on each request to `https://quorum-ai.maroseann.workers.dev/api/lab/...`. It must not appear in a prompt, a log or the repository.
7. Check (after the Worker with the lab routes is deployed): from the automation, `GET /api/lab/outbox/pending` should return `{"items":[...]}`; `GET /api/lab/overview` with the same headers must return 403. Then press **Send test notification** on the `/lab` page and confirm the message reaches you; only then is delivery verified.

## Contract for the automations
- Poll `GET /api/lab/outbox/pending` (items already due; dedupe and cooldown are applied server-side).
- Deliver each item, then `POST /api/lab/outbox/ack` with `{"outbox_id": "...", "outcome": "DELIVERED" | "RETRY" | "FAILED", "note": "..."}`. Unacknowledged items are retried with backoff 5 min, 30 min, 2 h, 12 h, then dead-lettered after 5 attempts.
- Daily report: `GET /api/lab/report/daily` (research progress, data quality, rejected candidates, prospective performance, quota use, unresolved issues).
- Alerts are produced only for evidence-backed discoveries, supervised-demo eligibility and critical operational failures.

## Rotation and revocation
Rotate: create a second token, add it to the policy and `QUORUM_AUTOMATION_CLIENT_ID`, update the automation, then delete the old token. Emergency revoke: delete the token in Service Tokens (Access stops accepting it immediately) or clear `QUORUM_AUTOMATION_CLIENT_ID`.
