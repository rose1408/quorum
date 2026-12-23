// Runs the VTA paper tests (vta.mjs) on the XAUUSD candles the worker has already stored. Reads candles; writes only its own
// tables: quorum_vta_signals, quorum_vta_trades and quorum_vta_state (kept apart from the observational rule-signal tables).
// Read-budget design: the H1 trend is kept as EMA state and advanced only with new M15 candles; the two M5 tests share one
// window read per new M5 candle (300 rows, 1,000 while HYP3RSHOT's sessions are open: both proven identical to the full
// history on 2023-2026 Exness data); the Asia test reads only today's M15 candles, and only in its window or while a trade is open.
// Advisory paper research only. Nothing here places an order.
import {VTA_TESTS,VTA_DAILY_LOSS_STOP,asiaSignals,stallSignals,hypershotSignals,h1TrendStep,trendAt,openTrade,stepTrade} from "./vta.mjs";

export const VTA_SYMBOL="XAUUSD",VTA_PROVIDER="BIQUOTE_AGGREGATE";
const M5=300,M15=900,PENDING=600;
// Live-only: a signal counts only if its candle closed at most LIVE seconds before this run. Candles found later (first run,
// an outage, a late feed) are never back-filled into trades; an already-open trade is still managed on every stored candle.
export const LIVE={[M5]:15*60,[M15]:20*60};
const isLive=(c,tf,now)=>now-(c.ts+tf)<=LIVE[tf];
const STATE_GET="SELECT json FROM quorum_vta_state WHERE key=?";
const STATE_PUT="INSERT INTO quorum_vta_state(key,json,updated_at) VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET json=excluded.json,updated_at=excluded.updated_at";
const SIGNAL="INSERT OR IGNORE INTO quorum_vta_signals(rule,epoch,timeframe_seconds,side,entry,stop,target,risk,capped_from,created_at) VALUES (?,?,?,?,?,?,?,?,?,?)";
// Per-test status for the dashboard, stored in quorum_vta_state under "status:<rule>".
const ruleStatus=(db,rule,bars,last,status,lastSignal,now)=>putState(db,"status:"+rule,{bars,last,status,lastSignal},now);
const TRADE_COLS="rule,entry_epoch,side,entry,stop,target,risk,cost,risk_usd,fits_cap,capped_from,bars,status,exit_epoch,exit_price,r,pnl_usd,checked_epoch,created_at,updated_at";
const TRADE_PUT=`INSERT INTO quorum_vta_trades(${TRADE_COLS}) VALUES (${TRADE_COLS.split(",").map(()=>"?").join(",")}) ON CONFLICT(rule,entry_epoch) DO UPDATE SET bars=excluded.bars,status=excluded.status,exit_epoch=excluded.exit_epoch,exit_price=excluded.exit_price,r=excluded.r,pnl_usd=excluded.pnl_usd,checked_epoch=excluded.checked_epoch,updated_at=excluded.updated_at`;

const rowsToCandles=rows=>rows.map(x=>({ts:x.epoch,open:x.open,high:x.high,low:x.low,close:x.close}));
const utcDay=t=>Math.floor(t/86400);
const inHyperWindow=t=>{const m=Math.floor((t%86400)/60);return (m>=420&&m<600)||(m>=720&&m<960);};
async function getState(db,key){const r=await db.prepare(STATE_GET).bind(key).first();try{return r?JSON.parse(r.json):null;}catch{return null;}}
const putState=(db,key,v,now)=>db.prepare(STATE_PUT).bind(key,JSON.stringify(v),now);
const candles=(db,tf,sql,...args)=>db.prepare(`SELECT epoch,open,high,low,close FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=? ${sql}`).bind(VTA_SYMBOL,VTA_PROVIDER,tf,...args).all().then(r=>rowsToCandles(r.results??[]));
const latestEpoch=(db,tf)=>db.prepare("SELECT MAX(epoch) AS e FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=?").bind(VTA_SYMBOL,VTA_PROVIDER,tf).first().then(r=>r?.e??null);

// H1 bars from M15 candles. An hour counts as closed when its last quarter (:45) is stored or a later hour has started.
export function closedHours(m15){
  const groups=new Map();for(const c of m15){const h=Math.floor(c.ts/3600)*3600;const g=groups.get(h)||{ts:h,close:c.close,last:c.ts};if(c.ts>=g.last){g.close=c.close;g.last=c.ts;}groups.set(h,g);}
  const hours=[...groups.values()].sort((a,b)=>a.ts-b.ts);
  return hours.filter((g,k)=>g.last>=g.ts+2700||k<hours.length-1).map(g=>({ts:g.ts,close:g.close}));
}

