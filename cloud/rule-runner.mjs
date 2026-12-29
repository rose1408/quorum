// Runs the real rules on the candles the worker has already stored. Reads only; writes signal evidence.
import {fusionSignals,fusionPlan} from "./rules.mjs";
import {stepQSignals,stepQPlan} from "./stepq.mjs";
import {weeklyDipSignals,weeklyDipPlan,allDayLongSignals,allDayLongPlan,weekdayOf,minuteOfDay,US30_CLOCK,dipWindowStart,inDipWindow,daySlot,daySlotStart,weeklyDipSignalsWindow,WEEKLY_DIP_DEFAULTS} from "./us30.mjs";

const PH=US30_CLOCK.tzOffsetHours;
// Monday 07:04 Philippine time until the next trading day starts (Tuesday 07:00): the weekly dip's entry window.
const dipWindow=now=>{const wd=weekdayOf(now,PH),m=minuteOfDay(now,PH);return (wd===0&&m>=7*60+4)||(wd===1&&m<7*60);};
// DE30 follows the German open: Monday 15:04 Philippine time until the next trading day starts (Tuesday 07:00).
const dipWindowDE=now=>{const wd=weekdayOf(now,PH),m=minuteOfDay(now,PH);return (wd===0&&m>=15*60+4)||(wd===1&&m<7*60);};
// The all-day-long candle closes 07:05 to 07:10; stay awake until noon so a slow collector still gets recorded.
const dayWindow=now=>{const m=minuteOfDay(now,PH);return m>=7*60&&m<12*60;};

// gate(now): only evaluate while the rule can fire, so quiet hours cost no reads. warming(result): not enough history yet.
export const RULES = Object.freeze([
  {rule:"xau_fusion",symbol:"XAUUSD",tf:900,sources:["BIQUOTE_AGGREGATE"],warmup:250,minBars:300,window:1500,
    run:c=>{const s=fusionSignals(c);return {s,plan:k=>fusionPlan(c,s,k)};}},
  {rule:"step_q",symbol:"STEP_INDEX",tf:300,sources:["DERIV_PUBLIC"],warmup:250,minBars:300,window:1500,
    run:c=>{const s=stepQSignals(c);return {s,plan:k=>stepQPlan(c,s,k)};}},
  {rule:"us30_weekly_dip",symbol:"US30",tf:300,sources:["BIQUOTE_AGGREGATE"],warmup:0,minBars:3,window:9000,gate:dipWindow,seed:true,incremental:true,
    run:(c,seed)=>{const s=weeklyDipSignals(c,{},undefined,seed);return {s,plan:k=>weeklyDipPlan(c,s,k),warming:s.dailyCloses<25};}},
  {rule:"us30_all_day_long",symbol:"US30",tf:300,sources:["BIQUOTE_AGGREGATE"],warmup:1,minBars:3,window:60,gate:dayWindow,
    run:c=>{const s=allDayLongSignals(c);return {s,plan:k=>allDayLongPlan(c,s,k)};}},
]);

const UPSERT="INSERT INTO quorum_rule_state(symbol,provider,timeframe_seconds,rule,bars,gap_count,last_epoch,status,last_signal_epoch,evaluated_at) VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(symbol,provider,timeframe_seconds,rule) DO UPDATE SET bars=excluded.bars,gap_count=excluded.gap_count,last_epoch=excluded.last_epoch,status=excluded.status,last_signal_epoch=COALESCE(excluded.last_signal_epoch,quorum_rule_state.last_signal_epoch),evaluated_at=excluded.evaluated_at";


