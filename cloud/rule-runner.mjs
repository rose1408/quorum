// Runs the real rules on the candles the worker has already stored. Reads only; writes signal evidence.
import {fusionSignals,fusionPlan} from "./rules.mjs";
export const RULES = Object.freeze([
  {rule:"xau_fusion",symbol:"XAUUSD",tf:900,warmup:250,minBars:300,window:1500,run:(c)=>{const s=fusionSignals(c);return {s,plan:k=>fusionPlan(c,s,k)};}},
]);
export async function evaluateRules(db,now,rules=RULES){
  const done=[];
  for(const r of rules){
    const providers=(await db.prepare("SELECT DISTINCT provider FROM quorum_candles WHERE symbol=? AND timeframe_seconds=?").bind(r.symbol,r.tf).all()).results;
    for(const {provider} of providers){
      const key=[r.symbol,provider,r.tf,r.rule];
      const latest=await db.prepare("SELECT MAX(epoch) AS e FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=?").bind(r.symbol,provider,r.tf).first();
      const state=await db.prepare("SELECT last_epoch FROM quorum_rule_state WHERE symbol=? AND provider=? AND timeframe_seconds=? AND rule=?").bind(...key).first();
      if(!latest?.e||state?.last_epoch===latest.e){done.push([provider,"UNCHANGED"]);continue;}
      const rows=(await db.prepare("SELECT epoch,open,high,low,close FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=? ORDER BY epoch DESC LIMIT ?").bind(r.symbol,provider,r.tf,r.window).all()).results.reverse();
      const candles=rows.map(x=>({ts:x.epoch,open:x.open,high:x.high,low:x.low,close:x.close}));
      let gaps=0;for(let i=1;i<candles.length;i++)if(candles[i].ts-candles[i-1].ts!==r.tf)gaps++;
      const status=candles.length<r.minBars?"WARMING_UP":"EVALUATED";
      let lastSignal=null;const statements=[];
      if(status==="EVALUATED"){
        const {s,plan}=r.run(candles);
        for(let k=r.warmup;k<candles.length;k++){const p=s[k]&&plan(k);if(!p)continue;lastSignal=candles[k].ts;
          statements.push(db.prepare("INSERT OR IGNORE INTO quorum_rule_signals(symbol,provider,timeframe_seconds,rule,epoch,side,source,entry,stop,tp1,tp1_share,trail_mult,atr,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)")
            .bind(...key,candles[k].ts,p.side,p.source,p.entry,p.stop,p.tp1,p.tp1Share,p.trailMult,p.atr,now));}
      }
      statements.push(db.prepare("INSERT INTO quorum_rule_state(symbol,provider,timeframe_seconds,rule,bars,gap_count,last_epoch,status,last_signal_epoch,evaluated_at) VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(symbol,provider,timeframe_seconds,rule) DO UPDATE SET bars=excluded.bars,gap_count=excluded.gap_count,last_epoch=excluded.last_epoch,status=excluded.status,last_signal_epoch=COALESCE(excluded.last_signal_epoch,quorum_rule_state.last_signal_epoch),evaluated_at=excluded.evaluated_at")
        .bind(...key,candles.length,gaps,latest.e,status,lastSignal,now));
      await db.batch(statements);done.push([provider,status]);
    }
  }
  return done;
}
