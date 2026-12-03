// Advisory view and rule-based explainer. No imports, so the Worker can inline it (see build-single.mjs).
// Everything shown is built from stored evidence (quorum_advisory_evidence), market profiles, live rule state and the news table.
// The explainer restates stored findings and their caveats; it is not a language model and it cannot create new evidence.
// Advisory research only. Nothing here places an order or changes a rule.

const MARKETS=[
  {symbol:"STEP_INDEX",label:"Step Index",stance:"NO_EDGE",headline:"A synthetic random walk: no directional rule can be expected to beat its costs. Quorum does not suggest trading it for profit; use a demo only to practise execution."},
  {symbol:"XAUUSD",label:"XAUUSD (gold)",stance:"NO_EDGE",headline:"No scalping, news-reaction or multi-hour rule survives costs. One overnight pattern is worth a forward demo test. Volatility and session timing are the useful knowledge."},
  {symbol:"US30",label:"US30",stance:"ONE_CANDIDATE",headline:"One candidate: your Monday dip rule, under live paper test. The all-day-long rule has no evidence."},
  {symbol:"USTEC",label:"USTEC (Nasdaq 100)",stance:"ONE_CANDIDATE",headline:"One candidate: your Monday-to-Wednesday dip rule, now under live paper test. The all-day-long rule loses."},
  {symbol:"DE30",label:"DE30 (DAX)",stance:"ONE_CANDIDATE",headline:"One candidate: your Monday-to-Wednesday dip rule, now under live paper test. The all-day-long rule shows nothing."},
  {symbol:"BTCUSD",label:"BTCUSD (Bitcoin)",stance:"NO_EDGE",headline:"Newly added as the 24/7 market. Your Zone Break rule shows nothing; Quorum is collecting and researching it and reports after a week."},
];
const parse=s=>{try{return s?JSON.parse(s):null}catch{return null}};
const median=a=>{const s=a.filter(Number.isFinite).sort((x,y)=>x-y);return s.length?s[Math.floor(s.length/2)]:null};
const r1=x=>Number.isFinite(x)?Math.round(x*10)/10:null;

// ---- Live conditions: recomputed every hour from the stored closed candles ----
export const LIVE_STREAMS=[["STEP_INDEX","DERIV_PUBLIC",300],["XAUUSD","BIQUOTE_AGGREGATE",900],["XAUUSD","BIQUOTE_AGGREGATE",300],["US30","BIQUOTE_AGGREGATE",300],["USTEC","BIQUOTE_AGGREGATE",300],["DE30","BIQUOTE_AGGREGATE",300],["BTCUSD","BIQUOTE_AGGREGATE",300]];
const bps=r=>r.close>0?(r.high-r.low)/r.close*1e4:null;
// rows: closed candles in time order. baseline: typical bar range in bps over the long history, when the timeframe matches.
export function computeLive(rows,now,tf,baseline=null){
  const ok=rows.filter(r=>Number.isFinite(bps(r)));
  if(ok.length<20)return {status:"INSUFFICIENT_DATA",bars:ok.length};
  const all=ok.map(bps),last24=ok.filter(r=>r.epoch>=now-86400),last4=ok.filter(r=>r.epoch>=now-4*3600);
  const med7=median(all),med24=last24.length>=12?median(last24.map(bps)):null,med4=last4.length>=6?median(last4.map(bps)):null;
  const ref=baseline&&baseline>0?baseline:med7,refName=baseline&&baseline>0?"long history":"stored week";
  const ratio=med24!=null&&ref?med24/ref:null;
  const regime=ratio==null?"UNKNOWN":ratio>1.5?"HIGH":ratio<0.67?"LOW":"NORMAL";
  const hours={};for(const r of ok){const h=new Date(r.epoch*1000).getUTCHours();(hours[h]??=[]).push(bps(r));}
  const hourRange=Object.fromEntries(Object.entries(hours).map(([h,v])=>[h,r1(v.reduce((a,b)=>a+b,0)/v.length)]));
  const first24=last24[0],lastBar=ok.at(-1);
  return {status:"OK",bars:ok.length,span_hours:Math.round((lastBar.epoch-ok[0].epoch)/3600),last_epoch:lastBar.epoch,last_close:lastBar.close,
    median_range_bps_week:r1(med7),median_range_bps_24h:r1(med24),median_range_bps_4h:r1(med4),reference_bps:r1(ref),reference:refName,
    range_ratio_24h:ratio==null?null:Math.round(ratio*100)/100,regime,
    change_24h_pct:first24&&first24.open>0?Math.round((lastBar.close/first24.open-1)*10000)/100:null,
    stored_bars_24h:last24.length,expected_bars_24h:Math.round(86400/tf),hour_range_bps:hourRange};
}
export async function refreshLive(db,now){
  const last=await db.prepare("SELECT MAX(computed_at) AS t FROM quorum_live_profile").first().catch(()=>null);
  if(last?.t&&now-last.t<3300)return 0;
  let done=0;
  const profs=(await db.prepare("SELECT symbol,timeframe_seconds,profile_json FROM quorum_market_profile").all().catch(()=>({results:[]}))).results??[];
  for(const [symbol,provider,tf] of LIVE_STREAMS){
    const rows=(await db.prepare("SELECT epoch,open,high,low,close FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=? AND epoch>=? ORDER BY epoch").bind(symbol,provider,tf,now-7*86400).all()).results??[];
    const pr=profs.find(x=>x.symbol===symbol&&x.timeframe_seconds===tf),base=pr?parse(pr.profile_json)?.median_bar_range_bps:null;
    const out=computeLive(rows,now,tf,Number.isFinite(base)?base:null);
    await db.prepare("INSERT INTO quorum_live_profile(symbol,provider,timeframe_seconds,computed_at,live_json) VALUES (?,?,?,?,?) ON CONFLICT(symbol,provider,timeframe_seconds) DO UPDATE SET computed_at=excluded.computed_at,live_json=excluded.live_json").bind(symbol,provider,tf,now,JSON.stringify(out)).run();
    done++;
  }
  return done;
}

