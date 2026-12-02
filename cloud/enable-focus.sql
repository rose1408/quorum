UPDATE quorum_markets SET enabled=CASE WHEN provider='DERIV_PUBLIC' AND ((symbol='STEP_INDEX' AND provider_symbol='stpRNG' AND timeframe_seconds=300)) THEN 1 ELSE 0 END;
SELECT symbol,provider,provider_symbol,timeframe_seconds,enabled FROM quorum_markets ORDER BY symbol,timeframe_seconds;
