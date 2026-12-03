// Runs the real rules on the candles the worker has already stored. Reads only; writes signal evidence.
import {fusionSignals,fusionPlan} from "./rules.mjs";
import {stepQSignals,stepQPlan} from "./stepq.mjs";
import {weeklyDipSignals,weeklyDipPlan,allDayLongSignals,allDayLongPlan,weekdayOf,minuteOfDay,US30_CLOCK} from "./us30.mjs";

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
  {rule:"step_q",symbol:"STEP_INDEX",tf:300,warmup:250,minBars:300,window:1500,
    run:c=>{const s=stepQSignals(c);return {s,plan:k=>stepQPlan(c,s,k)};}},
  {rule:"us30_weekly_dip",symbol:"US30",tf:300,sources:["BIQUOTE_AGGREGATE"],warmup:0,minBars:3,window:9000,gate:dipWindow,seed:true,
    run:(c,seed)=>{const s=weeklyDipSignals(c,{},undefined,seed);return {s,plan:k=>weeklyDipPlan(c,s,k),warming:s.dailyCloses<25};}},
  {rule:"ustec_weekly_dip",symbol:"USTEC",tf:300,sources:["BIQUOTE_AGGREGATE"],warmup:0,minBars:3,window:9000,gate:dipWindow,seed:true,
    run:(c,seed)=>{const s=weeklyDipSignals(c,{maDays:9},undefined,seed);return {s,plan:k=>weeklyDipPlan(c,s,k),warming:s.dailyCloses<9};}},
  {rule:"de30_weekly_dip",symbol:"DE30",tf:300,sources:["BIQUOTE_AGGREGATE"],warmup:0,minBars:3,window:9000,gate:dipWindowDE,seed:true,
    run:(c,seed)=>{const s=weeklyDipSignals(c,{maDays:40,startMinute:15*60+4},undefined,seed);return {s,plan:k=>weeklyDipPlan(c,s,k),warming:s.dailyCloses<40};}},
  {rule:"us30_all_day_long",symbol:"US30",tf:300,sources:["BIQUOTE_AGGREGATE"],warmup:1,minBars:3,window:60,gate:dayWindow,
    run:c=>{const s=allDayLongSignals(c);return {s,plan:k=>allDayLongPlan(c,s,k)};}},
]);

const UPSERT="INSERT INTO quorum_rule_state(symbol,provider,timeframe_seconds,rule,bars,gap_count,last_epoch,status,last_signal_epoch,evaluated_at) VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(symbol,provider,timeframe_seconds,rule) DO UPDATE SET bars=excluded.bars,gap_count=excluded.gap_count,last_epoch=excluded.last_epoch,status=excluded.status,last_signal_epoch=COALESCE(excluded.last_signal_epoch,quorum_rule_state.last_signal_epoch),evaluated_at=excluded.evaluated_at";

async function evaluateOne(db,now,r,provider){
  const key=[r.symbol,provider,r.tf,r.rule];
  const latest=await db.prepare("SELECT MAX(epoch) AS e FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=?").bind(r.symbol,provider,r.tf).first();
  if(!latest?.e)return "NO_DATA";
  const state=await db.prepare("SELECT last_epoch,status FROM quorum_rule_state WHERE symbol=? AND provider=? AND timeframe_seconds=? AND rule=?").bind(...key).first();
  if(r.gate&&!r.gate(now)){
    if(state?.status==="OUT_OF_WINDOW"&&state.last_epoch===latest.e)return "UNCHANGED";
    await db.prepare(UPSERT).bind(...key,0,0,latest.e,"OUT_OF_WINDOW",null,now).run();return "OUT_OF_WINDOW";
  }
  if(state&&state.status!=="OUT_OF_WINDOW"&&state.last_epoch===latest.e)return "UNCHANGED";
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