// Sunday 23:04 UTC is Monday 07:04 Manila, the Monday dip entry.
export function nextMondayDipEntry(now){
  const d=new Date(now*1000);let t=Date.UTC(d.getUTCFullYear(),d.getUTCMonth(),d.getUTCDate(),23,4,0)/1000;
  while(new Date(t*1000).getUTCDay()!==0||t<=now)t+=86400;
  return t;
}

export function buildSuggestions(ctx){
  const out=[],ev=ctx.evidence,has=id=>ev.some(e=>e.id===id);
  const gold=ctx.profiles.XAUUSD,yr=gold?.year_range_bps||{},years=Object.keys(yr).sort(),last=years.at(-1),prior=median(years.slice(0,-1).map(y=>yr[y]));
  const volRatio=last&&prior?r1(yr[last]/prior):null,goldPx=ctx.live.XAUUSD?.last_close,rangeUsd=goldPx&&gold?r1(goldPx*gold.median_bar_range_bps*1e-4):null;
  const dip=ctx.live.us30DipState,nextEntry=nextMondayDipEntry(ctx.now);
  out.push({id:"step-expect-nothing",market:"STEP_INDEX",action:"AVOID_EXPECTING_EDGE",confidence:"MEDIUM",
    title:"Do not expect a directional rule to earn on Step Index",
    summary:"Fourteen pre-registered ideas found nothing after costs, and the index behaves like a random walk. Treat any good paper streak as luck until it repeats on unseen data.",
    evidenceIds:["step_null","step_profile","data_limits"].filter(has),live:{}});
  out.push({id:"step-few-small",market:"STEP_INDEX",action:"REDUCE_TRADING",confidence:"MEDIUM",
    title:"If you trade it anyway: fewer trades, small size",
    summary:"The round-trip cost is about 7% of a typical 5-minute bar's range, so every extra trade is a guaranteed small loss with no edge to pay for it. Use it as a low-cost test bed for execution and risk handling.",
    evidenceIds:["step_profile","step_null"].filter(has),live:{}});
  out.push({id:"gold-no-scalp",market:"XAUUSD",action:"DO_NOT_TRADE_RULE",confidence:"MEDIUM",
    title:"Do not run scalping or news-reaction rules on gold",
    summary:"Gross averages are about zero on M5 and M15, after-news entries lose, and costs turn every variant negative. The 2024-2026 gains followed gold's 77% rise.",
    evidenceIds:["gold_scalp","gold_news","gold_simple10","gold_horizon"].filter(has),live:{}});
  out.push({id:"gold-size-by-volatility",market:"XAUUSD",action:"SIZE_BY_VOLATILITY",confidence:"MEDIUM",
    title:"Size gold by today's volatility, not by habit",
    summary:volRatio?`The typical 15-minute range in ${last} is ${volRatio}x its earlier median`+(rangeUsd?`, about $${rangeUsd} per ounce at the latest stored price`:"")+". A fixed-size stop is therefore much looser or tighter in money terms than it was a year ago; at 0.01 lot (1 oz) one such move is that many dollars.":"Volatility changes by year; read the profile below before choosing stop and size.",
    evidenceIds:["gold_profile"].filter(has),live:{volRatio,rangeUsd,year:last}});
  out.push({id:"gold-timing",market:"XAUUSD",action:"AVOID_HOURS",confidence:"MEDIUM",
    title:"Avoid the 21:00 to 22:00 UTC rollover; the 12:00 to 15:00 UTC window carries the most movement",
    summary:"That is 05:00 to 06:00 Manila (rollover, thin and wide-spread) versus 20:00 to 23:00 Manila (busiest). Busy hours move more but did not produce a rule that beats costs.",
    evidenceIds:["gold_profile","gold_scalp"].filter(has),live:{}});
  out.push({id:"gold-wait-news",market:"XAUUSD",action:"WAIT_FOR_DATA",confidence:"LOW",
    title:"Wait for consensus-versus-actual data before testing a news rule",
    summary:`The reaction-only test found nothing; a surprise-based test needs actuals. ${ctx.news.withActual} calendar events have an actual so far, ${ctx.news.total} are stored. Friday's NFP is the first with an official actual.`,
    evidenceIds:["gold_news","news_pipeline"].filter(has),live:{withActual:ctx.news.withActual,total:ctx.news.total}});
  const dipLive={ruleStatus:dip?.status??"NOT_EVALUATED",bars:dip?.bars??0,nextEntryEpoch:nextEntry,lastSignal:dip?.last_signal_epoch??null,seeded:ctx.live.seedDays>0,seedDays:ctx.live.seedDays};
  out.push({id:"us30-paper-dip",market:"US30",action:"PAPER_TRADE",confidence:"LOW",
    title:"Paper-trade the Monday dip and judge it on the live record",
    summary:"On 8 years of history your rule averaged +0.36% per trade net of costs (154 trades, t 2.6, permutation p 0.015), positive in two of three periods and flat in 2022-23. That is the only candidate with evidence beyond drift, but many tests were run overall, so it needs a live paper record before anyone trusts it.",
    evidenceIds:["us30_dip","us30_profile","data_limits"].filter(has),live:dipLive});
  out.push({id:"ustec-paper-dip",market:"USTEC",action:"PAPER_TRADE",confidence:"LOW",
    title:"Paper-trade the Nasdaq Monday-to-Wednesday dip",
    summary:"On 8 years your rule averaged +0.57% per trade net of costs (172 trades, t 2.5), positive in all three periods. Buying every Monday with no filter also did well, so the window matters more than the dip. It needs a live record.",
    evidenceIds:["ustec_wed","indices_allday"].filter(has),live:{}});
  out.push({id:"de30-paper-dip",market:"DE30",action:"PAPER_TRADE",confidence:"LOW",
    title:"Paper-trade the DAX Monday-to-Wednesday dip",
    summary:"On 8 years your rule averaged +0.63% per trade net of costs (153 trades, t 3.0), positive in all three periods but not significant in 2018-2021. It needs a live record.",
    evidenceIds:["de30_wed","indices_allday"].filter(has),live:{}});
  out.push({id:"ustec-drop-allday",market:"USTEC",action:"DEPRIORITISE",confidence:"MEDIUM",
    title:"Deprioritise the all-day-long rule on Nasdaq",
    summary:"559 trades averaged about -0.12% per trade net of costs and lost in every period.",
    evidenceIds:["indices_allday"].filter(has),live:{}});
  out.push({id:"de30-drop-allday",market:"DE30",action:"DEPRIORITISE",confidence:"MEDIUM",
    title:"Deprioritise the all-day-long rule on the DAX",
    summary:"1,707 trades averaged about +0.04% per trade net of costs, which is indistinguishable from zero.",
    evidenceIds:["indices_allday"].filter(has),live:{}});
  out.push({id:"btc-collect",market:"BTCUSD",action:"WAIT_FOR_DATA",confidence:"LOW",
    title:"Let Quorum collect and research Bitcoin for a week",
    summary:"BTCUSD was added as the 24/7 market. Your Zone Break rule shows no edge on 5 years of history. Quorum is now collecting candles and running its research continuously; review after one week before deciding to keep it.",
    evidenceIds:["btc_zone"].filter(has),live:{}});
  out.push({id:"btc-no-zone",market:"BTCUSD",action:"DO_NOT_TRADE_RULE",confidence:"MEDIUM",
    title:"Do not expect an edge from Zone Break on Bitcoin",
    summary:"1,486 trades since 2021 averaged about 0.01% net, negative in 2022-23 and negative at a higher cost. Weekend spreads on crypto are wider than the assumed cost, which would make it worse.",
    evidenceIds:["btc_zone"].filter(has),live:{}});
  out.push({id:"us30-drop-allday",market:"US30",action:"DEPRIORITISE",confidence:"MEDIUM",
    title:"Deprioritise the all-day-long rule",
    summary:"690 trades averaged about -9 points net with no consistent period, and a multi-hour fade did not work either.",
    evidenceIds:["us30_allday","us30_horizon"].filter(has),live:{}});
  return out;
}

