-- VTA academy paper tests (cloud/vta.mjs, cloud/vta-runner.mjs). Research and paper evidence only; no orders.
-- Apply once in the D1 console (quorum-ai-research-db). Separate from the observational rule tables on purpose.
CREATE TABLE IF NOT EXISTS quorum_vta_state(key TEXT PRIMARY KEY, json TEXT NOT NULL, updated_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS quorum_vta_signals(
  rule TEXT NOT NULL, epoch INTEGER NOT NULL, timeframe_seconds INTEGER NOT NULL, side INTEGER NOT NULL, entry REAL NOT NULL,
  stop REAL NOT NULL, target REAL NOT NULL, risk REAL NOT NULL, capped_from REAL, created_at INTEGER NOT NULL,
  PRIMARY KEY(rule, epoch));
CREATE TABLE IF NOT EXISTS quorum_vta_trades(
  rule TEXT NOT NULL, entry_epoch INTEGER NOT NULL, side INTEGER NOT NULL, entry REAL NOT NULL, stop REAL NOT NULL,
  target REAL NOT NULL, risk REAL NOT NULL, cost REAL NOT NULL, risk_usd REAL NOT NULL, fits_cap INTEGER NOT NULL,
  capped_from REAL, bars INTEGER NOT NULL, status TEXT NOT NULL, exit_epoch INTEGER, exit_price REAL, r REAL, pnl_usd REAL,
  checked_epoch INTEGER NOT NULL, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL,
  PRIMARY KEY(rule, entry_epoch));
CREATE INDEX IF NOT EXISTS quorum_vta_trades_open ON quorum_vta_trades(rule, status);
