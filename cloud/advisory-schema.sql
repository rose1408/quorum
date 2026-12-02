-- Curated study evidence the Advisory page and its explainer read. One row per finding; verdict is NO_EDGE, CANDIDATE, CONTEXT or PENDING.
CREATE TABLE IF NOT EXISTS quorum_advisory_evidence (
  id TEXT PRIMARY KEY,
  market TEXT NOT NULL,
  topic TEXT NOT NULL,
  title TEXT NOT NULL,
  verdict TEXT NOT NULL,
  summary TEXT NOT NULL,
  stats_json TEXT,
  caveats_json TEXT,
  source TEXT NOT NULL,
  updated_at INTEGER NOT NULL
);