const VERDICT_TEXT={NO_EDGE:"No edge found",CANDIDATE:"Candidate (needs live evidence)",WATCH:"Worth watching (needs a forward test)",CONTEXT:"Background knowledge",PENDING:"Waiting for data"};
export function explain(s,ev){
  const rows=s.evidenceIds.map(id=>ev.find(e=>e.id===id)).filter(Boolean);
  const caveats=[...new Set(rows.flatMap(e=>parse(e.caveats_json)||[]))];
  const change={
    PAPER_TRADE:["A live paper record that stays positive over many Mondays would raise confidence.","Two or three weak months, or a result that only works while the index rises, would lower it.","More Biquote history would let the full cloud research re-test it on the same feed."],
    WAIT_FOR_DATA:["A few months of consensus-versus-actual rows for NFP and CPI make a surprise test possible.","If the surprise test also finds nothing, the news idea should be dropped."],
    SIZE_BY_VOLATILITY:["Volatility regimes change; recheck the profile after each large move in the typical range."],
  }[s.action]||["New evidence from a different feed, a longer history, or measured broker costs could change this."];
  return {
    why:[s.summary,rows.length?`This rests on ${rows.length} stored finding${rows.length>1?"s":""} (listed below), not on a prediction.`:"No stored evidence is attached to this suggestion yet."],
    evidence:rows.map(e=>({id:e.id,title:e.title,verdict:e.verdict,verdictText:VERDICT_TEXT[e.verdict]||e.verdict,summary:e.summary,stats:parse(e.stats_json)||{},source:e.source})),
    caveats,wouldChange:change,
  };
}

