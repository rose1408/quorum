# Connecting Quorum Discovery Alerts and Quorum Daily Research Report

## Correction and finding (2026-12-08): these are ChatGPT automations
The two automations are **ChatGPT scheduled tasks**, not Anthropic scheduled tasks. The Anthropic network-secret mechanism described further down does
not apply to them, and nothing in this repository can see or edit them. What OpenAI's published help pages say (not a live test, because this account
cannot see your ChatGPT):
- A scheduled task is a saved prompt that ChatGPT runs on a schedule or on an event (Gmail, Slack and GitHub pull-request events are listed). Its tools are
  ChatGPT's own and the apps you connected. I found no setting that lets a task attach a custom request header or a stored secret to an arbitrary web request.
- Custom actions with API-key authentication (Basic, Bearer or a custom header) exist only for custom GPTs, and the same help pages list GPTs among the
  things scheduled tasks do not support.
- So a ChatGPT task **cannot** present the Cloudflare Access service token the Worker's `/api/lab/outbox/pending` route requires. Access is not weakened to
  make it work, and no secret goes into a prompt.

Secure ways that remain (all need your choice; none is built or enabled yet):
1. **Email through a connected Gmail**: a private destination you own receives each alert from Quorum, and a Gmail-triggered ChatGPT task formats or relays it.
   Needs an email sender secret stored as a Worker secret (separate production change under the release gates) and your address.
2. **Slack channel** with the ChatGPT app added: same shape, needs a webhook secret as a Worker secret.
3. **Drop the ChatGPT hop**: the Worker emails or pushes the alert to you directly; the ChatGPT tasks stay for summaries only.
Not acceptable: publishing alerts in this repository (it is **public**, so issues or comments would be world-readable), putting a token in a URL or prompt,
or opening the routes to Everyone.
Delivery is **not verified**: no test event can be delivered until one of these channels exists. The labelled test event
(`Send test notification`, TEST_NOTIFICATION) is ready for the first check.

---
## Earlier notes (Anthropic-side mechanism, kept for the case you also use it)

Extends `docs/ACCESS_SERVICE_TOKEN.md` (the token steps there are the source of truth for what the token can do). Nobody should ever
paste a Client Secret into chat, a prompt, a file in the repository, an issue or a workflow. I have not asked for one and will not.

## What I could and could not verify (2026-12-08)
- The Worker side is ready: `GET /api/lab/outbox/pending`, `POST /api/lab/outbox/ack`, `GET /api/lab/report/daily`, tested to accept
  only a Cloudflare Access service token and to deny it everywhere else. `QUORUM_AUTOMATION_CLIENT_ID` is not set yet, so the
  automation path currently denies everything (fail closed). Nothing is delivered until you complete the steps below.
- The two automations named Quorum Discovery Alerts and Quorum Daily Research Report are **not visible from this account's cloud
  session**: the scheduled-task list here contains only my own check-in reminders. The Desktop app stores some scheduled tasks
  locally, and those are not listed from the cloud. So I cannot say which kind they are or what secrets they hold. Please look at
  each one in the app: a task created as "Remote" runs in an Anthropic cloud environment; one created as "Local" runs on your computer.
