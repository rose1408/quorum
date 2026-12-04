-- Daily D1 usage counters (UTC day, matching the free tier reset at 00:00 UTC), one row per source so each writer only touches its own row:
-- worker-scheduled, worker-http, github-deriv (collector loop incl. its news passes), github-news (standalone calendar run).
-- Additive and idempotent; the Worker tolerates the table being absent (budget level reads NORMAL, nothing recorded).
-- Not counted anywhere: queries run from the Cloudflare dashboard, MCP tools or wrangler, and anything outside the paths above.
-- Rollback: DROP TABLE quorum_read_budget;
CREATE TABLE IF NOT EXISTS quorum_read_budget(
  day TEXT NOT NULL,
  source TEXT NOT NULL,
  rows_read INTEGER NOT NULL DEFAULT 0,
  rows_written INTEGER NOT NULL DEFAULT 0,
  updated_at INTEGER NOT NULL,
  PRIMARY KEY(day,source)
);
