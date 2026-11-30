-- Apply ONLY in quorum-ai-research-db. Idempotent, non-destructive.
CREATE TABLE IF NOT EXISTS quorum_cloud_trials (
 id TEXT PRIMARY KEY, symbol TEXT NOT NULL, provider TEXT NOT NULL,
 timeframe_seconds INTEGER NOT NULL, policy TEXT NOT NULL, cutoff INTEGER NOT NULL,
 created_at INTEGER NOT NULL, forward_start INTEGER NOT NULL, state TEXT NOT NULL,
 plan_json TEXT NOT NULL, result_json TEXT, completed_at INTEGER,
 UNIQUE(symbol,provider,timeframe_seconds,policy,cutoff)
);
CREATE INDEX IF NOT EXISTS quorum_cloud_trials_stream ON quorum_cloud_trials
(symbol,provider,timeframe_seconds,policy,state,cutoff);
CREATE UNIQUE INDEX IF NOT EXISTS quorum_cloud_one_frozen ON quorum_cloud_trials
(symbol,provider,timeframe_seconds,policy) WHERE state='FROZEN';
CREATE TABLE IF NOT EXISTS quorum_cloud_paper (
 trial_id TEXT NOT NULL, arm TEXT NOT NULL, epoch INTEGER NOT NULL,
 evidence_json TEXT NOT NULL, PRIMARY KEY(trial_id,arm,epoch)
);
INSERT OR IGNORE INTO quorum_schema(version,description)
VALUES(2,'Bounded cloud research and prospective paper trials');
INSERT OR IGNORE INTO quorum_markets(symbol,provider,provider_symbol,asset_class,timeframe_seconds,enabled)
VALUES ('STEP_INDEX','DERIV_PUBLIC','stpRNG','SYNTHETIC',300,0),
('US30','DERIV_PUBLIC','OTC_DJI','STOCK_INDEX',300,0),
('XAUUSD','DERIV_PUBLIC','frxXAUUSD','METAL',300,0),
('XAUUSD','DERIV_PUBLIC','frxXAUUSD','METAL',900,0);
