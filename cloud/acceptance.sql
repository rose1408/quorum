SELECT worker_id,status,datetime(heartbeat_at,'unixepoch','+8 hours') AS heartbeat_pht FROM quorum_workers;
SELECT symbol,timeframe_seconds,status,failure_count,datetime(last_attempt_at,'unixepoch') AS attempt_utc FROM quorum_collectors ORDER BY symbol,timeframe_seconds;
SELECT symbol,timeframe_seconds,COUNT(*) AS candles,datetime(MAX(epoch),'unixepoch') AS latest_utc FROM quorum_candles GROUP BY symbol,timeframe_seconds;
SELECT symbol,timeframe_seconds,state,COUNT(*) AS trials FROM quorum_cloud_trials GROUP BY symbol,timeframe_seconds,state;
SELECT arm,COUNT(*) AS paper_trades FROM quorum_cloud_paper GROUP BY arm;
