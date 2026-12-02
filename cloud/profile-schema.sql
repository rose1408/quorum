-- Long-history market behaviour (derived statistics only; no raw prices). One row per market and timeframe.
CREATE TABLE IF NOT EXISTS quorum_market_profile (
  symbol TEXT NOT NULL,
  timeframe_seconds INTEGER NOT NULL,
  source TEXT NOT NULL,
  period_start TEXT NOT NULL,
  period_end TEXT NOT NULL,
  profile_json TEXT NOT NULL,
  computed_at INTEGER NOT NULL,
  PRIMARY KEY (symbol, timeframe_seconds, source)
);
