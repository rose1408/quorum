// V12 exploratory research. Separate immutable hypotheses; never alter V3 trials.
// Each evaluation uses closed, chronological candles and one candidate per scheduler slot.
const mean=a=>a.reduce((x,y)=>x+y,0)/a.length;
export const V12_POLICY="research-v4-exploratory";
export const WARM=66,TRAIN=96,HOLD=48,SPAN=WARM+TRAIN+HOLD,FORWARD=48;
// cal (optional) is a session calendar with classify(a,b,tf); without it bars must be exactly tf apart (the original rule). With it a gap is
// accepted only when the calendar says a closure explains it. Missing data and calendar mismatches are rejected.
export function validSample(rows,tf,cal=null){return Array.isArray(rows)&&rows.length>0&&rows.every((b,i)=>Number.isSafeInteger(b.epoch)&&b.epoch>0&&b.epoch%tf===0&&(!i||(cal?['CONTIGUOUS','CLOSURE'].includes(cal.classify(rows[i-1].epoch,b.epoch,tf)):b.epoch-rows[i-1].epoch===tf))&&[b.open,b.high,b.low,b.close].every(x=>Number.isFinite(x)&&x>0)&&b.low<=Math.min(b.open,b.close)&&b.high>=Math.max(b.open,b.close));}
function ema(xs,n){let v=xs[0],a=2/(n+1);for(let i=1;i<xs.length;i++)v+=a*(xs[i]-v);return v;}
function wma(xs,n){const a=xs.slice(-n);return a.reduce((s,x,i)=>s+x*(i+1),0)/(a.length*(a.length+1)/2);}
function hull(xs,n){const a=[],k=Math.round(Math.sqrt(n));for(let j=xs.length-k+1;j<=xs.length;j++){const v=xs.slice(0,j);a.push(2*wma(v,Math.floor(n/2))-wma(v,n));}return wma(a,k);}
function tr(b,p){return Math.max(b.high-b.low,Math.abs(b.high-p.close),Math.abs(b.low-p.close));}
export function features(rows,i){
 if(i<65)return null;
 const xs=rows.slice(i-65,i+1),c=xs.map(b=>b.close),b=xs.at(-1),p=xs.at(-2);
 const trs=xs.slice(1).map((x,j)=>tr(x,xs[j])),atr=mean(trs.slice(-14)),longATR=mean(trs.slice(-50));
 if(!(atr>0&&longATR>0))return null;
 const fast=ema(c,12),slow=ema(c,26),ema20=ema(c,20),ema50=ema(c,50),hma=hull(c,21),prevHma=hull(c.slice(0,-1),21);
 const deltas=c.slice(1).map((x,j)=>x-c[j]).slice(-14),up=mean(deltas.map(x=>Math.max(0,x))),down=mean(deltas.map(x=>Math.max(0,-x))),rsi=down===0?(up===0?50:100):100-100/(1+up/down);
 const macds=[];for(let j=c.length-8;j<=c.length;j++){const a=c.slice(0,j);macds.push(ema(a,12)-ema(a,26));}
 const macd=fast-slow,hist=macd-ema(macds,9),basis=mean(c.slice(-20)),sd=Math.sqrt(mean(c.slice(-20).map(x=>(x-basis)**2))),prior=xs.slice(-21,-1),hi=Math.max(...prior.map(x=>x.high)),lo=Math.min(...prior.map(x=>x.low));
 const direction=ema20>ema50?1:ema20<ema50?-1:0,strength=Math.abs(ema20-ema50)/atr;
 return {atr,longATR,volatility:atr/longATR>=1.35?"HIGH":atr/longATR<=.75?"LOW":"NORMAL",regime:strength>=.65?"TREND":"RANGE",direction,ema20,ema50,hma,hullSlope:hma-prevHma,rsi,macd,hist,roc:(b.close-xs.at(-6).close)/atr,basis,sd,hi,lo,body:(b.close-b.open)/atr,close:b.close,prevClose:p.close,breakout:b.close>hi?1:b.close<lo?-1:0};
}
// Derive M15 context from the same provider's three completed M5 candles.
// No use of the current unfinished M15 candle; no invented bars or cross-provider mixing.
export function confirmedM15(rows,i){
 if(i<35)return null;
 const asOf=rows[i].epoch+300,end=Math.floor(asOf/900)*900,by=new Map(rows.slice(Math.max(0,i-38),i+1).map(b=>[b.epoch,b]));
 const closes=[];
 for(let t=end-10*900;t<end;t+=900){const a=[by.get(t),by.get(t+300),by.get(t+600)];if(a.some(x=>!x))return null;closes.push(a[2].close);}
 const fast=mean(closes.slice(-4)),slow=mean(closes);return {end,direction:Math.sign(fast-slow)};
}
const def=(family,threshold=1,stop=1,target=1.5,mtf=false)=>({id:["v4",family,threshold,stop,target,mtf?"M15":"LOCAL"].join("-"),family,threshold,stop,target,mtf,maxBars:6});
export function hypotheses(symbol,tf){
 const core=[def("EMA_TREND"),def("DONCHIAN"),def("RSI_REVERSION",30,1,1.5),def("HULL_PULLBACK"),def("MACD_MOMENTUM"),def("BAND_REVERSION",2),def("STRUCTURE_BODY",.5,1.25,2)];
 if(symbol==="XAUUSD"&&tf===300)core.push(def("EMA_TREND",1,1,1.5,true),def("DONCHIAN",1,1,1.5,true));
 return core;
}
export function signal(rows,i,v,tf,f=null){
 f=f??features(rows,i);if(!f)return 0;let s=0;
 switch(v.family){
 case "EMA_TREND":s=f.regime==="TREND"&&f.direction*f.hist>0&&f.direction*f.body>0?f.direction:0;break;
 case "DONCHIAN":s=f.breakout;break;
 case "RSI_REVERSION":s=f.regime==="RANGE"?(f.rsi<v.threshold?1:f.rsi>100-v.threshold?-1:0):0;break;
 case "HULL_PULLBACK":s=f.direction>0&&f.hullSlope>0&&f.prevClose<f.hma&&f.close>f.hma?1:f.direction<0&&f.hullSlope<0&&f.prevClose>f.hma&&f.close<f.hma?-1:0;break;
 case "MACD_MOMENTUM":s=f.hist>0&&f.roc>v.threshold?1:f.hist<0&&f.roc< -v.threshold?-1:0;break;
 case "BAND_REVERSION":s=f.sd>0&&f.regime==="RANGE"?(f.close<f.basis-v.threshold*f.sd?1:f.close>f.basis+v.threshold*f.sd?-1:0):0;break;
 case "STRUCTURE_BODY":s=f.breakout&&f.breakout*f.body>=v.threshold?f.breakout:0;break;
 }
 if(v.mtf){const m=tf===300?confirmedM15(rows,i):null;if(!m||m.direction!==s)return 0;}
 return s;
}
// Single pass over bounded windows, fixed risk, conservative stop-first, partial 1R,
// adverse gap fills, stressed execution. No same-bar breakeven; no orders.
export function simulate(rows,start,end,v,tf,stress=false,cache=null){
 let equity=100,peak=100,dd=0,p=null,day=-1,dayStart=100,locked=false,halt=false,streak=0;const trades=[];
 for(let i=start;i<end;i++){
  const b=rows[i],d=Math.floor(b.epoch/86400);if(d!==day){day=d;dayStart=equity;locked=false;}
  // Session policy (only matters when the window contains a closure): no entry on the first bar after one, and flat on the last bar before one.
  const afterClosure=i>0&&b.epoch!==rows[i-1].epoch+tf,beforeClosure=i+1<end&&rows[i+1].epoch!==b.epoch+tf;
  if(!p&&!halt&&!locked&&equity>0&&!afterClosure){
   const f=cache?.[i-1]??features(rows,i-1),side=signal(rows,i-1,v,tf,f);
   if(side&&f){const risk=f.atr*v.stop,cost=f.atr*(stress?.25:.10),slip=stress?.05*f.atr:0,entry=b.open+side*slip,size=Math.min(.005*equity/(risk+cost+slip),Math.max(0,equity-.97*dayStart)/(risk+cost+slip),equity/entry);
    if(size>0&&entry-side*risk>0&&entry+side*risk*v.target>0)p={side,entry,risk,cost,slip,stop:entry-side*risk,target:entry+side*risk*v.target,size,left:size,partial:false,pnl:0,opened:b.epoch,age:0};}
  }
  if(!p)continue;p.age++;const long=p.side===1;
  const exit=(amount,price)=>{const pnl=amount*(p.side*(price-p.entry)-p.cost-p.slip);p.pnl+=pnl;equity+=pnl;p.left-=amount;};
  const stopped=long?b.low<=p.stop:b.high>=p.stop,adverse=stopped?(long?Math.min(b.open,p.stop):Math.max(b.open,p.stop)):(long?b.low:b.high),mark=equity+p.left*(p.side*(adverse-p.entry)-p.cost-p.slip);
  dd=Math.max(dd,1-mark/peak);if(mark<=.97*dayStart)locked=true;if(dd>=.10)halt=true;
  let reason="";
  if(stopped){exit(p.left,adverse);reason="STOP";}
  else{
   if(!p.partial&&v.target>1&&(long?b.high>=p.entry+p.risk:b.low<=p.entry-p.risk)){exit(p.size/2,p.entry+p.side*p.risk);p.partial=true;}
   if(p.left>0&&(long?b.high>=p.target:b.low<=p.target)){exit(p.left,p.target);reason="TARGET";}
   else if(p.left>0&&(halt||locked||p.age>=v.maxBars||i===end-1||beforeClosure)){exit(p.left,b.close);reason=halt||locked?"RISK_EXIT":i===end-1?"WINDOW_END":p.age>=v.maxBars?"TIME_EXIT":"SESSION_CLOSE";}
   else if(p.partial)p.stop=p.entry;
  }
  peak=Math.max(peak,equity);dd=Math.max(dd,1-equity/peak);if(dd>=.10||equity<=0)halt=true;
  if(p.left<=1e-12){streak=p.pnl<0?streak+1:0;if(streak>=4)halt=true;trades.push({opened:p.opened,epoch:b.epoch,netR:p.pnl/(p.size*p.risk),pnl:p.pnl,equity,partial:p.partial,reason});p=null;}
 }
 return {closed:trades.length,netR:trades.reduce((n,x)=>n+x.netR,0),equity,drawdown:dd,halt,trades};
}
const compact=r=>({closed:r.closed,netR:r.netR,equity:r.equity,drawdown:r.drawdown,halt:r.halt});
export function scoreHypothesis(rows,v,tf,cal=null){
 if(rows.length!==SPAN||!validSample(rows,tf,cal))throw Error("V12_INVALID_SAMPLE");
 const cache=rows.slice(0,WARM+TRAIN).map((_,i)=>features(rows,i)),splits=[];
 for(let i=0;i<3;i++){const start=WARM+i*32;splits.push(compact(simulate(rows,start,start+32,v,tf,false,cache)));}
 const stress=compact(simulate(rows,WARM,WARM+TRAIN,v,tf,true,cache));
 const neighbors=[.8,1.2].map(k=>compact(simulate(rows,WARM,WARM+TRAIN,{...v,stop:v.stop*k},tf,true,cache)));
 return {variant:v,splits,stress,neighbors,eligible:splits.every(x=>x.closed>=3&&x.netR>0&&!x.halt)&&stress.netR>0&&!stress.halt&&neighbors.every(x=>x.netR>0&&!x.halt),score:splits.reduce((n,x)=>n+x.netR,0)};
}
export function holdout(rows,v,tf){const base=simulate(rows,WARM+TRAIN,SPAN,v,tf),stress=simulate(rows,WARM+TRAIN,SPAN,v,tf,true);return {base:compact(base),stress:compact(stress),qualified:base.closed>=5&&stress.closed>=5&&base.netR>0&&stress.netR>0&&!base.halt&&!stress.halt};}
// Deterministic moving-block resampling of realized per-position R, not a
// calibrated probability forecast. Require sufficient sample; cap work.
export function blockBootstrap(trades,seed=917){
 const xs=trades.map(t=>t.netR).filter(Number.isFinite),n=xs.length;
 if(n<30)return {status:"INSUFFICIENT_TRADES",n};
 let state=seed>>>0;const rand=()=>{state=(Math.imul(1664525,state)+1013904223)>>>0;return state/4294967296;};
 const out=[],block=5;
 for(let r=0;r<128;r++){let sum=0,k=0;while(k<n){const start=Math.floor(rand()*n);for(let j=0;j<block&&k<n;j++,k++)sum+=xs[(start+j)%n];}out.push(sum/n);}
 out.sort((a,b)=>a-b);return {status:"EXPLORATORY_BLOCK_RESAMPLE",n,block,replicates:128,lower:out[3],median:out[64],upper:out[124]};
}
export function coverageStats(rows,tf,now){const n=rows?.n??0,first=rows?.first??null,last=rows?.last??null;return {n,first,last,observedSpanDays:n?(last-first+tf)/86400:0,ageSeconds:n?Math.max(0,now-last-tf):null,targets:[30,90,365].map(d=>({days:d,spanReached:n>0&&last-first+tf>=d*86400,coverageNotCertified:true}))};}