export async function advisoryData(db,now){
  const q=async(sql,...p)=>{try{return (await db.prepare(sql).bind(...p).all()).results??[];}catch{return [];}};
  const evidence=await q("SELECT id,market,topic,title,verdict,summary,stats_json,caveats_json,source FROM quorum_advisory_evidence ORDER BY market,id");
  const profRows=await q("SELECT symbol,timeframe_seconds,source,period_start,period_end,profile_json FROM quorum_market_profile");
  const profiles={};for(const r of profRows)profiles[r.symbol]={...parse(r.profile_json),period:[r.period_start,r.period_end],source:r.source,timeframe_seconds:r.timeframe_seconds};
  const liveRows=await q("SELECT symbol,provider,timeframe_seconds,computed_at,live_json FROM quorum_live_profile ORDER BY symbol,timeframe_seconds");
  const liveBy={};for(const r of liveRows)(liveBy[r.symbol]??=[]).push({timeframe_seconds:r.timeframe_seconds,provider:r.provider,computed_at:r.computed_at,...parse(r.live_json)});
  const dipState=(await q("SELECT status,bars,last_epoch,last_signal_epoch FROM quorum_rule_state WHERE rule='us30_weekly_dip' LIMIT 1"))[0]??null;
  const seedDays=(await q("SELECT COUNT(*) AS n FROM quorum_daily_seed WHERE symbol='US30'"))[0]?.n??0;
  const px=(await q("SELECT close FROM quorum_candles WHERE symbol='XAUUSD' AND provider='BIQUOTE_AGGREGATE' AND timeframe_seconds=900 ORDER BY epoch DESC LIMIT 1"))[0];
  const news=(await q("SELECT COUNT(*) AS total,SUM(CASE WHEN actual_text IS NOT NULL THEN 1 ELSE 0 END) AS withActual FROM quorum_news_events"))[0]??{total:0,withActual:0};
  const upcoming=await q("SELECT title,country,impact,release_at,forecast_text,previous_text,actual_text FROM quorum_news_events WHERE country='USD' AND impact='High' AND release_at>=? ORDER BY release_at LIMIT 6",now-6*3600);
  const ctx={now,evidence,profiles,live:{XAUUSD:{last_close:px?.close},us30DipState:dipState,seedDays},news:{total:news.total||0,withActual:news.withActual||0}};
  const suggestions=buildSuggestions(ctx).map(s=>({...s,explain:explain(s,evidence)}));
  return {asOf:now,note:"Research and paper trading only. This page restates stored evidence; it is not a trade instruction and not a forecast.",
    markets:MARKETS.map(m=>({...m,profile:profiles[m.symbol]??null,live:liveBy[m.symbol]??[],suggestions:suggestions.filter(s=>s.market===m.symbol)})),
    evidence:evidence.map(e=>({id:e.id,market:e.market,title:e.title,verdict:e.verdict,summary:e.summary})),
    news:{total:ctx.news.total,withActual:ctx.news.withActual,upcoming}};
}

