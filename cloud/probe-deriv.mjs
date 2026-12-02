// One-shot public feed diagnostic; no broker login or Cloudflare secrets.
import {derivRequest,parseDeriv} from "./worker.mjs";
let failed=false;
for(const [symbol,tf] of [["stpRNG",300],["OTC_DJI",300],["frxXAUUSD",300],["frxXAUUSD",900]]){
 try{
  const p=await derivRequest(symbol,tf);
  const rows=p.candles??[];
  const issues={fieldType:0,epoch:0,alignment:0,ordering:0,finite:0,ohlc:0};
  const offsets=new Set();let previous=0;
  for(const r of rows){
   const raw=[r.epoch,r.open,r.high,r.low,r.close], [t,o,h,l,c]=raw.map(Number);
   if(raw.some(v=>v===null||v===""||!["string","number"].includes(typeof v)))issues.fieldType++;
   if(!Number.isSafeInteger(t)||t<=0)issues.epoch++;
   if(t%tf){issues.alignment++;offsets.add(t%tf);}
   if(t<=previous)issues.ordering++;
   if(![o,h,l,c].every(Number.isFinite))issues.finite++;
   if(l<=0||h<Math.max(o,c)||l>Math.min(o,c)||h<l)issues.ohlc++;
   previous=t;
  }
  let status,closed=0,excludedLeadingEpoch=null;
  try{const r=parseDeriv(p,symbol,Math.floor(Date.now()/1000),null,symbol==="stpRNG",tf);status="PARSED";closed=r.candles.length;excludedLeadingEpoch=r.excludedLeadingEpoch??null;}
  catch(e){status=e.message;failed=true;}
  console.log(JSON.stringify({symbol,tf,rows:rows.length,status,closed,excludedLeadingEpoch,issues,offsets:[...offsets].slice(0,10),first:rows[0]?.epoch,last:rows.at(-1)?.epoch}));
 }catch(e){failed=true;console.log(JSON.stringify({symbol,tf,status:e.message}));}
}
if(failed)process.exitCode=1;
