# Step Index reactivation (2026-12-09)

> Update (Dec 9 evening): a Pine upload is no longer required for Step Index research. Original discovery runs automatically; see STEP_INDEX_CTRADER_SPEC.md.

## Audit of the Deriv HTTP 429 problem
- 429s came from the **Cloudflare Worker's** poller (shared Cloudflare egress addresses), about 21-26 a day, plus the
  Worker's history backfill. They did not come from the GitHub collector.
- The GitHub collector (`cloud/collector/deriv-collector.mjs`) makes one public WebSocket history request every 5 minutes
  (about 288 a day), 25 s after the bar closes, from GitHub's address; read-only, no account, no credentials.
- Live state, 2026-12-09 07:05 UTC: `STEP_INDEX / DERIV_PUBLIC / M5` ONLINE, failure_count 0, 3,792 stored M5 bars from
  2026-11-24 to 2026-12-09 with **no gaps** (3,792 bars over exactly 3,791 intervals). All history, strategies, research
  evidence and rejection records are preserved; nothing was deleted or rewritten.

## Compliance properties verified or added
| Requirement | State |
|---|---|
| Provider-compliant request rate | One request per 5 minutes; no bursts. Verified from the loop code and its test. |
| Bounded retries / exponential backoff | A failed request is not retried inside the pass. A rate-limit answer (HTTP 429 at the socket upgrade, or a RateLimit error code) now widens the wait to 5, 10, 20, 40, then at most 60 minutes, and any success resets it (`backoffSeconds`, tested). Other failures keep the 5-minute cadence. Provider error codes are kept as sanitized tokens (`FAILED_DERIV_API_<code>`). |
| Retry-After | The WebSocket client exposes no response headers, so a Retry-After value cannot be read here; the bounded exponential backoff above is the substitute and is never shorter than the normal cadence. |
| Connection recovery | Each pass opens and closes its own socket; a timeout or error yields a recorded status and the next pass starts clean. The workflow restarts itself every ~5 h. |
| Historical backfill | Each request asks for the latest `DERIV_LIMIT+2` bars, and `missingClosedBars` inserts only absent closed bars; a short outage is repaired by the next pass. Deep history beyond that window is not bulk-downloaded. |
| Duplicate prevention | `INSERT OR IGNORE` on the (symbol, provider, timeframe, epoch) primary key; conflicting revisions are logged and originals kept. |
| Genuine closed bars | Only fully closed bars are parsed; nothing is interpolated. |
| Resource budget | The collector flushes its own row usage into `quorum_read_budget` and never sheds; research is what yields under quota. |
| Isolation from other markets | Separate workflow, separate concurrency group, separate heartbeat (`github-deriv-collector`). |

## What changed in Quorum
- Step Index M5 (and a derived M15) are quality-assessed by the lab runner. A provider with no calendar needs every gap
  explained by evidence, so any outage gap keeps the data unqualified instead of being waved through.
- Step Index is accepted as a baseline market for uploaded strategies; the daily report includes it.
- **Research and paper testing for Step Index wait for a verified execution cost** (`EXECUTION_COST_UNVERIFIED`). No spread is
  guessed. Record a verified round-trip cost as `lab_control` key `cost:STEP_INDEX` (price units) once known.
- It is a synthetic instrument: Quorum does not assume technical analysis works on it; the existing random-entry and
  holdout gates apply, and no result is forced.

## Not done / needs the owner
- No Step Index strategy is registered in the lab (only Premium Fusion). The owner's original Step Index Pine source is not in
  the repository (by policy). Upload it through the dashboard on M5 so its original hash is preserved and a baseline can run.
- Verified Step Index cost (spread/commission as executed on the intended platform) and whether the intended platform is
  Deriv MT5, DTrader or another venue; TradingView availability of Step Index data is not assumed.
- M1 collection is not enabled (five times the request and storage volume); M1/M5/M15 comparison currently covers M5 and M15.
- Autonomous indicator/formula discovery for Step Index uses the existing Strategy Evolution Lab only after the above exist.
