// Strategy library: every strategy Quorum has researched, per market, with its verdict, plain-language rules and how to
// test it on a demo account. No imports (the Worker inlines it). Advisory research only; nothing here places an order.
// Times are Philippine time (UTC+8), the clock the rules were written in.

export const PINE_DIP=`//@version=5
// Quorum US30 Monday dip, Philippine time. Written from the rule definition; paste into the Pine Editor and Add to chart (5 minute US30 chart).
strategy("Quorum US30 Monday dip (PHT)", overlay=true, initial_capital=10000, default_qty_type=strategy.fixed, default_qty_value=1, process_orders_on_close=true)
maDays   = input.int(25, "Average length (days)", minval=2)
stopPct  = input.float(5.0, "Stop loss %", minval=0.1) / 100
useDaily = input.bool(false, "Use TradingView daily bars for the average (if the chart holds less than 30 days of 5m history)")
tz = "Asia/Manila"
wd = dayofweek(time_close, tz)
mn = hour(time_close, tz) * 60 + minute(time_close, tz)
inWindow = (wd == dayofweek.monday and mn >= 7 * 60 + 4) or (wd == dayofweek.tuesday and mn < 7 * 60)
// daily closes where a trading day starts at 07:00 Manila time
dayId = math.floor((time / 1000 + 8 * 3600 - 7 * 3600) / 86400)
var closes = array.new_float()
var int curDay = na
var float lastClose = na
if na(curDay)
    curDay := dayId
else if dayId != curDay
    array.push(closes, lastClose)
    curDay := dayId
lastClose := close
n = array.size(closes)
ownMa = n >= maDays ? array.avg(array.slice(closes, n - maDays, n)) : na
dailyMa = request.security(syminfo.tickerid, "D", ta.sma(close, maDays)[1], lookahead = barmerge.lookahead_on)
ma = useDaily ? dailyMa : ownMa
plot(ma, "Average", color.orange)
var bool fired = false
if not inWindow
    fired := false
dip = inWindow and not na(ma) and close < ma and not fired
if dip and strategy.position_size == 0
    strategy.entry("Dip", strategy.long)
    fired := true
    alert("US30 Monday dip: BUY now. Stop " + str.tostring(close * (1 - stopPct), "#.##") + ". Close Wednesday 04:55 Manila time.", alert.freq_once_per_bar)
if strategy.position_size > 0
    strategy.exit("Stop", "Dip", stop = strategy.position_avg_price * (1 - stopPct))
exitDue = wd >= dayofweek.thursday or (wd == dayofweek.wednesday and mn >= 4 * 60 + 55)
if exitDue and strategy.position_size > 0
    strategy.close("Dip", comment = "Wednesday 04:55 exit")
    alert("US30 Monday dip: CLOSE the position now.", alert.freq_once_per_bar)
`;

export const PINE_ALLDAY=`//@version=5
// Quorum US30 all-day-long, Philippine time. Written from the rule definition; paste into the Pine Editor and Add to chart (5 minute US30 chart).
strategy("Quorum US30 all-day-long (PHT)", overlay=true, initial_capital=10000, default_qty_type=strategy.fixed, default_qty_value=1, process_orders_on_close=true)
stopPct = input.float(5.0, "Stop loss %", minval=0.1) / 100
tz = "Asia/Manila"
mn = hour(time_close, tz) * 60 + minute(time_close, tz)
dayKey = year(time_close, tz) * 10000 + month(time_close, tz) * 100 + dayofmonth(time_close, tz)
inEntry = mn >= 7 * 60 + 5 and mn < 7 * 60 + 10
var int entryDay = na
if inEntry and strategy.position_size == 0
    strategy.entry("Long", strategy.long)
    entryDay := dayKey
    alert("US30 all-day-long: BUY now. Stop " + str.tostring(close * (1 - stopPct), "#.##") + ". Close tomorrow 05:50 Manila time.", alert.freq_once_per_bar)
if strategy.position_size > 0
    strategy.exit("Stop", "Long", stop = strategy.position_avg_price * (1 - stopPct))
exitDue = not na(entryDay) and dayKey > entryDay and mn >= 5 * 60 + 50
if exitDue and strategy.position_size > 0
    strategy.close("Long", comment = "05:50 exit")
    alert("US30 all-day-long: CLOSE the position now.", alert.freq_once_per_bar)
`;

