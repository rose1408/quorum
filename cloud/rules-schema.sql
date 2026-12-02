-- Real-rule signals produced by the Python-parity rules in rules.mjs. Research and paper evidence only.
CREATE TABLE IF NOT EXISTS quorum_rule_state(
  symbol TEXT NOT NULL, provider TEXT NOT NULL, timeframe_seconds INTEGER NOT NULL, rule TEXT NOT NULL,
  bars INTEGER NOT NULL, gap_count INTEGER NOT NULL, last_epoch INTEGER NOT NULL, status TEXT NOT NULL,
  last_signal_epoch INTEGER, evaluated_at INTEGER NOT NULL,
  PRIMARY KEY(symbol,provider,timeframe_seconds,rule));
CREATE TABLE IF NOT EXISTS quorum_rule_signals(
  symbol TEXT NOT NULL, provider TEXT NOT NULL, timeframe_seconds INTEGER NOT NULL, rule TEXT NOT NULL,
  epoch INTEGER NOT NULL, side INTEGER NOT NULL, source TEXT NOT NULL, entry REAL NOT NULL, stop REAL NOT NULL,
  tp1 REAL NOT NULL, tp1_share REAL NOT NULL, trail_mult REAL NOT NULL, atr REAL NOT NULL, created_at INTEGER NOT NULL,
  exit_epoch INTEGER, -- timed exit for the US30 clock rules; tp1, tp1_share, trail_mult and atr are 0 where a rule has none
  PRIMARY KEY(symbol,provider,timeframe_seconds,rule,epoch));
