"""Writes cloud/advisory-evidence.sql: the curated findings behind the Advisory page. Edit here, regenerate, apply to D1."""
import json
E_=[
("step_null","STEP_INDEX","directional","Step Index: 14 pre-registered directional ideas","NO_EDGE",
 "Donchian breakouts, pullbacks, RSI(2), momentum continue and fade, best/worst hour. With zero cost every average is about zero; after a 0.15-point cost every idea is negative or inconsistent between periods. RSI(2) pullback and one-hour momentum lose significantly.",
 {"ideas":14,"splits":"DEV 2022-12..2024-06, VAL 2024-07..2025-06, HOLD 2025-07..2026-12","buy_and_hold_pct":"-8.9, +5.8, -14.2","only_gross_hit":"1-hour fade in VAL (t 2.5), absent in DEV and HOLD"},
 ["Costs are assumptions from the export's average spread.","Study uses MT5 data, not Deriv ticks."],"study_step.py"),
("step_profile","STEP_INDEX","profile","Step Index behaves like a random walk","CONTEXT",
 "Variance ratio is 0.96 to 1.0 in every year, volatility does not cluster (autocorrelation of absolute returns 0.006), and every hour and weekday has the same range. There is no time-of-day or regime to exploit.",
 {"variance_ratio_48":"0.96-1.00","abs_return_autocorr":0.006,"cost_to_median_range":0.067},
 ["A synthetic index can change its generator without notice."],"profile.py"),
("gold_simple10","XAUUSD","directional","Gold: 10 simple ideas on 8 years of M15","NO_EDGE",
 "Trend, pullback, fade and time-of-day ideas on 2018-2026. Gains in 2024-2026 coincide with gold's 77% rise and were flat or negative before. The rollover-hour long is most likely a spread artifact.",
 {"holdout_gold_rise_pct":77,"best_holdout_total_usd_per_oz":"about +1000 to +1700 with 450 to 820 drawdown"},
 ["Costs are assumptions.","A rising market flatters every long-biased rule."],"study.py"),
("gold_scalp","XAUUSD","scalping","Gold scalping on M5 and M15","NO_EDGE",
 "Nine variants (breakouts, EMA pullback, RSI(2), impulse continue and fade, London and New York opening ranges). Before costs the averages are about zero; after 0.30 USD per ounce per trade every variant is negative in every period. Scalps trade thousands of times, so cost dominates.",
 {"variants":9,"timeframes":"M5 2024-02..2026-11, M15 2018-2026","best_pooled_gross_t":2.5,"cost_base_usd_oz":0.30,"cost_stress_usd_oz":0.60,"example":"RSI(2) on M5: about 27,000 trades in two periods"},
 ["The spread column in the exports is constant, so costs are assumed.","If your real cost is far below 0.30 the gross result is still about zero."],"study_scalp.py"),
("gold_news","XAUUSD","news","Gold reaction to NFP and FOMC","NO_EDGE",
 "Entering after the first 15-minute bar of the release, continuing or fading it, loses money. Continuing NFP is significantly negative in 2018-2023 (t -2.8 to -3.6): the first move tends to overshoot. FOMC samples are tiny and flip sign.",
 {"nfp_events":"2018-2026","fomc_events":"2021-2026 (8, 16 and 23 per period)","cost_usd_oz":"0.40 base, 1.50 stress"},
 ["No consensus or actual data in this test, so it measures reaction only, not surprise.","CPI not included.","News spreads are probably wider than the stress cost."],"study_news.py"),
("gold_horizon","XAUUSD","horizon","Gold 6 to 12 hour trend","NO_EDGE",
 "Twelve-hour variance ratio is above 1 in 8 of 9 years (mild trend), but continuing a 6 or 12 hour move averages about zero before costs and loses after them.",
 {"variance_ratio_48_by_year":"1.03-1.26, 0.91 in 2026"},["Variance ratio is a weak, unstable hint, not a rule."],"study_horizon.py"),
("gold_profile","XAUUSD","profile","How gold behaves","CONTEXT",
 "Volatility clusters strongly (autocorrelation of absolute returns 0.33). The busiest hours are 12:00 to 15:00 UTC (20:00 to 23:00 Manila); 21:00 to 22:00 UTC is the quietest and has the widest spreads. The typical 15-minute range was about 10 to 12 basis points in 2022-2024 and about 24 in 2026.",
 {"busiest_utc_hours":[13,14,15,12,1],"quietest_utc_hours":[21,22,4,23,20],"range_bps_2026":24.0,"cost_to_median_range":0.078},
 ["Past behaviour is not a forecast."],"profile.py"),
("us30_dip","US30","monday_dip","US30 Monday dip (owner rule)","CANDIDATE",
 "Run exactly as specified on 8 years of M15: buy Monday 07:04 Manila when below the 25-day average, 5% stop, close Wednesday 04:55. 154 trades, +0.36% per trade net of 3 points (t 2.6). The same 45-hour holds on other weekdays below the average averaged -0.02%, and a permutation test gives p 0.015. Positive in 2018-21 (+0.55%) and 2024-26 (+0.50%), flat in 2022-23 (+0.04%). Above-average Mondays: +0.01%.",
 {"trades":154,"mean_pct_net":0.356,"t":2.63,"permutation_p":0.015,"by_period_pct":"+0.55, +0.04, +0.50","control_other_weekdays_pct":-0.016,"max_drawdown_pct_points":11.1},
 ["Many tests were run overall, so one p of 0.015 can still be luck.","The index doubled over the sample, so part of any long bias is drift.","No effect in 2022-23.","Cost and weekly-open gap risk are assumptions.","Cloud paper trading uses Biquote candles seeded with MT5 daily closes (about 0.1% feed difference)."],"study_us30_rules.py"),
("us30_allday","US30","all_day_long","US30 all day long (owner rule)","NO_EDGE",
 "Daily entry at 07:05 Manila, 5% stop, exit 05:50 the next morning: 690 trades, about -9 points per trade net, no consistent period.",
 {"trades":690,"mean_points_net":-8.8,"t":-0.6},["Costs are assumptions."],"study_us30_rules.py"),
("us30_horizon","US30","horizon","US30 multi-hour fade","NO_EDGE",
 "The 12-hour variance ratio is below 1 in 7 of 9 years (mild mean reversion), but fading 6 and 12 hour moves averages about zero before costs and flips sign between periods.",
 {"variance_ratio_48_by_year":"0.66-1.08"},["Weak hint only."],"study_horizon.py"),
("us30_profile","US30","profile","How US30 behaves","CONTEXT",
 "Busiest 13:00 to 15:00 and 19:00 UTC; Sunday evening and Monday drift positive (t 2.1 and 3.1); volatility clusters (0.40); 2020 was the most volatile year, 2024 the calmest.",
 {"busiest_utc_hours":[14,15,13,19,16],"weekday_t":"Mon 3.1, Sun 2.1"},["Part of the positive drift is the index's long rise."],"profile.py"),
("data_limits","ALL","data","What the research can and cannot see","CONTEXT",
 "Live Biquote history for gold and US30 is days to weeks, which is why most automated research trials are rejected for short history. Step Index candles come from Deriv through GitHub Actions with a Worker fallback. Offline studies use your MT5 exports, whose prices differ from Biquote by about 0.1%. Exness tick history is not available.",
 {"cloud_trials":22,"completed":2,"rejected_short_history":17},["Costs everywhere are assumptions until measured on your broker."],"audit 2026-12-03"),
("news_pipeline","ALL","news","Economic calendar collection","PENDING",
 "Release time, consensus and previous come from a public weekly calendar feed; actuals come from the BLS public API for NFP, unemployment, earnings and CPI. The first real actual arrives with Friday's NFP. FOMC and other releases have no actual source yet.",
 {"table":"quorum_news_events"},["The surprise test needs months of rows."],"news-core.mjs"),
]
def q(s): return "'"+str(s).replace("'","''")+"'"
lines=["INSERT OR REPLACE INTO quorum_advisory_evidence(id,market,topic,title,verdict,summary,stats_json,caveats_json,source,updated_at) VALUES"]
rows=[]
for id,m,t,title,v,s,st,cv,src in E_:
    rows.append("(%s,%s,%s,%s,%s,%s,%s,%s,%s,unixepoch())"%(q(id),q(m),q(t),q(title),q(v),q(s),q(json.dumps(st,separators=(',',':'))),q(json.dumps(cv)),q(src)))
open("../../cloud/advisory-evidence.sql","w").write("\n".join(lines)+"\n"+",\n".join(rows)+";\n")
print(len(rows),"rows")
