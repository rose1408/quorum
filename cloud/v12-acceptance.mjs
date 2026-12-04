import {features,signal,hypotheses,WARM,FORWARD,validSample} from "./research-v12.mjs";
// Persistent research-only shadow account, independently stressed execution.
export function initialBook(equity=25){if(!Number.isFinite(equity)||equity<=0)throw Error("BOOK_EQUITY_INVALID");return {equity,peak:equity,dd:0,position:null,streak:0,halt:false,day:null,dayStart:equity,dayLocked:false,closed:0,netR:0,mark:equity};}
// cal (optional session calendar, see session-calendar.mjs): a closure may lie inside the window. Policy then is the same as the V12 simulator:
// no entry on the first bar after a closure, flat at the close of the last bar before one. Without cal nothing changes.
export function bookStep(state,rows,i,v,tf,final=false,cal=null){
 if(i<WARM||!validSample(rows,tf,cal))throw Error("BOOK_DATA_INVALID");
 const x=JSON.parse(JSON.stringify(state)),b=rows[i],day=Math.floor(b.epoch/86400),events=[];
 if(day!==x.day){x.day=day;x.dayStart=x.equity;x.dayLocked=false;}
 const afterClosure=b.epoch!==rows[i-1].epoch+tf,beforeClosure=!!cal&&cal.next(b.epoch,tf)!==b.epoch+tf;
 if(!x.position&&!x.halt&&!x.dayLocked&&!afterClosure){
  const f=features(rows,i-1),side=f?signal(rows,i-1,v,tf,f):0;
  if(side){const risk=f.atr*v.stop,cost=.25*f.atr,slip=.05*f.atr,entry=b.open+side*slip,stop=entry-side*risk,target=entry+side*risk*v.target;
   const size=Math.min(.125/(risk+cost+slip),.005*x.equity/(risk+cost+slip),Math.max(0,x.equity-.97*x.dayStart)/(risk+cost+slip),x.equity/entry);
   if(size>0&&stop>0&&target>0){x.position={side,entry,stop,target,risk,cost,slip,size,remaining:size,opened:b.epoch,age:0,partial:false,realized:0,netR:0};events.push({type:"OPEN",price:entry,size,modeledInitialLoss:size*(risk+cost+slip)});}
  }
 }
 const p=x.position;
 if(p){
  p.age++;const long=p.side===1;
  const close=(amount,price,type)=>{const fill=price-p.side*p.slip,pnl=amount*(p.side*(fill-p.entry)-p.cost);x.equity+=pnl;p.realized+=pnl;p.netR+=pnl/(p.size*p.risk);p.remaining-=amount;events.push({type,price:fill,size:amount,pnl});};
  const stopped=long?b.low<=p.stop:b.high>=p.stop,adverse=stopped?(long?Math.min(b.open,p.stop):Math.max(b.open,p.stop)):(long?b.low:b.high),worst=x.equity+p.remaining*(p.side*(adverse-p.entry)-p.cost-p.slip);
  x.dd=Math.max(x.dd,1-worst/x.peak);if(worst<=x.dayStart*.97)x.dayLocked=true;if(x.dd>=.10)x.halt=true;
  if(stopped)close(p.remaining,adverse,"STOP");
  else{
   const first=p.entry+p.side*p.risk;
   if(!p.partial&&v.target>1&&(long?b.high>=first:b.low<=first)){close(p.size*.5,first,"PARTIAL_1R");p.partial=true;}
   if(p.remaining>0&&(long?b.high>=p.target:b.low<=p.target))close(p.remaining,p.target,"TARGET");
   else if(p.remaining>0&&(final||p.age>=v.maxBars||x.dayLocked||x.halt||beforeClosure))close(p.remaining,b.close,final?"WINDOW_END":x.dayLocked||x.halt?"RISK_EXIT":p.age>=v.maxBars?"TIME_EXIT":"SESSION_CLOSE");
   else if(p.partial)p.stop=p.entry;
  }
  if(p.remaining<=1e-12){x.closed++;x.netR+=p.netR;x.streak=p.realized<0?x.streak+1:0;x.position=null;}
  x.peak=Math.max(x.peak,x.equity);x.dd=Math.max(x.dd,1-x.equity/x.peak);
  if(x.equity<=x.dayStart*.97)x.dayLocked=true;if(x.dd>=.10||x.streak>=4||x.equity<=0)x.halt=true;
 }
 x.mark=x.equity+(x.position?x.position.remaining*(x.position.side*(b.close-x.position.entry)-x.position.cost-x.position.slip):0);
 return {state:x,events,epoch:b.epoch,policy:"V12_STRESSED_PERSISTENT"};
}
export function chooseWork(markets,workers,now){const last=new Map(workers.map(w=>[w.worker_id,w.heartbeat_at]));return markets.filter(m=>m.hasData).slice().sort((a,b)=>(last.get("v12:"+a.key.join(":"))??0)-(last.get("v12:"+b.key.join(":"))??0)||a.key.join(":").localeCompare(b.key.join(":")))[0]??null;}
// A fixed bounded extension to the original candidate set; use ONLY prior
// completed evidence with decision timestamps preceding the new training sample.
// Never remove a baseline or change an already frozen definition.
export function evolve(symbol,tf,prior){
 const base=hypotheses(symbol,tf),counts=new Map();
 for(const x of prior){if(!x?.variant?.id||!x.forwardStress||!Number.isFinite(x.forwardStress.netR))continue;const c=counts.get(x.variant.id)||{n:0,positive:0};c.n++;c.positive+=x.positive?1:0;counts.set(x.variant.id,c);}
 const eligible=base.filter(v=>{const c=counts.get(v.id);return c?.n>=3&&c.positive===c.n;}).sort((a,b)=>a.id.localeCompare(b.id));
 if(!eligible.length)return base;
 const v=eligible[0];return [...base,{...v,id:v.id+"-STOP125",stop:v.stop*1.25}];
}
// Conservative review gate only: nonoverlap within each source/strategy, count
// *all* known tested definitions, conditional sign lower bound. Dependence is not
// established, so never output "certified", even after thresholds pass.
export function reviewEvidence(jobs,tf){
 const by=new Map(),tested=new Set();
 for(const j of jobs.slice().sort((a,b)=>(a.forward_start??0)-(b.forward_start??0))){
  let vs,d;try{vs=JSON.parse(j.hypotheses_json);d=JSON.parse(j.decision_json??"null");}catch{continue;}
  if(Array.isArray(vs))for(const v of vs)if(v?.id)tested.add(v.id);
  if(j.state!=="COMPLETED"||!d?.variant?.id||!Number.isSafeInteger(j.forward_start)||!Number.isFinite(d.forwardStress?.netR)||!Number.isFinite(d.forwardBase?.netR)||!Number.isInteger(d.forwardBase?.closed))continue;
  const id=d.variant.id,x=by.get(id)||{id,windows:0,trades:0,positive:0,stressNetR:0,netR:0,lastEnd:0,failures:0,maxStressDD:0};
  if(j.forward_start<=x.lastEnd)continue;
  x.lastEnd=j.forward_start+(FORWARD-1)*tf;x.windows++;x.trades+=d.forwardBase.closed;x.netR+=d.forwardBase.netR;x.stressNetR+=d.forwardStress.netR;x.positive+=d.positive?1:0;x.failures=d.positive?0:x.failures+1;x.maxStressDD=Math.max(x.maxStressDD,Number.isFinite(d.forwardStress.drawdown)?d.forwardStress.drawdown:1);by.set(id,x);
 }
 return [...by.values()].map(x=>{const lower=Math.max(0,x.positive/x.windows-Math.sqrt(Math.log(Math.max(1,tested.size)/.05)/(2*x.windows)));return {...x,tested:tested.size,conditionalLower:lower,status:x.failures>=3?"SUSPEND_REVIEW":x.windows>=30&&x.trades>=100&&lower>.5&&x.netR>0&&x.stressNetR>0&&x.maxStressDD<.10?"REVIEW_ELIGIBLE_DEPENDENCE_UNVERIFIED":"INSUFFICIENT_EVIDENCE",certified:false};});
}
// cal (optional): gaps the session calendar explains as closures are not repaired (nothing is missing); everything else is as before.
export function gapRange(rows,tf,now,cal=null){for(let i=rows.length-1;i>0;i--){if(cal&&cal.classify(rows[i-1].epoch,rows[i].epoch,tf)==="CLOSURE")continue;const from=rows[i-1].epoch+tf,end=rows[i].epoch,n=(end-from)/tf;if(Number.isInteger(n)&&n>=1&&n<=24&&end>=now-2*86400)return {from,end};}return null;}
// Every repairable hole, oldest first: gaps the calendar cannot explain, at most maxBars bars long, inside the lookback window.
// Used only to decide what to ASK the provider for; the provider's answer, never this function, decides whether data exists.
export function gapRanges(rows,tf,now,cal=null,lookbackSeconds=7*86400,maxBars=200){
  const out=[];
  for(let i=1;i<rows.length;i++){
    if(cal&&cal.classify(rows[i-1].epoch,rows[i].epoch,tf)==="CLOSURE")continue;
    const from=rows[i-1].epoch+tf,end=rows[i].epoch,n=(end-from)/tf;
    if(Number.isInteger(n)&&n>=1&&end>=now-lookbackSeconds)out.push({from,end:Math.min(end,from+maxBars*tf),holeEnd:end,bars:n});
  }
  return out;
}
export function portfolioSummary(rows){
 const slots=["STEP_INDEX:300","XAUUSD:300","XAUUSD:900","US30:300"],by=new Map();
 for(const r of rows){const k=r.symbol+":"+r.timeframe_seconds;if(!slots.includes(k)||by.has(k))continue;let a;try{a=JSON.parse(r.account_json)}catch{continue;}if(!Number.isFinite(a.equity))continue;by.set(k,{slot:k,provider:r.provider,state:r.state,equity:a.equity,mark:Number.isFinite(a.mark)?a.mark:null,open:!!a.position,reserve:["ACTIVE","GAP_SUSPENDED"].includes(r.state)?.125:0});}
 const items=slots.map(k=>by.get(k)??{slot:k,provider:null,state:"UNALLOCATED",equity:25,mark:25,open:false,reserve:0});
 return {items,realizedEquity:items.reduce((n,x)=>n+x.equity,0),reserved:items.reduce((n,x)=>n+x.reserve,0),open:items.filter(x=>x.open).length,markToMarket:items.some(x=>x.state==="GAP_SUSPENDED"||(x.open&&x.mark===null))?null:items.reduce((n,x)=>n+(x.mark??x.equity),0),modeledOnly:true};
}
