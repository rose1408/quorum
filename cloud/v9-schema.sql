CREATE TABLE IF NOT EXISTS quorum_session_calendar(symbol TEXT NOT NULL,provider TEXT NOT NULL,utc_date TEXT NOT NULL,evidence_json TEXT NOT NULL,observed_at INTEGER NOT NULL,PRIMARY KEY(symbol,provider,utc_date));
CREATE TABLE IF NOT EXISTS quorum_shadow_accounts(id TEXT PRIMARY KEY,symbol TEXT NOT NULL,provider TEXT NOT NULL,timeframe_seconds INTEGER NOT NULL,strategy_json TEXT NOT NULL,forward_start INTEGER NOT NULL,next_epoch INTEGER NOT NULL,state TEXT NOT NULL,account_json TEXT NOT NULL,created_at INTEGER NOT NULL,updated_at INTEGER NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS quorum_shadow_active ON quorum_shadow_accounts(symbol,provider,timeframe_seconds) WHERE state='ACTIVE';
CREATE INDEX IF NOT EXISTS quorum_shadow_stream ON quorum_shadow_accounts(symbol,provider,timeframe_seconds,created_at);
CREATE TABLE IF NOT EXISTS quorum_shadow_bars(account_id TEXT NOT NULL,epoch INTEGER NOT NULL,evidence_json TEXT NOT NULL,PRIMARY KEY(account_id,epoch));
INSERT OR IGNORE INTO quorum_schema(version,description) VALUES(5,'Provider session observations and persistent prospective shadow accounts');
CREATE TABLE IF NOT EXISTS quorum_strategy_lifecycle(symbol TEXT NOT NULL,provider TEXT NOT NULL,timeframe_seconds INTEGER NOT NULL,strategy_id TEXT NOT NULL,status TEXT NOT NULL,evidence_json TEXT NOT NULL,updated_at INTEGER NOT NULL,PRIMARY KEY(symbol,provider,timeframe_seconds,strategy_id));
CREATE TABLE IF NOT EXISTS quorum_lifecycle_checkpoints(trial_id TEXT PRIMARY KEY,processed_at INTEGER NOT NULL);