export async function updateTrend(db,now){
  const st=await getState(db,"trend");
  const rows=st?.n>0?await candles(db,M15,"AND epoch>=? ORDER BY epoch LIMIT 400",st.lastOpen+3600)
    :(await candles(db,M15,"ORDER BY epoch DESC LIMIT 2400")).reverse();   // cold start: up to 600 hours of history
  let s=st;for(const h of closedHours(rows))s=h1TrendStep(s,h);
  if(s&&s!==st)await putState(db,"trend",s,now).run();
  return s;
}

const tradeRow=(t,now)=>[t.rule,t.entry_epoch,t.side,t.entry,t.stop,t.target,t.risk,t.cost,t.risk_usd,t.fits_cap?1:0,t.capped_from,t.bars,t.status,t.exit_epoch??null,t.exit_price??null,t.r??null,t.pnl_usd??null,t.checked_epoch??t.entry_epoch,t.created_at??now,now];
async function openTradeOf(db,rule){const r=await db.prepare(`SELECT ${TRADE_COLS} FROM quorum_vta_trades WHERE rule=? AND status='OPEN' ORDER BY entry_epoch DESC LIMIT 1`).bind(rule).first();return r?{...r,fits_cap:!!r.fits_cap}:null;}
async function lossesOn(db,rule,day){const r=await db.prepare("SELECT COUNT(*) AS n FROM quorum_vta_trades WHERE rule=? AND status!='OPEN' AND r<0 AND exit_epoch>=? AND exit_epoch<?").bind(rule,day*86400,(day+1)*86400).first();return r?.n??0;}

// Walks one test through new candles in time order: manage the open trade first, then take a signal on the same candle when flat.
// Same decisions as runPaper (vta.mjs), split across scheduled runs: losses per UTC day come from the stored closed trades.
async function advance(db,now,rule,tf,feed,signalsByTs,out){
  let pos=await openTradeOf(db,rule);
  if(pos&&feed.length&&pos.checked_epoch<feed[0].ts-tf){ // a long outage: replay the stored candles the trade has not seen
    const gap=await candles(db,tf,"AND epoch>? AND epoch<? ORDER BY epoch LIMIT 3000",pos.checked_epoch,feed[0].ts);
    feed=gap.concat(feed);
  }
  let day=null,losses=0;
  for(const c of feed){
    if(utcDay(c.ts)!==day){day=utcDay(c.ts);losses=await lossesOn(db,rule,day);}
    if(pos&&c.ts>pos.checked_epoch){pos={...stepTrade(pos,c),checked_epoch:c.ts};out.push(db.prepare(TRADE_PUT).bind(...tradeRow(pos,now)));
      if(pos.status!=="OPEN"){if(pos.r<0)losses++;pos=null;}}
    const s=signalsByTs.get(c.ts);
    if(!s||pos)continue;
    const wd=new Date(c.ts*1000).getUTCDay();
    if(wd===0||wd===6||(VTA_TESTS[rule].maxBars&&losses>=VTA_DAILY_LOSS_STOP)||!(s.risk>0))continue;
    pos={...openTrade(rule,c,s),checked_epoch:c.ts,created_at:now};out.push(db.prepare(TRADE_PUT).bind(...tradeRow(pos,now)));
  }
}
const signalStmt=(db,rule,tf,c,s,now)=>db.prepare(SIGNAL).bind(rule,c.ts,tf,s.side,c.close,s.stop,c.close+s.side*VTA_TESTS[rule].targetR*s.risk,s.risk,s.capped?s.fullRisk:null,now);

export async function evaluateM5(db,now,trend){
  const latest=await latestEpoch(db,M5);if(!latest)return "NO_DATA";
  const st=(await getState(db,"m5"))||{last:0};
  if(latest<=st.last)return "UNCHANGED";
  const from=st.last;
  const W=inHyperWindow(latest)||(from&&inHyperWindow(from+M5))?1000:300;
  const rows=(await candles(db,M5,"ORDER BY epoch DESC LIMIT ?",W)).reverse();
  const warming=!trend||trend.n<200||rows.length<300;
  // H1 trend for a candle opened at t is the hour that closed at floor(t)-0; while that hour's M15 is still due, wait (max 10 min).
  let upto=latest;
  for(const c of rows){if(c.ts<=from)continue;const need=Math.floor(c.ts/3600)*3600;
    if(trend&&trend.lastOpen+3600<need&&now-(c.ts+M5)<PENDING){upto=c.ts-M5;break;}}
  const out=[],feed=rows.filter(c=>c.ts>st.last&&c.ts<=upto);
  for(const [rule,fn] of [["vta_momentum_stall",stallSignals],["vta_hypershot",hypershotSignals]]){
    const sigs=warming?[]:fn(rows,trend).filter(s=>rows[s.i].ts>from&&rows[s.i].ts<=upto&&isLive(rows[s.i],M5,now));
    const by=new Map(sigs.map(s=>[rows[s.i].ts,s]));
    for(const s of sigs)out.push(signalStmt(db,rule,M5,rows[s.i],s,now));
    if(!warming)await advance(db,now,rule,M5,feed,by,out);
    out.push(ruleStatus(db,rule,rows.length,upto,warming?"WARMING_UP":"EVALUATED",sigs.length?rows[sigs[sigs.length-1].i].ts:null,now));
  }
  if(upto>st.last)out.push(putState(db,"m5",{last:upto},now));
  await db.batch(out);return warming?"WARMING_UP":"EVALUATED";
}

