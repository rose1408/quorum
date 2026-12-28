// Runs the VTA paper tests (vta.mjs) on the XAUUSD candles the worker has already stored. Reads candles; writes only its own
// tables: quorum_vta_signals, quorum_vta_trades and quorum_vta_state (kept apart from the observational rule-signal tables).
// Read-budget design: the H1 trend is kept as EMA state and advanced only with new M15 candles; the two M5 tests share one
// window read per new M5 candle (300 rows, 1,000 while HYP3RSHOT's sessions are open: both proven identical to the full
// history on 2023-2026 Exness data); the Asia test reads only today's M15 candles, and only in its window or while a trade is open.
// Advisory paper research only. Nothing here places an order.
import {VTA_TESTS,VTA_DAILY_LOSS_STOP,asiaSignals,stallSignals,hypershotSignals,h1TrendStep,trendAt,openTrade,stepTrade,fvgStep} from "./vta.mjs";

export const VTA_SYMBOL="XAUUSD",VTA_PROVIDER="BIQUOTE_AGGREGATE";
const M5=300,M15=900,PENDING=600;
// Live-only: a signal counts only if its candle closed at most LIVE seconds before this run. Candles found later (first run,
// an outage, a late feed) are never back-filled into trades; an already-open trade is still managed on every stored candle.
export const LIVE={[M5]:15*60,[M15]:20*60};
// age >= 0: a candle that has not closed yet (or lies in the future) is never a live signal candle.
export const isLive=(c,tf,now)=>{const age=now-(c.ts+tf);return age>=0&&age<=LIVE[tf];};
const STATE_GET="SELECT json FROM quorum_vta_state WHERE key=?";
const STATE_PUT="INSERT INTO quorum_vta_state(key,json,updated_at) VALUES (?,?,?) ON CONFLICT(key) DO UPDATE SET json=excluded.json,updated_at=excluded.updated_at";
const SIGNAL="INSERT OR IGNORE INTO quorum_vta_signals(rule,epoch,timeframe_seconds,side,entry,stop,target,risk,capped_from,created_at) VALUES (?,?,?,?,?,?,?,?,?,?)";
// Per-test status for the dashboard, stored in quorum_vta_state under "status:<rule>".
const ruleStatus=(db,rule,bars,last,status,lastSignal,now)=>putState(db,"status:"+rule,{bars,last,status,lastSignal},now);
const TRADE_COLS="rule,entry_epoch,side,entry,stop,target,risk,cost,risk_usd,fits_cap,capped_from,bars,status,exit_epoch,exit_price,r,pnl_usd,checked_epoch,created_at,updated_at";
const TRADE_PUT=`INSERT INTO quorum_vta_trades(${TRADE_COLS}) VALUES (${TRADE_COLS.split(",").map(()=>"?").join(",")}) ON CONFLICT(rule,entry_epoch) DO UPDATE SET bars=excluded.bars,status=excluded.status,exit_epoch=excluded.exit_epoch,exit_price=excluded.exit_price,r=excluded.r,pnl_usd=excluded.pnl_usd,checked_epoch=excluded.checked_epoch,updated_at=excluded.updated_at WHERE quorum_vta_trades.status='OPEN' AND excluded.checked_epoch>=quorum_vta_trades.checked_epoch`;

const rowsToCandles=rows=>rows.map(x=>({ts:x.epoch,open:x.open,high:x.high,low:x.low,close:x.close}));
const utcDay=t=>Math.floor(t/86400);
const inHyperWindow=t=>{const m=Math.floor((t%86400)/60);return (m>=420&&m<600)||(m>=720&&m<960);};
async function getState(db,key){const r=await db.prepare(STATE_GET).bind(key).first();try{return r?JSON.parse(r.json):null;}catch{return null;}}
const putState=(db,key,v,now)=>db.prepare(STATE_PUT).bind(key,JSON.stringify(v),now);
const candles=(db,tf,sql,...args)=>db.prepare(`SELECT epoch,open,high,low,close FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=? ${sql}`).bind(VTA_SYMBOL,VTA_PROVIDER,tf,...args).all().then(r=>rowsToCandles(r.results??[]));
const latestEpoch=(db,tf)=>db.prepare("SELECT MAX(epoch) AS e FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=?").bind(VTA_SYMBOL,VTA_PROVIDER,tf).first().then(r=>r?.e??null);

