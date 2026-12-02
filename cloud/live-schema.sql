-- Hourly live conditions per stream, derived from stored closed candles (statistics only, no raw prices).
CREATE TABLE IF NOT EXISTS quorum_live_profile (
  symbol TEXT NOT NULL,
  provider TEXT NOT NULL,
  timeframe_seconds INTEGER NOT NULL,
  computed_at INTEGER NOT NULL,
  live_json TEXT NOT NULL,
  PRIMARY KEY (symbol, provider, timeframe_seconds)
);
