CREATE TABLE IF NOT EXISTS quorum_ct_oauth(id INTEGER PRIMARY KEY CHECK(id=1),state_hash TEXT NOT NULL,expires_at INTEGER NOT NULL,used INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS quorum_ct_vault(id INTEGER PRIMARY KEY CHECK(id=1),cipher TEXT NOT NULL,status TEXT NOT NULL,updated_at INTEGER NOT NULL,lease_until INTEGER NOT NULL);
INSERT OR IGNORE INTO quorum_schema(version,description) VALUES(8,'Disabled cTrader view-only authorization vault and state');