// H1 bars from M15 candles. An hour counts as closed when its last quarter (:45) is stored or a later hour has started.
export function closedHours(m15,{requireComplete=false}={}){
  const groups=new Map();for(const c of m15){const h=Math.floor(c.ts/3600)*3600;const g=groups.get(h)||{ts:h,close:c.close,last:c.ts,n:0};g.n++;if(c.ts>=g.last){g.close=c.close;g.last=c.ts;}groups.set(h,g);}
  const hours=[...groups.values()].sort((a,b)=>a.ts-b.ts);
  return hours.filter((g,k)=>(g.last>=g.ts+2700||k<hours.length-1)&&(!requireComplete||g.n>=4)).map(g=>({ts:g.ts,close:g.close}));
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
  let pos=await openTradeOf(db,rule),flag=null;
  if(pos&&feed.length&&pos.checked_epoch<feed[0].ts-tf){ // a long outage: replay the stored candles the trade has not seen
    const gap=await candles(db,tf,"AND epoch>? AND epoch<? ORDER BY epoch LIMIT 3000",pos.checked_epoch,feed[0].ts);
    feed=gap.concat(feed);
    if(gap.length>=3000)flag="REPLAY_TRUNCATED";   // the replay stops at 3000 candles: the price path after that is unknown
  }
  let day=null,losses=0;
  for(const c of feed){
    if(pos&&c.ts>pos.checked_epoch+tf+5400&&!flag)flag="MISSING_CANDLES_WHILE_OPEN";   // an unknown price path: more than the daily 1 h market break (+30 min margin) without a stored candle
    if(utcDay(c.ts)!==day){day=utcDay(c.ts);losses=await lossesOn(db,rule,day);}
    if(pos&&c.ts>pos.checked_epoch){pos={...stepTrade(pos,c),checked_epoch:c.ts};out.push(db.prepare(TRADE_PUT).bind(...tradeRow(pos,now)));
      if(pos.status!=="OPEN"){if(pos.r<0)losses++;pos=null;}}
    const s=signalsByTs.get(c.ts);
    if(!s||pos)continue;
    const wd=new Date(c.ts*1000).getUTCDay();
    if(wd===0||wd===6||(VTA_TESTS[rule].maxBars&&VTA_TESTS[rule].lossStop!==false&&losses>=VTA_DAILY_LOSS_STOP)||!(s.risk>0))continue;
    pos={...openTrade(rule,c,s),checked_epoch:c.ts,created_at:now};out.push(db.prepare(TRADE_PUT).bind(...tradeRow(pos,now)));
  }
  // Sticky integrity flag (results are not rewritten): the trade's outcome rests on an unobserved price path.
  if(flag)out.push(putState(db,"integrity:"+rule,{kind:flag,at:now},now));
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
  // H1 FVG + M5 CHoCH engulfing: uses the same window rows (no extra candle read); zones and hours are kept in state "fvg".
  {const rule="vta_fvg_choch",fst=await getState(db,"fvg"),from5=fst?.last??0;
    const {state:nst,signals}=fvgStep(fst,rows);
    const live=signals.filter(s=>s.ts>from5&&isLive({ts:s.ts},M5,now));
    const byTs=new Map(rows.map(c=>[c.ts,c])),by=new Map();
    for(const s of live){const c=byTs.get(s.ts);if(!c)continue;by.set(s.ts,s);out.push(signalStmt(db,rule,M5,c,s,now));}
    const fwarm=nst.hours.length<3;
    await advance(db,now,rule,M5,rows.filter(c=>c.ts>from5),by,out);
    out.push(putState(db,"fvg",nst,now));
    out.push(ruleStatus(db,rule,nst.zones.length,nst.last,fwarm?"WARMING_UP":"EVALUATED",live.length?live[live.length-1].ts:null,now));}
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

// ---- US30 overnight hold (Dec 23 research: Exness US30m 2024-2026) ----
// Buy US30 at the close of the 15:55-16:00 New York M5 candle (Mon-Fri), sell at the open of the next weekday's 09:30 New York candle.
// No stop and no target, exactly as tested: the result is kept in index points (r = points after a 3-point cost) and percent.
// Live-only like the gold tests: a night is entered only if the 15:55 candle closed at most 15 minutes before this run.
export const OVERNIGHT={rule:"us30_overnight",label:"US30 overnight hold",tf:M5,cost:3,symbol:"US30",
  backtest:"Exness US30m 2024-2026, long 16:00 -> 09:30 New York, 3-point cost, no stop: +7,783 points over 760 nights (53% up; 2024 +2,038, 2025 -1,061, 2026 +6,806). Weak evidence (t=1.1): one losing year."};
const usDst=t=>{const d=new Date(t*1000),y=d.getUTCFullYear(),day=Date.UTC(y,d.getUTCMonth(),d.getUTCDate());
  const mar=Date.UTC(y,2,1),s=mar+(((7-new Date(mar).getUTCDay())%7)+7)*86400000,nov=Date.UTC(y,10,1),e=nov+((7-new Date(nov).getUTCDay())%7)*86400000;
  return day>=s&&day<e;};
// epoch of hh:mm New York on the UTC calendar day of t (New York trading hours never cross UTC midnight here)
export const nyAt=(t,hh,mm)=>{const day=Math.floor(t/86400)*86400;return day+(hh+(usDst(day)?4:5))*3600+mm*60;};
const nextWeekday=t=>{let d=Math.floor(t/86400)*86400+86400;while([0,6].includes(new Date(d*1000).getUTCDay()))d+=86400;return d;};
const usCandle=(db,sql,...a)=>db.prepare(`SELECT epoch,open,high,low,close FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=? ${sql}`).bind(OVERNIGHT.symbol,VTA_PROVIDER,M5,...a).first();

export async function evaluateOvernight(db,now){
  const R=OVERNIGHT.rule,out=[];
  const latest=(await db.prepare("SELECT MAX(epoch) AS e FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=?").bind(OVERNIGHT.symbol,VTA_PROVIDER,M5).first())?.e??null;
  if(!latest)return "NO_DATA";
  let pos=await openTradeOf(db,R),last=null,status="EVALUATED";
  if(pos){ // exit at the open of the first stored candle at or after the next weekday's 09:30 New York
    const ex=nyAt(nextWeekday(pos.entry_epoch),9,30),c=await usCandle(db,"AND epoch>=? ORDER BY epoch LIMIT 1",ex);
    if(c){const pts=c.open-pos.entry-OVERNIGHT.cost;
      pos={...pos,status:"EXIT_0930",exit_epoch:c.epoch,exit_price:c.open,r:pts,pnl_usd:null,bars:Math.round((c.epoch-pos.entry_epoch)/M5),checked_epoch:c.epoch};
      out.push(db.prepare(TRADE_PUT).bind(...tradeRow(pos,now)));pos=null;}
  }
  const wd=new Date(now*1000).getUTCDay(),t0=nyAt(now,15,55);
  if(!pos&&wd>=1&&wd<=5&&now>=t0+M5){
    const c=await usCandle(db,"AND epoch=?",t0);
    if(c&&now-(c.epoch+M5)<=LIVE[M5]){
      const already=await db.prepare("SELECT 1 AS x FROM quorum_vta_trades WHERE rule=? AND entry_epoch=?").bind(R,c.epoch).first();
      if(!already){out.push(db.prepare(SIGNAL).bind(R,c.epoch,M5,1,c.close,0,0,1,null,now));
        out.push(db.prepare(TRADE_PUT).bind(...tradeRow({rule:R,entry_epoch:c.epoch,side:1,entry:c.close,stop:0,target:0,risk:1,cost:OVERNIGHT.cost,risk_usd:0,fits_cap:true,capped_from:null,bars:0,status:"OPEN",checked_epoch:c.epoch,created_at:now},now)));last=c.epoch;}
    }
  }else if(!pos&&!(wd>=1&&wd<=5))status="OUT_OF_WINDOW";
  out.push(ruleStatus(db,R,0,latest,status,last,now));
  await db.batch(out);return status;
}

// ---- US30 stretch fade (Dec 23 research: Exness US30m 2024-2026) ----
// A trading day runs 22:00 UTC -> 22:00 UTC (the futures day). At each weekday's close, z = (close - mean of the previous 20 day closes) / their
// sample standard deviation. z >= 2: short; z <= -2: long. Entry at that close, exit at the next weekday's close. No stop, 3-point cost, points kept.
// Live-only: a day is used only if it is first read within 20 minutes of ending (reads start 5 minutes after the end). One position at a time; the exit is booked first.
export const STRETCH={rule:"us30_stretch_fade",label:"US30 stretch fade (20-day, 2 sigma)",tf:M5,cost:3,symbol:"US30",window:20,z:2,live:1200,
  backtest:"Exness US30m 2024-2026, fade a daily close 2 standard deviations from its 20-day average, hold to the next close, 3-point cost, no stop: +5,558 points over 139 trades (51% winners; 2024 +1,052, 2025 +728, 2026 +3,778; worst day -2,130). All 15 tested lookback/threshold settings were profitable, but each alone is weak (t about 0.8-2)."};
const DAYK=t=>Math.floor((t+7200)/86400); // futures-day key, same boundary as the study
const dayEnd=k=>(k+1)*86400-7200;
const isWeekdayKey=k=>{const w=new Date(k*86400000).getUTCDay();return w>=1&&w<=5;};
export function stretchSignal(closes,cfg=STRETCH){ // closes: oldest -> newest weekday closes, last one is the signal day
  if(closes.length<cfg.window+1)return null;
  const prev=closes.slice(-cfg.window-1,-1),c=closes[closes.length-1],m=prev.reduce((a,x)=>a+x,0)/prev.length;
  const sd=Math.sqrt(prev.reduce((a,x)=>a+(x-m)**2,0)/(prev.length-1));if(!(sd>0))return null;
  const z=(c-m)/sd;return {z,side:z>=cfg.z?-1:z<=-cfg.z?1:0};
}
// Day closes are cached in quorum_vta_state ("stretch"): each futures day is read once, shortly after it ends, with two
// primary-key lookups (first and last candle, ~2 rows). Every other run reads only the cached state. Never join quorum_candles to itself here:
// a join version read 48.6 million rows in one query on 2026-12-23.
const DAY_SQL="SELECT (SELECT epoch FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=? AND epoch>=? AND epoch<? ORDER BY epoch LIMIT 1) AS f,(SELECT epoch||':'||close FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=? AND epoch>=? AND epoch<? ORDER BY epoch DESC LIMIT 1) AS l";
// A day counts when its stored candles span at least 8 hours (the study kept days with 100+ M5 candles); holidays drop out.
async function dayClose(db,k){const a=[STRETCH.symbol,VTA_PROVIDER,M5,dayEnd(k-1),dayEnd(k)];
  const r=await db.prepare(DAY_SQL).bind(...a,...a).first();if(!r||r.f==null||r.l==null)return null;
  const [e,c]=String(r.l).split(":").map(Number);return e-r.f>=8*3600?{k,epoch:e,close:c}:null;}
export const STRETCH_GRACE=300; // wait 5 minutes after a day ends so its last candle is stored before the close is read
export async function evaluateStretch(db,now){
  const R=STRETCH.rule,done=DAYK(now-STRETCH_GRACE)-1; // newest futures day that ended at least 5 minutes ago
  const st=(await getState(db,"stretch"))??{lastK:null,days:[]};
  if(st.lastK!==null&&st.lastK>=done)return "UNCHANGED";
  const out=[],from=st.lastK===null?done-40:st.lastK+1,fresh=[];
  for(let k=Math.max(from,done-40);k<=done;k++){if(!isWeekdayKey(k))continue;const d=await dayClose(db,k);if(d)fresh.push(d);}
  const days=[...st.days,...fresh].slice(-60);let pos=await openTradeOf(db,R),last=null,status="EVALUATED";
  if(pos){const nx=days.find(d=>d.k>DAYK(pos.entry_epoch)); // exit at the next weekday close after entry
    if(nx){const pts=pos.side*(nx.close-pos.entry)-STRETCH.cost;
      out.push(db.prepare(TRADE_PUT).bind(...tradeRow({...pos,status:"EXIT_NEXT_CLOSE",exit_epoch:nx.epoch,exit_price:nx.close,r:pts,pnl_usd:null,bars:Math.round((nx.epoch-pos.entry_epoch)/M5),checked_epoch:nx.epoch},now)));pos=null;}}
  const today=days.length?days[days.length-1]:null;
  if(!today||today.k!==done||now-dayEnd(done)>STRETCH.live)status=isWeekdayKey(done)?"EVALUATED":"OUT_OF_WINDOW";
  else if(days.length<STRETCH.window+1)status="WARMING_UP";
  else if(!pos){const s=stretchSignal(days.map(d=>d.close));
    if(s&&s.side){const already=await db.prepare("SELECT 1 AS x FROM quorum_vta_trades WHERE rule=? AND entry_epoch=?").bind(R,today.epoch).first();
      if(!already){out.push(db.prepare(SIGNAL).bind(R,today.epoch,M5,s.side,today.close,0,0,1,null,now));
        out.push(db.prepare(TRADE_PUT).bind(...tradeRow({rule:R,entry_epoch:today.epoch,side:s.side,entry:today.close,stop:0,target:0,risk:1,cost:STRETCH.cost,risk_usd:0,fits_cap:true,capped_from:null,bars:0,status:"OPEN",checked_epoch:today.epoch,created_at:now},now)));last=today.epoch;}}}
  if(days.length<STRETCH.window+1&&status==="EVALUATED")status="WARMING_UP";
  out.push(putState(db,"stretch",{lastK:done,days},now));
  out.push(ruleStatus(db,R,days.length,today?today.epoch:null,status,last,now));
  await db.batch(out);return status;
}

// One scheduled pass. A failure in one part never stops the others or the worker.
// A failed evaluation is stored (key "error:<part>") so the dashboard shows it; it is cleared by the next success. Only an error class is kept,
// never the message text. Failing to write the marker (for example during a quota outage) must not mask the original outcome.
const errClass=e=>{const m=String(e?.message??e);return /quota|limit|too many|429/i.test(m)?"QUOTA_OR_RATE_LIMIT":/no such table|no such column/i.test(m)?"SCHEMA":"EVALUATION_FAILED";};
async function setEvalError(db,part,err,now){
  try{if(err)await putState(db,"error:"+part,{at:now,kind:errClass(err)},now).run();
      else await db.prepare("DELETE FROM quorum_vta_state WHERE key=?").bind("error:"+part).run();}catch{}
}
export async function evaluateVta(db,now){
  const done=[];let trend=null;
  try{trend=await updateTrend(db,now);done.push(["trend",trend?.n??0]);}catch(e){done.push(["trend","ERROR"]);console.warn("Quorum VTA trend failed: "+String(e?.message??e).slice(0,200));}
  for(const [name,fn] of [["m5",evaluateM5],["asia",evaluateAsia],["us30_overnight",(d,n)=>evaluateOvernight(d,n)],["us30_stretch_fade",(d,n)=>evaluateStretch(d,n)]]){
    try{done.push([name,await fn(db,now,trend)]);await setEvalError(db,name,null,now);}catch(e){done.push([name,"ERROR"]);console.warn("Quorum VTA "+name+" failed: "+String(e?.message??e).slice(0,200));await setEvalError(db,name,e,now);}
  }
  await setEvalError(db,"trend",done.find(d=>d[0]==="trend")?.[1]==="ERROR"?new Error("trend update failed"):null,now);
  return done;
}

// Dashboard summary: per test, closed trades split by whether the $9 cap could take them, the open trade and the study's figures.
export async function vtaSummary(db){
  // recent closed trades (display only); lifetime totals and open positions come from aggregates so nothing is capped at the latest 600
  const rows=(await db.prepare(`SELECT ${TRADE_COLS} FROM quorum_vta_trades WHERE status!='OPEN' ORDER BY entry_epoch DESC LIMIT 600`).all()).results??[];
  const openRows=(await db.prepare(`SELECT ${TRADE_COLS} FROM quorum_vta_trades WHERE status='OPEN' ORDER BY entry_epoch DESC`).all()).results??[];
  const agg=(await db.prepare("SELECT rule,fits_cap,COUNT(*) AS n,SUM(CASE WHEN r>0 THEN 1 ELSE 0 END) AS w,SUM(r) AS nr,SUM(pnl_usd) AS pu,SUM(r/entry*100) AS pc FROM quorum_vta_trades WHERE status!='OPEN' GROUP BY rule,fits_cap").all()).results??[];
  const lastSig=Object.fromEntries(((await db.prepare("SELECT rule,MAX(epoch) AS e FROM quorum_vta_signals GROUP BY rule").all()).results??[]).map(r=>[r.rule,r.e]));
  const status=Object.fromEntries(((await db.prepare("SELECT key,json FROM quorum_vta_state WHERE key LIKE 'status:%'").all()).results??[]).map(r=>{try{return [r.key.slice(7),JSON.parse(r.json)];}catch{return [r.key.slice(7),null];}}));
  const errs=Object.fromEntries(((await db.prepare("SELECT key,json FROM quorum_vta_state WHERE key LIKE 'error:%'").all()).results??[]).map(r=>{try{return [r.key.slice(6),JSON.parse(r.json)];}catch{return [r.key.slice(6),{at:null,kind:"EVALUATION_FAILED"}];}}));
  const errFor=(parts)=>{const e=parts.map(p=>errs[p]).filter(Boolean).sort((a,b)=>(b.at??0)-(a.at??0))[0];return e??null;};
  const tot=(rule,capOnly)=>{const a=agg.filter(x=>x.rule===rule&&(!capOnly||x.fits_cap));
    return {trades:a.reduce((t,x)=>t+x.n,0),wins:a.reduce((t,x)=>t+x.w,0),netR:a.reduce((t,x)=>t+x.nr,0),netUsd:a.reduce((t,x)=>t+x.pu,0)};};
  const integ=Object.fromEntries(((await db.prepare("SELECT key,json FROM quorum_vta_state WHERE key LIKE 'integrity:%'").all()).results??[]).map(r=>{try{return [r.key.slice(10),JSON.parse(r.json)];}catch{return [r.key.slice(10),{kind:"UNREADABLE"}];}}));
  const withErr=(o,parts)=>{const e=errFor(parts),f=integ[o.rule];let r={...(e?{...o,evaluationError:e}:o),qualifiesForPromotion:false,openCount:openRows.filter(t=>t.rule===o.rule).length};if(f)r={...r,integrity:f};return r;};   // exploratory tests never qualify for promotion, flagged or not
  return Object.entries(VTA_TESTS).map(([rule,cfg])=>{const mine=rows.filter(t=>t.rule===rule);
    const st=status[rule]?{...status[rule],lastSignal:lastSig[rule]??null}:null;
    return withErr({rule,label:cfg.label,timeframe:cfg.tf,status:st,all:tot(rule,false),withinCap:tot(rule,true),open:openRows.find(t=>t.rule===rule)??null,
      recent:mine.slice(0,5),backtest:cfg.backtest},["trend",cfg.tf===M15?"asia":"m5"]);}).concat([OVERNIGHT,STRETCH].map(cfg=>{const R=cfg.rule,mine=rows.filter(t=>t.rule===R);
    const a=agg.filter(x=>x.rule===R);
    return withErr({rule:R,label:cfg.label,timeframe:M5,kind:"points",status:status[R]?{...status[R],lastSignal:lastSig[R]??null}:null,
      all:{trades:a.reduce((t,x)=>t+x.n,0),wins:a.reduce((t,x)=>t+x.w,0),netPoints:a.reduce((t,x)=>t+x.nr,0),netPct:a.reduce((t,x)=>t+x.pc,0)},open:openRows.find(t=>t.rule===R)??null,recent:mine.slice(0,5),backtest:cfg.backtest},[R]);}));
}

// Governance view of the six paper tests: plain data, no labels or study text. For lineage visibility only; they stay exploratory and isolated.
export function vtaSpecs(){return Object.entries(VTA_TESTS).map(([k,v])=>({engine:"vta",spec:{test:k,params:Object.fromEntries(Object.entries(v).filter(([n,x])=>typeof x==="number"))},symbol:k.startsWith("us30")?"US30":"XAUUSD",provider:"BIQUOTE_AGGREGATE",timeframe:v.tf||300}));}