export async function evaluateAsia(db,now,trend){
  const rule="vta_asia_breakout",latest=await latestEpoch(db,M15);if(!latest)return "NO_DATA";
  const st=(await getState(db,"asia"))||{last:0};
  if(latest<=st.last)return "UNCHANGED";
  const hour=Math.floor((latest%86400)/3600),open=await openTradeOf(db,rule);
  if(!open&&!(hour>=7&&hour<17)){await db.batch([putState(db,"asia",{last:latest},now),ruleStatus(db,rule,0,latest,"OUT_OF_WINDOW",null,now)]);return "OUT_OF_WINDOW";}
  const day0=utcDay(latest)*86400,rows=await candles(db,M15,"AND epoch>=? ORDER BY epoch",day0);
  const warming=!trend||trend.n<200;
  const sigs=warming?[]:asiaSignals(rows,trend).filter(s=>rows[s.i].ts>st.last&&isLive(rows[s.i],M15,now));
  const out=[];for(const s of sigs)out.push(signalStmt(db,rule,M15,rows[s.i],s,now));
  if(!warming)await advance(db,now,rule,M15,rows.filter(c=>c.ts>st.last),new Map(sigs.map(s=>[rows[s.i].ts,s])),out);
  out.push(ruleStatus(db,rule,rows.length,latest,warming?"WARMING_UP":"EVALUATED",sigs.length?rows[sigs[sigs.length-1].i].ts:null,now));
  out.push(putState(db,"asia",{last:latest},now));
  await db.batch(out);return warming?"WARMING_UP":"EVALUATED";
}

// One scheduled pass. A failure in one part never stops the others or the worker.
export async function evaluateVta(db,now){
  const done=[];let trend=null;
  try{trend=await updateTrend(db,now);done.push(["trend",trend?.n??0]);}catch(e){done.push(["trend","ERROR"]);console.warn("Quorum VTA trend failed: "+String(e?.message??e).slice(0,200));}
  for(const [name,fn] of [["m5",evaluateM5],["asia",evaluateAsia]]){
    try{done.push([name,await fn(db,now,trend)]);}catch(e){done.push([name,"ERROR"]);console.warn("Quorum VTA "+name+" failed: "+String(e?.message??e).slice(0,200));}
  }
  return done;
}

// Dashboard summary: per test, closed trades split by whether the $9 cap could take them, the open trade and the study's figures.
export async function vtaSummary(db){
  const rows=(await db.prepare(`SELECT ${TRADE_COLS} FROM quorum_vta_trades ORDER BY entry_epoch DESC LIMIT 600`).all()).results??[];
  const lastSig=Object.fromEntries(((await db.prepare("SELECT rule,MAX(epoch) AS e FROM quorum_vta_signals GROUP BY rule").all()).results??[]).map(r=>[r.rule,r.e]));
  const status=Object.fromEntries(((await db.prepare("SELECT key,json FROM quorum_vta_state WHERE key LIKE 'status:%'").all()).results??[]).map(r=>{try{return [r.key.slice(7),JSON.parse(r.json)];}catch{return [r.key.slice(7),null];}}));
  const tot=ts=>({trades:ts.length,wins:ts.filter(t=>t.r>0).length,netR:ts.reduce((a,t)=>a+t.r,0),netUsd:ts.reduce((a,t)=>a+t.pnl_usd,0)});
  return Object.entries(VTA_TESTS).map(([rule,cfg])=>{const mine=rows.filter(t=>t.rule===rule),closed=mine.filter(t=>t.status!=="OPEN");
    const st=status[rule]?{...status[rule],lastSignal:lastSig[rule]??null}:null;
    return {rule,label:cfg.label,timeframe:cfg.tf,status:st,all:tot(closed),withinCap:tot(closed.filter(t=>t.fits_cap)),open:mine.find(t=>t.status==="OPEN")??null,
      recent:closed.slice(0,5),backtest:cfg.backtest};});
}
