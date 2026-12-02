-- Economic calendar evidence: release time, consensus (forecast) and official actual, one row per event.
-- The forecast is frozen at the release time so research can never see a number revised after the fact.
CREATE TABLE IF NOT EXISTS quorum_news_events (
  event_key TEXT PRIMARY KEY,
  country TEXT NOT NULL,
  title TEXT NOT NULL,
  impact TEXT NOT NULL,
  release_at INTEGER NOT NULL,
  unit TEXT,
  forecast_text TEXT,
  forecast_num REAL,
  forecast_first_text TEXT,
  previous_text TEXT,
  previous_num REAL,
  actual_text TEXT,
  actual_num REAL,
  actual_source TEXT,
  actual_observed_at INTEGER,
  first_seen_at INTEGER NOT NULL,
  last_seen_at INTEGER NOT NULL,
  CHECK (release_at > 0)
);
CREATE INDEX IF NOT EXISTS idx_news_release ON quorum_news_events(release_at);
CREATE INDEX IF NOT EXISTS idx_news_pending ON quorum_news_events(country, actual_text, release_at);