const TOPICS=[
  [/scalp|quick|\bm5\b|\bm15\b|short.?term/i,["gold_scalp"]],
  [/news|nfp|fomc|cpi|release|event|surprise/i,["gold_news","news_pipeline"]],
  [/monday|dip|weekly/i,["us30_dip"]],
  [/all.?day/i,["us30_allday"]],
  [/step|random|synthetic|deriv/i,["step_null","step_profile"]],
  [/hour|session|when|time of day|rollover/i,["gold_profile","us30_profile"]],
  [/size|lot|volatil|stop|risk/i,["gold_profile"]],
  [/trend|horizon|hours? move|variance/i,["gold_horizon","us30_horizon"]],
  [/data|history|feed|collect|exness|biquote|mt5/i,["data_limits"]],
  [/cost|spread|fee/i,["gold_scalp","step_null"]],
  [/overnight|season|reopen|23:00|07:00|drift/i,["gold_overnight"]],
  [/gold|xau/i,["gold_scalp","gold_news","gold_overnight","gold_profile"]],
  [/us30|dow|index/i,["us30_dip","us30_allday","us30_profile"]],
];
const NAMED={XAUUSD:/gold|xau/i,US30:/us30|dow\b|monday|all.?day/i,STEP_INDEX:/step|synthetic/i,USTEC:/ustec|nasdaq|nas100|us100/i,DE30:/de30|dax\b|german/i,BTCUSD:/btc|bitcoin|crypto/i};
export function answerQuestion(question,market,evidence){
  const text=String(question||"").slice(0,300);
  let ids=[];for(const [re,list] of TOPICS)if(re.test(text))for(const id of list)if(!ids.includes(id))ids.push(id);
  // The tab the person is on only narrows an unspecific question; naming a market in the question always wins.
  const named=Object.keys(NAMED).filter(k=>NAMED[k].test(text));
  const scope=named.length?named:(market&&market!=="ALL"?[market]:[]);
  if(scope.length){
    const narrowed=ids.filter(id=>{const e=evidence.find(x=>x.id===id);return !e||scope.includes(e.market)||e.market==="ALL";});
    if(narrowed.length)ids=narrowed;
  }
  let rows=ids.map(id=>evidence.find(e=>e.id===id)).filter(Boolean).slice(0,4);
  if(!rows.length){
    return {question:text,matched:[],answer:["I can only explain what Quorum has stored. Try asking about a market (Step Index, gold, US30), a rule (Monday dip, all day long), an idea (scalping, news, trends), or costs, hours, size, or data limits."],evidence:[],caveats:[],
      topics:evidence.map(e=>({id:e.id,title:e.title}))};
  }
  const answer=rows.map(e=>`${e.title} — ${VERDICT_TEXT[e.verdict]||e.verdict}. ${e.summary}`);
  const caveats=[...new Set(rows.flatMap(e=>parse(e.caveats_json)||[]))];
  return {question:text,matched:rows.map(e=>e.id),answer,evidence:rows.map(e=>({id:e.id,title:e.title,source:e.source})),caveats,topics:[]};
}

