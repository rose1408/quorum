CREATE TABLE IF NOT EXISTS quorum_ct_oauth(id INTEGER PRIMARY KEY CHECK(id=1),state_hash TEXT NOT NULL,expires_at INTEGER NOT NULL,used INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS quorum_ct_vault(id INTEGER PRIMARY KEY CHECK(id=1),cipher TEXT NOT NULL,status TEXT NOT NULL,updated_at INTEGER NOT NULL,lease_until INTEGER NOT NULL);
INSERT OR IGNORE INTO quorum_schema(version,description) VALUES(8,'Disabled cTrader view-only authorization vault and state');
INSERT OR IGNORE INTO quorum_markets(symbol,provider,provider_symbol,asset_class,timeframe_seconds,enabled) VALUES ('STEP_INDEX','DERIV_CTRADER_DEMO','VERIFIED_ACCOUNT_MAPPING_REQUIRED','SYNTHETIC',300,0);
INSERT OR IGNORE INTO quorum_provider_gateway VALUES ('DERIV_CTRADER_DEMO','OPEN','AWAITING_APPROVAL',0,0,0,0);
