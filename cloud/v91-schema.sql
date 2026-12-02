CREATE TABLE IF NOT EXISTS quorum_provider_gateway(provider TEXT PRIMARY KEY,status TEXT NOT NULL,reason TEXT NOT NULL,failures INTEGER NOT NULL,next_probe_at INTEGER NOT NULL,lease_until INTEGER NOT NULL,updated_at INTEGER NOT NULL);
INSERT OR IGNORE INTO quorum_provider_gateway VALUES ('DERIV_PUBLIC','OPEN','RECOVERY_PROBE_PENDING',0,0,0,0);
INSERT OR IGNORE INTO quorum_schema(version,description) VALUES(6,'Provider gateway circuit and handshake diagnostics');