// Incremental weekly-dip evaluation. The first evaluation of every entry window (and any state that is not a completed evaluation in this same window)
// takes the ordinary full-window path, which also catches up any signal an earlier run missed. Later evaluations in the SAME window read only what the
// signal logic can depend on: the window's own candles plus 31 context candles before it, and the last completed daily closes straight from the stored
// candles (one batched statement per day slot, counted as ONE query by D1), so a backfilled or revised candle is seen immediately. Anything unexpected
// returns null and the caller runs the unchanged full-window path.
// Why the closes are inside the 9,000-candle window the full path reads: a day slot holds at most 86400/tf = 288 candles, so 26 slots hold at most 7,488.
// Recorded signals, status and last-signal epoch are identical to the full path. `bars` and `gap_count` (display telemetry only) are carried from the
// window-opening full evaluation and refresh at the next window open instead of at every candle.
const DIP_SLOTS_BACK=45;
async function dipIncremental(db,now,r,provider,state){
  if(!state||state.status!=="EVALUATED"||state.evaluated_at==null)return null;
  const W=dipWindowStart(now);
  if(dipWindowStart(state.evaluated_at)!==W)return null;                       // first evaluation in this window: full path
  const tf=r.tf,maDays=WEEKLY_DIP_DEFAULTS.maDays,from=W-tf;
  const win=(await db.prepare("SELECT epoch,open,high,low,close FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=? AND epoch>=? ORDER BY epoch").bind(r.symbol,provider,tf,from).all()).results;
  if(!win||!win.length||win.length>2*(86400/tf))return null;
  const pre=(await db.prepare("SELECT epoch,open,high,low,close FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=? AND epoch<? ORDER BY epoch DESC LIMIT 31").bind(r.symbol,provider,tf,from).all()).results.reverse();
  // Exactness guards. (1) Every row must sit on the timeframe grid, so a day slot holds at most 86400/tf rows and the 26 slots below fit inside the 9,000-row
  // window of the full path (the Worker's writers already reject off-grid epochs; this re-checks what was actually read). (2) NO context candle before the window
  // may close inside an entry window: the full path's "an earlier candle already closed below the average" scan walks back through consecutive in-window
  // candles, and only 31 context candles are read here. A week-long hole that leaves old in-window candles adjacent to this window is left to the full path.
  if(win.some(c=>c.epoch%tf!==0)||pre.some(c=>c.epoch%tf!==0))return null;
  if(pre.some(c=>inDipWindow(c.epoch+tf)))return null;
  const D0=daySlot(win[0].epoch);
  const feed=pre.concat(win),skip=pre.filter(c=>daySlot(c.epoch)<D0).length;
  if(feed.slice(skip).some(c=>daySlot(c.epoch)<D0))return null;                // candles must be ordered by day slot
  const stmts=[];for(let i=1;i<=DIP_SLOTS_BACK;i++){const sl=D0-i;stmts.push(db.prepare("SELECT epoch,close FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=? AND epoch>=? AND epoch<? ORDER BY epoch DESC LIMIT 1").bind(r.symbol,provider,tf,daySlotStart(sl),daySlotStart(sl+1)));}
  const res=await db.batch(stmts);
  if(!Array.isArray(res)||res.length!==stmts.length)return null;
  if(res.some(x=>!x||x.success===false||!Array.isArray(x.results)))return null;     // a failed or incomplete answer for ANY statement: full path
  const closes=[];for(let i=res.length-1;i>=0;i--){const row=res[i].results[0];if(row){if(!Number.isFinite(row.close)||row.epoch%tf!==0)return null;closes.push(row.close);}}
  if(closes.length<maDays)return null;                                         // not enough completed days: let the full path (with its seed rules) decide
  const candles=feed.map(x=>({ts:x.epoch,open:x.open,high:x.high,low:x.low,close:x.close}));
  const sig=weeklyDipSignalsWindow(candles,closes,skip);
  return {candles,sig,carry:{bars:state.bars,gaps:state.gap_count,lastSignal:state.last_signal_epoch}};
}

