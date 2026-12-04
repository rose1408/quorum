-- Daily D1 usage counter (UTC day, matching the free tier reset at 00:00 UTC). Additive and idempotent; the Worker tolerates the
-- table being absent (budget level then reads as NORMAL and nothing is recorded). Rollback: DROP TABLE quorum_read_budget;
CREATE TABLE IF NOT EXISTS quorum_read_budget(
  day TEXT PRIMARY KEY,
  rows_read INTEGER NOT NULL DEFAULT 0,
  rows_written INTEGER NOT NULL DEFAULT 0,
  updated_at INTEGER NOT NULL
);