- What the platform supports (from Anthropic's published documentation for cloud scheduled tasks and environments, not a live test):
  - Remote tasks run in a cloud environment with a network access level (the default **Trusted** level blocks hosts outside a
    standard list) and can store **network secrets**: a key stored on the environment that Anthropic's proxy attaches to requests for
    hosts you list, so the session never sees the value. Environment variables, by contrast, are readable by anyone who uses the
    environment and must not hold the secret.
  - A network secret carries **one header** (name and value). Cloudflare Access service auth needs **two**: `CF-Access-Client-Id` and
    `CF-Access-Client-Secret`. The Client ID is an identifier, not a secret, so it can sit in the task prompt or an environment
    variable and the task sends it itself; only the Client Secret goes in the network secret. This split is compatible with Access.
  - Network secrets are not available in self-hosted environments, and the proxy never attaches them to a few hosts (GitHub,
    the Anthropic API, public package registries); `quorum-ai.maroseann.workers.dev` is not among those.
- Not verified: that your automations run in a cloud environment, that your plan can add network secrets (Team/Enterprise roles can
  limit this), and that a request actually reaches the Worker. The checks at the end of this page prove it.

## Steps (about ten minutes, in this order)
1. **Create the token** (Cloudflare Zero Trust, Access controls, Service credentials, Service tokens, Create service token). Name
   `quorum-automation`, choose the shortest duration you will renew (90 days is safer), generate. Copy the **Client ID** (ends in
   `.access`) and the **Client Secret** straight into your password manager. The secret is shown once.
2. **Add the Access policy**: Zero Trust, Access controls, Applications, the application protecting the Quorum Worker host, Policies,
   Add a policy named `quorum-automation`, **Action = Service Auth**, Include = Service Token = `quorum-automation`. Not Allow, not
   Everyone, not "Any valid service token".
3. **Tell the Worker the Client ID** (not the secret): Workers & Pages, `quorum-ai`, Settings, Variables and Secrets, add the plain
   text variable `QUORUM_AUTOMATION_CLIENT_ID` = the Client ID. Do not touch the other variables. (This is a setting, not a deploy;
   tell me and I will confirm it from the dashboard.)
4. **Store the Client Secret for the automation**:
   - Remote (cloud) task: claude.ai/code, open the task's environment, Edit, **Network secrets**, **Add secret**. Allowed website
     `quorum-ai.maroseann.workers.dev`; custom header name `CF-Access-Client-Secret`, **no prefix** (clear "Bearer"), value = the
     Client Secret. Save. You cannot view it afterwards. Put the non-secret Client ID in the task prompt as the value for the
     `CF-Access-Client-Id` header. Leave the environment's network level on Trusted or Custom; the secret host is reachable anyway.
   - Local (Desktop) task: it runs on your machine, which has no network secrets. Put the Client ID and Client Secret in your operating
     system's credential store or a password-manager CLI, read them into environment variables only for the run, and send both
     headers. Never write them into the task text. If neither is available, use the alternative below.
5. **Set the task prompts** (no secret in them). Alerts: poll `GET /api/lab/outbox/pending`; for each item deliver it, then
   `POST /api/lab/outbox/ack` with `{"outbox_id": "...", "outcome": "DELIVERED"}` (or `RETRY`/`FAILED` with a note). Daily report: `GET
   /api/lab/report/daily` and deliver the text. Both send the two Access headers on every request. Keep the schedule at or above the
   platform minimum (one hour for cloud tasks); the outbox retries unacknowledged items with 5 min, 30 min, 2 h and 12 h backoff.

## Checks that prove it works (all must pass; I will not report success without them)
1. With both headers, `GET /api/lab/outbox/pending` returns `{"items":[...]}`.
2. With both headers, `GET /api/lab/overview` returns 403 (the token must not open anything else).
3. With no headers, any `/api/lab/...` request is redirected to Access.
4. From the dashboard, **Send test notification**, then confirm the item appears in pending, is delivered, and the ack moves it to
   `DELIVERED` in `lab_outbox`. A message that actually arrives where you read it is the real acceptance.
5. Run the daily report once by hand and confirm it arrives.

## Alternative if the automation platform cannot hold a header secret
- Do not weaken Access (no "Allow Everyone", no secret in a URL, no token in the prompt).
- Option A: a small relay you control that holds the Client Secret in a secret store and exposes only "deliver the pending alerts to
  my chat" (needs a new component and your approval; no paid service without approval).
- Option B: have the automation read **from the owner's signed-in session** instead: a local Desktop task using Claude in Chrome on
  your own browser, which is already logged in to Access. No token is stored, at the cost of needing the computer on.
- Option C: the Worker could push to a channel itself (email or webhook) with a destination secret stored as a Worker secret.
  That is a production code change and needs separate authorization.
Tell me which one fits after you check the task type; none is started without your answer.

## Rotation and revocation
Create a second token, add it to the policy and `QUORUM_AUTOMATION_CLIENT_ID`, update the automation, then delete the old token.
Emergency revoke: delete the token in Service tokens; Access stops accepting it immediately.
