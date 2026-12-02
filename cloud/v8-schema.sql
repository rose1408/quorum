CREATE TABLE IF NOT EXISTS quorum_v8_jobs (id TEXT PRIMARY KEY,symbol TEXT NOT NULL,provider TEXT NOT NULL,timeframe_seconds INTEGER NOT NULL,cutoff INTEGER NOT NULL,state TEXT NOT NULL,variants_json TEXT NOT NULL,snapshot_json TEXT NOT NULL,scores_json TEXT NOT NULL,created_at INTEGER NOT NULL,updated_at INTEGER NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS quorum_v8_one_running ON quorum_v8_jobs(symbol,provider,timeframe_seconds) WHERE state='RUNNING';
CREATE INDEX IF NOT EXISTS quorum_v8_jobs_stream ON quorum_v8_jobs(symbol,provider,timeframe_seconds,cutoff);
INSERT OR IGNORE INTO quorum_schema(version,description) VALUES(4,'Resumable V8 research jobs and immutable data snapshots');
