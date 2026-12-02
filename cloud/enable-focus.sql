UPDATE quorum_markets SET enabled=CASE WHEN provider='DERIV_PUBLIC' AND ((symbol='STEP_INDEX' AND provider_symbol='stpRNG' AND timeframe_seconds=300) OR (symbol='XAUUSD' AND provider_symbol='frxXAUUSD' AND timeframe_seconds IN (300,900))) THEN 1 ELSE 0 END;
SELECT symbol,provider,provider_symbol,timeframe_seconds,enabled FROM quorum_markets ORDER BY symbol,timeframe_seconds;