export const ADVISORY_PAGE='<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Quorum AI | Market advisory</title><style>'
+':root{color-scheme:dark;--bg:#0b1220;--panel:#131f31;--border:#283a52;--muted:#a8b9cf;--teal:#55dfc4;--gold:#f4c77b;--red:#ff8d93}*{box-sizing:border-box}body{margin:0;color:#edf4ff;background:var(--bg);font:14px system-ui,sans-serif;line-height:1.5}a{color:var(--teal)}main{max-width:1100px;margin:0 auto;padding:22px}h1{font-size:clamp(24px,3vw,32px);margin:4px 0}h2{font-size:18px;margin:0 0 12px}h3{font-size:15px;margin:0 0 6px}.eyebrow{color:var(--teal);font-size:11px;letter-spacing:.13em;text-transform:uppercase}.muted{color:var(--muted)}.top{display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;align-items:center}.chip{font-size:12px;color:var(--teal);border:1px solid #36535b;border-radius:30px;padding:6px 12px}.tabs{display:flex;gap:8px;flex-wrap:wrap;margin:18px 0}button{font:inherit;color:inherit;background:#182a40;border:1px solid var(--border);border-radius:8px;padding:9px 14px;cursor:pointer}button:hover,button[aria-current=true]{border-color:var(--teal);color:var(--teal)}button:focus-visible,input:focus-visible,summary:focus-visible,a:focus-visible{outline:2px solid var(--teal)}'
+'.panel{background:var(--panel);border:1px solid var(--border);border-radius:14px;padding:18px;margin-bottom:14px}.banner{padding:14px;border-radius:10px;border:1px solid var(--border);margin-bottom:14px}.NO_EDGE{border-color:#6b4a4d;background:#2a1d20}.ONE_CANDIDATE{border-color:#2a5660;background:#17343c}.pill{display:inline-block;font-size:11px;border:1px solid var(--border);border-radius:20px;padding:2px 9px;margin-right:6px;color:var(--muted)}.pill.PAPER_TRADE{color:var(--teal);border-color:var(--teal)}.pill.DO_NOT_TRADE_RULE,.pill.DEPRIORITISE,.pill.AVOID_EXPECTING_EDGE{color:var(--red);border-color:#6b4a4d}.pill.WAIT_FOR_DATA{color:var(--gold);border-color:#6b5a2e}'
+'details{border-top:1px solid var(--border);padding:12px 0}details:first-of-type{border-top:0}summary{cursor:pointer;font-weight:650}ul{margin:6px 0 10px 18px;padding:0}li{margin:3px 0}.ev{border:1px solid var(--border);border-radius:10px;padding:10px;margin:8px 0;background:#0d1727}.kv{display:flex;flex-wrap:wrap;gap:6px 14px;font-size:12px;color:var(--muted);margin-top:6px}.bars{display:grid;grid-template-columns:repeat(24,1fr);gap:3px;align-items:end;height:110px;margin-top:10px}.bar{background:var(--teal);border-radius:3px 3px 0 0;min-height:2px}.bar.low{background:#3a5a66}.axis{display:grid;grid-template-columns:repeat(24,1fr);gap:3px;font-size:9px;color:var(--muted);text-align:center}.row{display:flex;justify-content:space-between;gap:12px;border-bottom:1px solid var(--border);padding:8px 0}.row:last-child{border:0}.row strong{text-align:right;overflow-wrap:anywhere}input[type=text]{width:100%;font:inherit;color:inherit;background:#182a40;border:1px solid var(--border);border-radius:8px;padding:10px}.ask{display:flex;gap:8px}.notice{padding:12px;border:1px solid #475236;background:#24291e;border-radius:10px;color:#f2d69c}table{border-collapse:collapse;width:100%;font-size:13px}th,td{border-bottom:1px solid var(--border);padding:8px;text-align:left;vertical-align:top}th{color:var(--muted);font-size:11px}@media(max-width:600px){main{padding:14px}.ask{flex-direction:column}}'
+'</style></head><body><main><div class="top"><div><div class="eyebrow">Quorum AI · research only</div><h1>Market advisory</h1><div class="muted" id="sub">Loading stored evidence…</div></div><div><span class="chip">REAL ORDERS DISABLED</span> <a href="/dashboard">Back to dashboard</a></div></div>'
+'<div id="error" class="notice" role="alert" hidden></div><div class="tabs" id="tabs" role="tablist" aria-label="Market"></div><section id="view"></section>'
+'<section class="panel" aria-labelledby="askh"><h2 id="askh">Ask the advisor</h2><p class="muted">A rule-based explainer: it looks up what Quorum has stored and restates it with the caveats. It is not a language model and cannot create new evidence.</p><form class="ask" id="askform"><input type="text" id="q" maxlength="300" placeholder="For example: why not scalp gold? is the Monday dip worth trading?" aria-label="Question"><button type="submit">Explain</button></form><div id="answer" aria-live="polite"></div></section>'
+'<footer class="muted">Evidence comes from offline studies on your MT5 exports and Quorum live data. Costs are assumptions. Past behaviour is not a forecast.</footer></main><script>'
+"'use strict';"
+"const $=id=>document.getElementById(id);let DATA=null,cur=null;"
+"function el(t,v,c){const e=document.createElement(t);if(v!==undefined)e.textContent=v;if(c)e.className=c;return e}"
+"function list(items){const u=el('ul');items.forEach(i=>u.append(el('li',i)));return u}"
+"const when=e=>Number.isFinite(e)&&e>0?new Date(e*1000).toLocaleString('en-PH',{timeZone:'Asia/Manila',weekday:'short',month:'short',day:'numeric',hour:'2-digit',minute:'2-digit',hour12:false})+' Manila':'—';"
+"const clean=s=>String(s??'—').replaceAll('_',' ');"
+"function kv(o){const d=el('div',undefined,'kv');Object.entries(o||{}).forEach(([k,v])=>d.append(el('span',clean(k)+': '+(typeof v==='object'?JSON.stringify(v):String(v)))));return d}"
+"function suggestion(s){const d=el('details');const sm=el('summary');sm.append(el('span',clean(s.action),'pill '+s.action),document.createTextNode(s.title));d.append(sm);"
+"const x=s.explain;const live=s.live||{};if(s.id==='us30-paper-dip'){const b=el('div',undefined,'ev');b.append(el('strong','Live state'));b.append(list(['Rule status: '+clean(live.ruleStatus),'Next entry window opens: '+when(live.nextEntryEpoch),'Daily closes seeded from MT5 history: '+(live.seedDays||0)+' (replaced by stored closes as they accumulate)','Last paper signal: '+when(live.lastSignal)]));d.append(b)}"
+"const w=el('div');w.append(el('h3','Why'));w.append(list(x.why));w.append(el('h3','Evidence'));x.evidence.forEach(e=>{const b=el('div',undefined,'ev');b.append(el('strong',e.title+' — '+e.verdictText));b.append(el('div',e.summary));b.append(kv(e.stats));b.append(el('div','Source: '+e.source,'muted'));w.append(b)});"
+"if(!x.evidence.length)w.append(el('p','No stored evidence attached yet.','muted'));w.append(el('h3','Caveats'));w.append(list(x.caveats.length?x.caveats:['None recorded.']));w.append(el('h3','What would change this'));w.append(list(x.wouldChange));d.append(w);return d}"
+"function bars(p){const h=p.hour_share_pct;if(!h||typeof h!=='object')return el('p',String(p.hour_share_pct||'No hourly profile.'),'muted');const vals=Array.from({length:24},(_,i)=>Number(h[i]||0)),max=Math.max(...vals,1);const g=el('div',undefined,'bars');vals.forEach((v,i)=>{const b=el('div',undefined,'bar'+(v<max*0.4?' low':''));b.style.height=Math.max(2,v/max*100)+'%';b.title=String(i).padStart(2,'0')+':00 UTC (+8 = '+String((i+8)%24).padStart(2,'0')+':00 Manila): '+v+'% of absolute movement';g.append(b)});const a=el('div',undefined,'axis');vals.forEach((v,i)=>a.append(el('span',i%3===0?String(i):'')));const w=el('div');w.append(g,a);return w}"
+"function profile(m){const p=m.profile,s=el('div',undefined,'panel');s.append(el('h2','How '+m.label+' behaves'));if(!p){s.append(el('p','No profile stored yet.','muted'));return s}"
+"s.append(el('p','Hourly share of total movement (UTC hours, hover for Manila time). Tall bars are the busy hours.','muted'));s.append(bars(p));"
+"const rows=[['History used',p.period[0]+' to '+p.period[1]+' · '+(p.source||'').replaceAll('_',' ')],['Typical bar range (basis points)',String(p.median_bar_range_bps)],['Volatility clustering (abs-return autocorrelation)',String(p.abs_return_ac1)],['Cost vs a typical bar range',String(Math.round(p.cost_to_median_range*1000)/10)+'%'],['12-hour variance ratio by year (1 = random walk)',p.vr48_by_year?Object.entries(p.vr48_by_year).map(([y,v])=>y+': '+v).join('  '):String(p.variance_ratio['48'])],['Range by year (bps)',p.year_range_bps?Object.entries(p.year_range_bps).map(([y,v])=>y+': '+v).join('  '):'—']];"
+"rows.forEach(([k,v])=>{const r=el('div',undefined,'row');r.append(el('span',k,'muted'),el('strong',v));s.append(r)});return s}"
+"function liveConditions(m){const s=el('div',undefined,'panel');s.append(el('h2','Live conditions'));if(!m.live||!m.live.length){s.append(el('p','Not computed yet. This refreshes hourly from the stored candles.','muted'));return s}"
+"s.append(el('p','Recomputed every hour from stored closed candles. Regime compares the last 24 hours of bar range with the long-history typical range when available, otherwise with the stored week.','muted'));"
+"m.live.forEach(l=>{if(l.status!=='OK'){s.append(el('div','M'+l.timeframe_seconds/60+': not enough stored bars yet ('+(l.bars||0)+').','row muted'));return}const r=el('div',undefined,'row');r.append(el('span','M'+l.timeframe_seconds/60+' · '+clean(l.regime)+' volatility','muted'),el('strong',(l.range_ratio_24h==null?'—':l.range_ratio_24h+'x')+' vs '+l.reference+' · 24h change '+(l.change_24h_pct==null?'—':l.change_24h_pct+'%')+' · '+l.stored_bars_24h+'/'+l.expected_bars_24h+' bars in 24h'));s.append(r)});return s}"
+"function news(){const n=DATA.news,s=el('div',undefined,'panel');s.append(el('h2','Economic calendar'));s.append(el('p',n.total+' events stored, '+n.withActual+' with an official actual. Consensus is frozen at release time.','muted'));if(!n.upcoming.length){s.append(el('p','No high-impact USD events stored.','muted'));return s}"
+"const t=el('table'),hd=el('tr');['Release','Event','Consensus','Previous','Actual'].forEach(h=>hd.append(el('th',h)));t.append(hd);n.upcoming.forEach(e=>{const r=el('tr');[when(e.release_at),e.title,e.forecast_text||'—',e.previous_text||'—',e.actual_text||'—'].forEach(v=>r.append(el('td',v)));t.append(r)});s.append(t);return s}"
+"function show(sym){cur=sym;document.querySelectorAll('#tabs button').forEach(b=>b.setAttribute('aria-current',String(b.dataset.sym===sym)));const m=DATA.markets.find(x=>x.symbol===sym),v=$('view');v.replaceChildren();"
+"const b=el('div',undefined,'banner '+m.stance);b.append(el('strong',m.label+' · '+clean(m.stance)),el('div',m.headline));v.append(b);"
+"const p=el('div',undefined,'panel');p.append(el('h2','Suggestions'));p.append(el('p','Open a suggestion to see why, the evidence, the caveats and what would change it.','muted'));m.suggestions.forEach(s=>p.append(suggestion(s)));v.append(p);v.append(liveConditions(m));v.append(profile(m));if(sym!=='STEP_INDEX')v.append(news())}"
+"async function api(path){const r=await fetch(path,{headers:{Accept:'application/json'}});if(!r.ok)throw Error(r.status===403?'Owner authentication required':'Request failed ('+r.status+')');return r.json()}"
+"async function load(){try{DATA=await api('/api/advisory');$('sub').textContent='Evidence as of '+when(DATA.asOf)+' · '+DATA.note;const t=$('tabs');t.replaceChildren();DATA.markets.forEach(m=>{const b=el('button',m.label);b.dataset.sym=m.symbol;b.addEventListener('click',()=>show(m.symbol));t.append(b)});show(location.hash.slice(1)||DATA.markets[0].symbol)}catch(e){$('error').hidden=false;$('error').textContent=e.message;$('sub').textContent=''}}"
+"$('askform').addEventListener('submit',async ev=>{ev.preventDefault();const q=$('q').value.trim();if(!q)return;const out=$('answer');out.replaceChildren(el('p','Looking up stored evidence…','muted'));try{const r=await api('/api/advisory/explain?q='+encodeURIComponent(q)+'&market='+encodeURIComponent(cur||'ALL'));out.replaceChildren();r.answer.forEach(a=>out.append(el('p',a)));if(r.caveats.length){out.append(el('h3','Caveats'));out.append(list(r.caveats))}if(r.evidence.length)out.append(el('p','Based on: '+r.evidence.map(e=>e.title+' ('+e.source+')').join('; '),'muted'));if(r.topics.length)out.append(list(r.topics.map(t=>t.title)))}catch(e){out.replaceChildren(el('p',e.message,'notice'))}});"
+"load();"
+'</script></body></html>';
