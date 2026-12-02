CREATE TABLE IF NOT EXISTS quorum_strategy_registry (symbol TEXT NOT NULL,provider TEXT NOT NULL,timeframe_seconds INTEGER NOT NULL,strategy_id TEXT NOT NULL,definition_json TEXT NOT NULL,created_at INTEGER NOT NULL,PRIMARY KEY(symbol,provider,timeframe_seconds,strategy_id));
CREATE TABLE IF NOT EXISTS quorum_discovery_events (id TEXT PRIMARY KEY,symbol TEXT NOT NULL,provider TEXT NOT NULL,timeframe_seconds INTEGER NOT NULL,event_type TEXT NOT NULL,message TEXT NOT NULL,created_at INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS quorum_discovery_events_stream ON quorum_discovery_events(symbol,provider,timeframe_seconds,created_at);
CREATE INDEX IF NOT EXISTS quorum_discovery_events_time ON quorum_discovery_events(created_at);
INSERT OR IGNORE INTO quorum_schema(version,description) VALUES(3,'Versioned autonomous strategy discovery and event registry');