const dipPine=(sym,ma,startMin)=>PINE_DIP.replaceAll("US30",sym).replace("input.int(25,","input.int("+ma+",").replace("mn >= 7 * 60 + 4","mn >= "+startMin).replace("5 minute "+sym+" chart","5 minute "+sym+" chart (Monday window opens at the minute shown in the script)");
export const PINE={us30_weekly_dip:{file:"quorum-us30-monday-dip.pine",text:PINE_DIP},us30_all_day_long:{file:"quorum-us30-all-day-long.pine",text:PINE_ALLDAY}};

const DEMO_STEPS=(sym,extra)=>[
  `Open a demo account on Exness and find the symbol (usually "${sym}"). Use the smallest lot your broker allows (shown in the symbol specification) while testing.`,
  ...extra,
  "Keep a note of every trade: time, entry, stop, exit. Compare after at least 10 trades with what Quorum recorded.",
];

// status: CANDIDATE (worth a live paper test), NO_EDGE (tested, not recommended), WATCH (researched, too little data)
export const STRATEGIES=[
  {id:"us30_weekly_dip",market:"US30",name:"Monday dip",ruleId:"us30_weekly_dip",status:"CANDIDATE",
   verdict:"The one researched candidate. +0.36% per trade after assumed costs on 8 years of MT5 data (t 2.6, p 0.015). Flat in 2022-2023, positive in the other periods. Not yet proven live.",
   rules:{entry:"From Monday 07:04 Manila time, buy US30 on the first 5-minute candle that closes below its 25-day average of daily closes. Once per week.",
     stop:"5% below the entry price.",exit:"Close the trade on Wednesday at 04:55 Manila time.",size:"Smallest lot (0.01 on Exness) while testing.",
     clock:"Entry window opens Sunday 23:04 UTC (Monday 07:04 Manila); exit Tuesday 20:55 UTC (Wednesday 04:55 Manila)."},
   evidence:["us30_dip","us30_profile"],pine:"us30_weekly_dip",
   demo:DEMO_STEPS("US30",[
     "TradingView: open the US30 chart on 5 minutes, open the Pine Editor, paste the script below, press Add to chart. The Strategy Tester shows what the rule did on the history the chart holds.",
     "For live alerts: right-click the chart, Add alert, pick this strategy and choose \"alert() function calls only\". You get a message at the entry candle with the stop level and again at the exit.",
     "When the alert arrives, place the buy on the Exness demo at that price with the stop it gives. Close it by hand on Wednesday 04:55 Manila time if it has not been stopped out.",
     "No alert? Quorum's own check is the Live state line on this card: it says whether the window is open and whether a signal fired."]),
   caveats:["Only about 1 trade a week, so expect many weeks with nothing to do.","Costs on US30 are assumed, not read from Exness: confirm the real spread on your demo.","A 5% stop is wide; at 0.01 lot the money risk is small but it is still the rule that was researched."]},
  {id:"us30_all_day_long",market:"US30",name:"All-day-long",ruleId:"us30_all_day_long",status:"NO_EDGE",
   verdict:"Tested on 8 years of MT5 data: no edge after costs. Available to test on a demo if you want to see it yourself, but Quorum does not recommend it.",
   rules:{entry:"Every day, buy US30 on the 5-minute candle that closes between 07:05 and 07:10 Manila time.",stop:"5% below the entry price.",exit:"Close on the next day at 05:50 Manila time.",size:"Smallest lot (0.01 on Exness) while testing.",clock:"Entry 23:05 UTC the day before; exit 21:50 UTC."},
   evidence:["us30_allday"],pine:"us30_all_day_long",
   demo:DEMO_STEPS("US30",["TradingView: paste the script below into the Pine Editor on a 5-minute US30 chart and press Add to chart.","Use alert() function calls only, the same way as for the Monday dip, and place the demo order by hand when it fires."]),
   caveats:["One trade every day, so costs add up fast.","The research found no edge: treat any good-looking demo week as noise."]},
  {id:"xau_fusion",market:"XAUUSD",name:"Premium Fusion (your rule)",ruleId:"xau_fusion",status:"NO_EDGE",
   verdict:"Your Premium Fusion rule is ported and evaluated live by Quorum on gold M15. No edge was found on 8 years of history, and gold volatility doubled in 2026.",
   rules:{entry:"As in your own TradingView script, ported to Quorum and checked against its Python engine.",stop:"As defined in the rule (ATR-based).",exit:"Partial take-profit then trailing stop, as in the rule.",size:"0.01 lot (1 ounce).",clock:"Evaluated on every closed M15 candle."},
   evidence:["gold_simple10","gold_horizon","gold_profile"],pine:null,
   demo:["Run your own Premium Fusion script on TradingView; it is the same rule, so no new script is needed.","Quorum's Live state line shows what the cloud copy of the rule sees. A signal there is research evidence, not an instruction."],
   caveats:["Not proven profitable on history.","Gold is now twice as volatile as in earlier years: size and stop distance mean something different."]},
  {id:"gold_scalp",market:"XAUUSD",name:"Quick trades on M5 and M15",ruleId:null,status:"NO_EDGE",
   verdict:"Nine scalping variants tested (breakouts, EMA pullback, RSI(2), impulse continue and fade, London and New York opening ranges). Every one loses after 0.30 USD per ounce costs.",
   rules:{entry:"Nine pre-registered variants; see the evidence for each.",stop:"Per variant.",exit:"Per variant.",size:"0.01 lot (1 ounce).",clock:"M5 and M15."},
   evidence:["gold_scalp"],pine:null,demo:["Nothing to run: the research found no scalping rule worth testing on a demo account."],
   caveats:["Scalps trade thousands of times, so cost dominates."]},
  {id:"gold_overnight",market:"XAUUSD",name:"Overnight reopening drift",ruleId:null,status:"WATCH",
   verdict:"Worth a forward demo test, not yet a candidate. Gold drifts up around 23:00 to 02:00 UTC (07:00 to 10:00 Manila) in every period before costs. After costs it only paid from 2023, as volatility rose, and lost in 2018 to 2022.",
   rules:{entry:"Monday to Thursday nights: buy XAUUSD at 23:00 UTC (07:00 Manila the next morning), right after the daily break.",stop:"None was tested: the 3-hour hold was the risk limit. Any stop you add is untested.",exit:"Sell at 02:00 UTC (10:00 Manila). One trade a night, never over a weekend.",size:"0.01 lot (1 ounce).",clock:"Entry 23:00 UTC, exit 02:00 UTC, Monday to Thursday nights."},
   evidence:["gold_overnight"],pine:null,
   demo:DEMO_STEPS("XAUUSD",["Each trading night, write down the spread you see on the demo at 07:00 Manila time. Spreads right after the daily break are the main risk to this idea.","Buy 0.01 lot at 07:00 Manila (23:00 UTC), Monday to Thursday nights. Sell at 10:00 Manila (02:00 UTC).","Judge it only after at least 30 trades (about six weeks): the research average is a few dollars per ounce, so a handful of trades says nothing."]),
   caveats:["Not fully out of sample: the 3-hour block was chosen after the single hours had been seen.","Gold rose strongly in 2025 and 2026; the recent profit may be the trend, not a stable pattern.","Costs are assumed; the real spread at 23:00 UTC is probably higher."]},
  {id:"gold_news",market:"XAUUSD",name:"News reaction (NFP, FOMC)",ruleId:null,status:"NO_EDGE",
   verdict:"Entering after the first 15-minute bar of a release, continuing or fading it, loses money. Continuing NFP is significantly negative in 2018-2023: the first move tends to overshoot.",
   rules:{entry:"After the first 15-minute bar of NFP or FOMC, continue or fade it.",stop:"Per variant.",exit:"Per variant.",size:"0.01 lot (1 ounce).",clock:"Release times come from the economic calendar Quorum collects."},
   evidence:["gold_news","news_pipeline"],pine:null,demo:["Nothing to run. Quorum keeps collecting consensus and actual figures so this can be retested when more releases are stored."],
   caveats:["FOMC samples are tiny and flip sign."]},
  {id:"btc_zone_break",market:"BTCUSD",name:"Zone Break (your ZoneBreak bot)",ruleId:null,status:"NO_EDGE",
   verdict:"Your ZoneBreak rule on Bitcoin showed nothing after assumed costs on 5 years of history (1,486 trades, about 0.01% per trade, negative in 2022-23). BTCUSD stays in Quorum as a 24/7 market for continuous research; Quorum is collecting and researching it now and will report after a week.",
   rules:{entry:"Zone 11:00 to 15:00 Manila time; buy stop at the top and sell stop at the bottom placed at 15:00. One trade a day.",stop:"Other side of the zone.",exit:"Close at 02:00 Manila time the next morning.",size:"Smallest lot allowed: 0.01 (1 lot = 1 BTC).",clock:"Zone 03:00 to 07:00 UTC; close 18:00 UTC."},
   evidence:["btc_zone"],pine:null,demo:["Nothing new to run: your own ZoneBreak bot is the same rule. Quorum has not found an edge in it.","Quorum is collecting BTCUSD candles now; a first review of what it has learned is planned after one week."],
   caveats:["Weekend spreads on crypto are wider than the assumed cost.","Only about 5.5 years of history."]},
  {id:"gold_zone_break",market:"XAUUSD",name:"Zone Break (your ZoneBreak bot)",ruleId:null,status:"NO_EDGE",
   verdict:"Your ZoneBreak rule on gold: about +0.02% per trade at the base cost, negative at the stress cost (3,382 trades). The same rule on silver loses clearly. No edge found.",
   rules:{entry:"Zone 09:05 to 12:05 Manila time; buy stop at the top and sell stop at the bottom placed at 12:05.",stop:"1% of price.",exit:"Close at 00:55 Manila time the next morning.",size:"0.01 lot (1 ounce).",clock:"Zone 01:05 to 04:05 UTC; close 16:55 UTC."},
   evidence:["gold_zone"],pine:null,demo:["Nothing new to run: your own ZoneBreak bot is the same rule."],caveats:["Costs are assumptions."]},
  // VTA academy (Vanguard/Top Gun Trading Academy) setups, researched in the owner's MTF Scalper on Exness XAUUSDm 2023-2026
  // (0.01 lot, cost >= 0.25 USD per ounce, shorts on the ask). The three WATCH entries run as Quorum paper tests (cloud/vta.mjs).
  {id:"vta_asia_breakout",market:"XAUUSD",name:"Asia breakout with a $9 stop limit (MTF Scalper research)",ruleId:null,status:"WATCH",
   verdict:"Paper test running. +19.4R over 333 trades in 2023-2026 (PF 1.10, max drawdown 21R), but almost all of it in 2025-26 (+17.8R; 2023-24 +1.6R). Thin edge that depends on the H1 trend filter.",
   rules:{entry:"Asia range = 08:00-15:00 Manila high/low. The first M15 close outside it between 15:00 and 19:00 Manila decides the day; trade it only in the direction of the last closed H1 EMA 50 vs EMA 200.",
     stop:"Middle of the Asia range, but never more than $9 from the entry (0.01 lot).",exit:"Target 1.5x the stop; close at 00:00 Manila (16:00 UTC) if neither is hit.",size:"0.01 lot.",clock:"Signal window 07:00-11:00 UTC."},
   evidence:[],pine:null,
   demo:["Quorum books this as a paper trade automatically; the MTF Scalper research tab shows each trade.","In TradingView the owner's PF setups script (Asia breakout, Stop limit 9) draws the same signal on M15."],
   caveats:["Most of the profit came in 2025-26; earlier years were flat.","A $9 stop is 1.5% of a $600 account: the maximum risk per trade.","Quorum's gold candles are an aggregate feed, not Exness prices."]},
  {id:"vta_momentum_stall",market:"XAUUSD",name:"Momentum stall (MTF Scalper research)",ruleId:null,status:"WATCH",
   verdict:"Paper test running. +42.7R over 139 trades (PF 1.46, max drawdown 9.8R), positive in both halves (2023-24 +21.7R, 2025-26 +20.9R). The strongest of these research results, but only about 0.7 trades a week.",
   rules:{entry:"M5: three strong candles (body at least 0.6 ATR), then 1-3 small candles (body under 0.3 ATR), then a candle the other way that closes beyond the small ones. Trade against the stalled move, only in the H1 EMA 50/200 direction. Not in the London or New York opening half-hour.",
     stop:"0.1 ATR beyond the extreme of the stalled move.",exit:"Target 3x the stop; close after 8 hours.",size:"0.01 lot.",clock:"Any gold trading hour except 07:00-07:30 and 14:30-15:00 UTC."},
   evidence:[],pine:null,demo:["Quorum books this as a paper trade automatically; see the MTF Scalper research tab.","TradingView: PF setups script, setup C, on M5."],
   caveats:["Picked from 6 variants: some of the result may be selection.","About one trade every week and a half: judge it only after 15-30 trades."]},
  {id:"vta_hypershot",market:"XAUUSD",name:"HYP3RSHOT EMA 5/20 at a key level (MTF Scalper research)",ruleId:null,status:"WATCH",
   verdict:"Paper test running. +28.4R over 345 trades (PF 1.13, max drawdown 22R), mostly in 2025-26 (+26.4R; 2023-24 +2.0R). Borderline.",
   rules:{entry:"M5, 15:00-18:00 and 20:00-00:00 Manila: EMA 5 crosses EMA 20 with price and EMA 20 on the same side of EMA 200, in the H1 trend, at a key level (previous-day or Asia high/low, recent swing) and closing beyond the last 5 candles.",
     stop:"Beyond the last 10 candles' extreme +0.1 ATR (0.5-3 ATR, else 1.5 ATR).",exit:"Target 3x the stop; close after 4 hours.",size:"0.01 lot.",clock:"07:00-10:00 and 12:00-16:00 UTC."},
   evidence:[],pine:null,demo:["Quorum books this as a paper trade automatically; see the MTF Scalper research tab.","TradingView: PF setups script, setup O, on M5."],
   caveats:["Picked from 12 variants.","Thin edge: a small cost increase removes it."]},
  {id:"vta_other_setups",market:"XAUUSD",name:"Other MTF Scalper research setups",ruleId:null,status:"NO_EDGE",
   verdict:"Tested on Exness gold 2023-2026 and rejected: Bollinger/RSI/Stochastic reversal (A), SNRC1 base-rally (B), Fibonacci golden zone (D), 14:14 Manila gold box (G), US30 New York open (H), Hyper Striker look-alike (S), Wyckoff spring of the Asia range (K, -21R), inducement sweep + structure shift (P, -73R; no edge even without costs) and the S/R + candle + EMA 9/21 cross checklist (Q, small raw edge that costs remove).",
   rules:{entry:"See the MTF Scalper research notes for each setup.",stop:"Per setup.",exit:"Per setup.",size:"0.01 lot.",clock:"M5 and M15."},
   evidence:[],pine:null,demo:["Nothing to run: these lost after costs. Their analysis ideas (sessions, levels, confirmation) stay in the playbook (docs/MTF_SCALPER_RESEARCH_PLAYBOOK.md)."],
   caveats:["Rejected on one broker's history; a different cost model could change borderline cases."]},
  {id:"step_q",market:"STEP_INDEX",name:"PF STEP Q (your rule)",ruleId:"step_q",status:"NO_EDGE",
   verdict:"Step Index is a synthetic random walk, so by construction no directional rule can be expected to beat its costs. 14 pre-registered ideas found nothing, and your Step Q rule shows no edge either. Quorum does not suggest trading it for profit. It runs your rule live for evidence only.",
   rules:{entry:"As in your PF STEP Q script, ported to Quorum.",stop:"As defined in the rule.",exit:"As defined in the rule.",size:"Smallest allowed.",clock:"Evaluated on every closed M5 candle."},
   evidence:["step_null","step_profile"],pine:null,
   demo:["Run your own PF STEP Q script on a Deriv demo account; it is the same rule.","Quorum's Live state line shows what the cloud copy of the rule sees."],
   caveats:["There is no edge to find in a random walk: costs, not skill, decide the result.","The only real levers are keeping costs and size small, or not trading it. A demo is useful for practising execution, not for proving a strategy."]},
];

export function strategyPine(id){return Object.hasOwn(PINE,id)?PINE[id]:null;}
