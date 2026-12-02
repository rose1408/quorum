INSERT OR IGNORE INTO quorum_provider_gateway VALUES ('BIQUOTE_AGGREGATE','CLOSED','INITIAL_PROBE_PENDING',0,0,0,0);
INSERT OR IGNORE INTO quorum_markets(symbol,provider,provider_symbol,asset_class,timeframe_seconds,enabled) VALUES ('XAUUSD','BIQUOTE_AGGREGATE','XAUUSD','METAL',300,1),('XAUUSD','BIQUOTE_AGGREGATE','XAUUSD','METAL',900,1),('US30','BIQUOTE_AGGREGATE','US30','STOCK_INDEX',300,1);
INSERT OR IGNORE INTO quorum_schema(version,description) VALUES(7,'Source-separated independent aggregate REST collection');
