-- Daily closes from long broker history, used only to fill days that stored candles do not cover yet (day_index = floor((ts+3600)/86400), 07:00 Manila day start).
CREATE TABLE IF NOT EXISTS quorum_daily_seed (
  symbol TEXT NOT NULL,
  day_index INTEGER NOT NULL,
  close REAL NOT NULL,
  source TEXT NOT NULL,
  PRIMARY KEY (symbol, day_index)
);