async function evaluateOne(db,now,r,provider){
  const key=[r.symbol,provider,r.tf,r.rule];
  const latest=await db.prepare("SELECT MAX(epoch) AS e FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=?").bind(r.symbol,provider,r.tf).first();
  if(!latest?.e)return "NO_DATA";
  const state=await db.prepare("SELECT last_epoch,status,bars,gap_count,last_signal_epoch,evaluated_at FROM quorum_rule_state WHERE symbol=? AND provider=? AND timeframe_seconds=? AND rule=?").bind(...key).first();
  if(r.gate&&!r.gate(now)){
    if(state?.status==="OUT_OF_WINDOW"&&state.last_epoch===latest.e)return "UNCHANGED";
    await db.prepare(UPSERT).bind(...key,0,0,latest.e,"OUT_OF_WINDOW",null,now).run();return "OUT_OF_WINDOW";
  }
  if(state&&state.status!=="OUT_OF_WINDOW"&&state.last_epoch===latest.e)return "UNCHANGED";
  if(r.incremental){
    let inc=null;try{inc=await dipIncremental(db,now,r,provider,state);}catch{inc=null;}
    if(inc){
      const statements=[];let lastSignal=inc.carry.lastSignal??null;
      for(let k=0;k<inc.candles.length;k++){
        const p=inc.sig[k]&&weeklyDipPlan(inc.candles,inc.sig,k);if(!p)continue;lastSignal=inc.candles[k].ts;
        statements.push(db.prepare("INSERT OR IGNORE INTO quorum_rule_signals(symbol,provider,timeframe_seconds,rule,epoch,side,source,entry,stop,tp1,tp1_share,trail_mult,atr,exit_epoch,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)")
          .bind(...key,inc.candles[k].ts,p.side,p.source,p.entry,p.stop,p.tp1??0,p.tp1Share??0,p.trailMult??0,p.atr??0,p.exitTs??null,now));
      }
      statements.push(db.prepare(UPSERT).bind(...key,inc.carry.bars,inc.carry.gaps,latest.e,"EVALUATED",lastSignal,now));
      await db.batch(statements);return "EVALUATED";
    }
  }
  const rows=(await db.prepare("SELECT epoch,open,high,low,close FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=? ORDER BY epoch DESC LIMIT ?").bind(r.symbol,provider,r.tf,r.window).all()).results.reverse();
  const candles=rows.map(x=>({ts:x.epoch,open:x.open,high:x.high,low:x.low,close:x.close}));
  let gaps=0;for(let i=1;i<candles.length;i++)if(candles[i].ts-candles[i-1].ts!==r.tf)gaps++;
  let status=candles.length<r.minBars?"WARMING_UP":"EVALUATED",lastSignal=null;const statements=[];
  if(status==="EVALUATED"){
    let seed=[];
    if(r.seed){try{seed=((await db.prepare("SELECT day_index AS day,close FROM quorum_daily_seed WHERE symbol=? ORDER BY day_index").bind(r.symbol).all()).results??[]);}catch{seed=[];}}
    const res=r.run(candles,seed);
    if(res.warming)status="WARMING_UP";
    else for(let k=r.warmup;k<candles.length;k++){
      const p=res.s[k]&&res.plan(k);if(!p)continue;lastSignal=candles[k].ts;
      statements.push(db.prepare("INSERT OR IGNORE INTO quorum_rule_signals(symbol,provider,timeframe_seconds,rule,epoch,side,source,entry,stop,tp1,tp1_share,trail_mult,atr,exit_epoch,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)")
        .bind(...key,candles[k].ts,p.side,p.source,p.entry,p.stop,p.tp1??0,p.tp1Share??0,p.trailMult??0,p.atr??0,p.exitTs??null,now));
    }
  }
  statements.push(db.prepare(UPSERT).bind(...key,candles.length,gaps,latest.e,status,lastSignal,now));
  await db.batch(statements);return status;
}

export async function evaluateRules(db,now,rules=RULES){
  const done=[];
  for(const r of rules){
    let providers;
    if(r.sources){providers=r.sources.map(provider=>({provider}));}
    // Every rule names its sources: DISTINCT provider over quorum_candles is not a prefix of the primary key, so it scanned every
    // stored bar of the symbol (about 2,400 rows for Step Index) on every scheduled run. Kept only as a fallback for unnamed sources.
    else try{providers=(await db.prepare("SELECT DISTINCT provider FROM quorum_candles WHERE symbol=? AND timeframe_seconds=?").bind(r.symbol,r.tf).all()).results;}
    catch{done.push([r.rule,"ERROR"]);continue;}
    for(const {provider} of providers){
      if(r.sources&&!r.sources.includes(provider))continue; // US30 is traded on Biquote only; Deriv US30 is retired
      // One rule failing (for example a table not migrated yet) must never stop the others.
      try{const st=await evaluateOne(db,now,r,provider);if(st!=="NO_DATA"||!r.sources)done.push([provider,st,r.rule]);}
      catch(error){console.warn("Quorum rule "+r.rule+" failed: "+String(error?.message??error).slice(0,200));done.push([provider,"ERROR",r.rule]);}
    }
  }
  return done;
}

export function ruleSpecs(rules=RULES){return rules.map(r=>({engine:"rule_runner",spec:{rule:r.rule},symbol:r.symbol,provider:(r.sources||["ANY"]).join("+"),timeframe:r.tf}));}
