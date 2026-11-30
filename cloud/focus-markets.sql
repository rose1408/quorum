-- Quorum only. Preserve previous markets and collected data; pause all non-focus markets.
UPDATE quorum_markets SET enabled=0;
INSERT OR IGNORE INTO quorum_markets
(symbol,provider,provider_symbol,asset_class,timeframe_seconds,enabled)
VALUES ('STEP_INDEX','DERIV_PUBLIC','stpRNG','SYNTHETIC',300,0),
       ('US30','DERIV_PUBLIC','OTC_DJI','STOCK_INDEX',300,0),
       ('XAUUSD','DERIV_PUBLIC','frxXAUUSD','METAL',300,0);
-- All disabled until deployment acceptance. Enable explicitly after health check.
SELECT symbol,provider,provider_symbol,timeframe_seconds,enabled
FROM quorum_markets ORDER BY symbol,provider,timeframe_seconds;
