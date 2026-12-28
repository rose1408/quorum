const govSha=async x=>[...new Uint8Array(await crypto.subtle.digest("SHA-256",new TextEncoder().encode(x)))].map(b=>b.toString(16).padStart(2,"0")).join("");
import {ctraderRoute,configured as ctConfigured,withVault,demoSession} from "./ctrader.mjs";
import * as V12 from "./research-v12.mjs";
import * as Accept from "./v12-acceptance.mjs";
// ---- inlined from session-calendar.mjs ----
// Session calendar for markets that close every day and over the weekend (gold and US30 on the Biquote feed).
//
// Observed on production 2026-12-04 (Biquote M5, bar-open epochs, winter): last bar 21:55 UTC, next bar 23:00 UTC every weekday,
// and Friday ~21:55 to Sunday 23:00. That is New York 17:00-18:00 ET (daily break) and Friday 17:00 ET to Sunday 18:00 ET (weekend),
// so the calendar is defined in New York local time and follows US daylight saving. It does NOT know exchange holidays or early closes:
// a bar missing for any reason the calendar does not explain is reported as MISSING, never silently bridged.
//
// A bar with open time x (aligned to the timeframe) exists iff x is open. All boundaries are on the hour, so 5 and 15 minute bars
// never straddle one.
const NY17_VERSION="NY17-v1";
const H=3600,D=86400;

// US Eastern offset from UTC in seconds: -4h from the second Sunday of March 02:00 local to the first Sunday of November 02:00 local.
function nyOffset(t){
  const y=new Date(t*1000).getUTCFullYear();
  const nthSunday=(month,n)=>{const first=new Date(Date.UTC(y,month,1)).getUTCDay();return 1+((7-first)%7)+(n-1)*7;};
  const start=Date.UTC(y,2,nthSunday(2,2),7)/1000;  // 02:00 EST = 07:00 UTC
  const end=Date.UTC(y,10,nthSunday(10,1),6)/1000;  // 02:00 EDT = 06:00 UTC
  return t>=start&&t<end?-4*H:-5*H;
}
const local=t=>t+nyOffset(t);
function toUtc(localSeconds){ // local wall clock to UTC; the ambiguous hour never matters here (all boundaries are 17:00/18:00)
  for(const off of [-4*H,-5*H]){const u=localSeconds-off;if(u+nyOffset(u)===localSeconds)return u;}
  return localSeconds+5*H;
}
const parts=t=>{const l=local(t),dayStart=Math.floor(l/D)*D;return {dow:new Date(l*1000).getUTCDay(),sec:l-dayStart,dayStart};};

function isOpen(t){
  const {dow,sec}=parts(t);
  if(dow===6)return false;
  if(dow===0)return sec>=18*H;
  if(dow===5)return sec<17*H;
  return !(sec>=17*H&&sec<18*H);
}
// First open instant at or after t.
function openAtOrAfter(t){
  if(isOpen(t))return t;
  const {dow,sec,dayStart}=parts(t);
  let target;
  if(dow===6)target=dayStart+D+18*H;
  else if(dow===0)target=dayStart+18*H;
  else if(dow===5)target=dayStart+2*D+18*H;
  else target=dayStart+18*H;
  return toUtc(target);
}
// Start of the closure that contains t (t must be closed).
function closureStart(t){
  const {dow,dayStart}=parts(t);
  if(dow===6)return toUtc(dayStart-D+17*H);
  if(dow===0)return toUtc(dayStart-2*D+17*H);
  return toUtc(dayStart+17*H);
}
const alignUp=(t,tf)=>Math.ceil(t/tf)*tf;
const alignDown=(t,tf)=>Math.floor(t/tf)*tf;

function nextBar(e,tf){return alignUp(openAtOrAfter(e+tf),tf);}
function prevBar(e,tf){
  let t=e-tf;
  if(isOpen(t))return alignDown(t,tf);
  return alignDown(closureStart(t)-1,tf);
}
function addBars(e,n,tf){
  let x=e;
  for(let i=0;i<Math.abs(n);i++)x=n>0?nextBar(x,tf):prevBar(x,tf);
  return x;
}
// Gap between two stored consecutive bars a<b.
//   CONTIGUOUS  b=a+tf
//   CLOSURE     the calendar says the next bar after a is b (a break or weekend lies between)
//   MISSING     the calendar expects a bar before b: missing data, or an unmodelled holiday or early close
//   MISMATCH    b opens inside a modelled closure: the calendar is wrong for this feed
function classifyGap(a,b,tf){
  if(b===a+tf)return isOpen(b)?"CONTIGUOUS":"MISMATCH"; // adjacent bars are only normal if the second one is inside open time
  const expected=nextBar(a,tf);
  if(expected===b)return "CLOSURE";
  return expected<b?"MISSING":"MISMATCH";
}
function inspectSequence(rows,tf){
  const out={ok:true,closures:0,problems:[]};
  for(let i=0;i<rows.length;i++)if(!isOpen(rows[i].epoch)){out.ok=false;out.problems.push({index:i,epoch:rows[i].epoch,kind:"MISMATCH"});}
  for(let i=1;i<rows.length;i++){
    const kind=classifyGap(rows[i-1].epoch,rows[i].epoch,tf);
    if(kind==="CLOSURE")out.closures++;
    else if(kind!=="CONTIGUOUS"){out.ok=false;out.problems.push({index:i,epoch:rows[i].epoch,kind});}
  }
  return out;
}

const NY17={version:NY17_VERSION,next:nextBar,prev:prevBar,add:addBars,classify:classifyGap,isOpen};

// Calendar for a stream, or null (strict contiguous bars, the original behaviour). 24/7 feeds and unknown feeds stay strict:
// an unknown calendar must fail closed, and crypto has no closures to explain.
function calendarFor(symbol,provider){
  if(provider==="BIQUOTE_AGGREGATE"&&(symbol==="XAUUSD"||symbol==="US30"))return NY17;
  return null;
}
// Windows whose cutoff (or forward start) precedes this instant keep the original strict rule, so experiments frozen before the
// change are never reinterpreted. 2026-12-07 00:00 UTC.
const SESSION_CALENDAR_ACTIVE_FROM=Date.UTC(2026,11,7)/1000;
const calendarForEpoch=(symbol,provider,epoch)=>epoch>=SESSION_CALENDAR_ACTIVE_FROM?calendarFor(symbol,provider):null;

// ---- inlined from rules.mjs ----
// Quorum real rules for the cloud worker: a line-by-line port of the Python engine's XAUUSD Premium Fusion
// (quorum/agents/ported.py). Parity with Python is enforced by rules.test.mjs against fixtures written by the engine.
// Advisory research only. Nothing here places an order.
const NAN = NaN;
const isNaN_ = x => x !== x;
class RMA { constructor(n){this.n=n;this.alpha=1/n;this.count=0;this.total=0;this.value=NAN;}
  update(x){ if(isNaN_(x))return this.value;
    if(this.count<this.n){this.count++;this.total+=x;if(this.count===this.n)this.value=this.total/this.n;return this.value;}
    this.value=this.alpha*x+(1-this.alpha)*this.value;return this.value;} }
class EMA { constructor(n){this.alpha=2/(n+1);this.value=NAN;}
  update(x){this.value=isNaN_(this.value)?x:this.alpha*x+(1-this.alpha)*this.value;return this.value;} }
class SMA { constructor(n){this.n=n;this.buf=[];this.total=0;}
  update(x){this.buf.push(x);this.total+=x;if(this.buf.length>this.n)this.total-=this.buf.shift();return this.buf.length===this.n?this.total/this.n:NAN;} }
class RSI { constructor(n){this.up=new RMA(n);this.down=new RMA(n);this.prev=NAN;}
  update(x){ if(isNaN_(this.prev)){this.prev=x;return NAN;}
    const ch=x-this.prev;this.prev=x;
    const u=this.up.update(Math.max(ch,0)),d=this.down.update(Math.max(-ch,0));
    if(isNaN_(u)||isNaN_(d))return NAN; if(d===0)return 100; if(u===0)return 0;
    return 100-100/(1+u/d);} }
class DMI { constructor(n=14){this.tr=new RMA(n);this.plus=new RMA(n);this.minus=new RMA(n);this.adxRma=new RMA(n);this.prev=null;this.diPlus=NAN;this.diMinus=NAN;this.adx=NAN;}
  update(c,tr){ if(this.prev===null){this.prev=c;return;}
    const up=c.high-this.prev.high,down=this.prev.low-c.low;this.prev=c;
    const plus=(up>down&&up>0)?up:0,minus=(down>up&&down>0)?down:0;
    const t=this.tr.update(tr),p=this.plus.update(plus),m=this.minus.update(minus);
    if(isNaN_(t)||isNaN_(p)||isNaN_(m)||t===0)return;
    this.diPlus=100*p/t;this.diMinus=100*m/t;const total=this.diPlus+this.diMinus;
    this.adx=this.adxRma.update(100*Math.abs(this.diPlus-this.diMinus)/(total!==0?total:1));} }
function trueRange(c,prev){return prev?Math.max(c.high-c.low,Math.abs(c.high-prev.close),Math.abs(c.low-prev.close)):c.high-c.low;}
class Resampler { constructor(bucket){this.bucket=bucket;this.cur=null;}
  push(c){const b=Math.floor(c.ts/this.bucket);let done=null;
    if(this.cur===null||b!==this.cur[0]){if(this.cur!==null)done=[this.cur[1],this.cur[2],this.cur[3],this.cur[4]];this.cur=[b,c.open,c.high,c.low,c.close];}
    else{this.cur[2]=Math.max(this.cur[2],c.high);this.cur[3]=Math.min(this.cur[3],c.low);this.cur[4]=c.close;}
    return done;} }
const FUSION_DEFAULTS = Object.freeze({atrPeriod:10,fastLen:21,slowLen:55,utKey:1.5,rsiLen:14,htfS:3600,htfLen:50,useAdx:true,minAdx:18,useRsi:true,
  stopMult:1.5,tp1Mult:1.3,tp1Percent:75,trailImmediately:true,runnerAtr:3.5,moveBe:true,minAtr:0,maxAtr:0,newsMode:true,newsAtrLen:50,newsAtrRatio:1.8,
  newsBarRatio:1.5,newsMaxBarRatio:3.5,breakoutLen:12,newsMinBody:0.55,newsCooldown:8,newsStopMult:2.0,useStrongAdx:false,strongAdx:25,useEmaGap:false,
  emaGapAtr:0.3,useVolRegime:false,regimeLen:50,regimeMin:0.75,regimeMax:2.25});
// Decisions for every candle: null, or {side, source, stopMult}. Each value uses candles up to its own only.
function fusionSignals(candles, over={}) {
  const p={...FUSION_DEFAULTS,...over};
  const atrRma=new RMA(p.atrPeriod),fast=new EMA(p.fastLen),slow=new EMA(p.slowLen),rsi=new RSI(p.rsiLen),dmi=new DMI(14);
  const htf=new Resampler(p.htfS),htfEma=new EMA(p.htfLen),newsBase=new SMA(p.newsAtrLen),regimeBase=new SMA(p.regimeLen);
  let htfClose=NAN,prev=null,ut=NAN,lastNews=null;const highs=[],lows=[];const out=[],feat=[];
  for(let k=0;k<candles.length;k++){
    const c=candles[k],tr=trueRange(c,prev),atr=atrRma.update(tr);
    const priorUt=isNaN_(ut)?c.close:ut,oldClose=prev?prev.close:NAN,loss=p.utKey*atr;let newUt;
    if(isNaN_(loss))newUt=NAN;
    else if(c.close>priorUt&&oldClose>priorUt)newUt=Math.max(priorUt,c.close-loss);
    else if(c.close<priorUt&&oldClose<priorUt)newUt=Math.min(priorUt,c.close+loss);
    else newUt=c.close>priorUt?c.close-loss:c.close+loss;
    const oldUt=ut;ut=newUt;
    const utBuy=!isNaN_(oldUt)&&!isNaN_(newUt)&&c.close>newUt&&oldClose<=oldUt;
    const utSell=!isNaN_(oldUt)&&!isNaN_(newUt)&&c.close<newUt&&oldClose>=oldUt;
    const f=fast.update(c.close),s=slow.update(c.close),r=rsi.update(c.close);dmi.update(c,tr);
    const done=htf.push(c);if(done!==null){htfClose=done[3];htfEma.update(done[3]);}
    const nb=!isNaN_(atr)?newsBase.update(atr):NAN,rb=!isNaN_(atr)?regimeBase.update(atr):NAN;
    const n=p.breakoutLen;
    const prevHigh=highs.length>=n?Math.max(...highs.slice(-n)):NAN,prevLow=lows.length>=n?Math.min(...lows.slice(-n)):NAN;
    highs.push(c.high);lows.push(c.low);if(highs.length>4*n){highs.splice(0,2*n);lows.splice(0,2*n);}
    prev=c;
    feat.push({atr});
    // ---- decision (mirrors XauFusion._decide) ----
    let res=null;
    if(!(isNaN_(atr)||atr<=0)){
      const close=c.close,volOk=(p.minAtr===0||atr>=p.minAtr)&&(p.maxAtr===0||atr<=p.maxAtr);
      const gap=Math.abs(f-s)/atr,ratio=(!isNaN_(rb)&&rb>0)?atr/rb:NAN;
      const regimeOk=(!p.useStrongAdx||dmi.adx>=p.strongAdx)&&(!p.useEmaGap||gap>=p.emaGapAtr)&&(!p.useVolRegime||(p.regimeMin<=p.regimeMax&&p.regimeMin<=ratio&&ratio<=p.regimeMax));
      const hc=htfClose,he=htfEma.value;
      const longTrend=f>s&&close>f&&hc>he,shortTrend=f<s&&close<f&&hc<he;
      const longMom=(!p.useAdx||(dmi.adx>=p.minAdx&&dmi.diPlus>dmi.diMinus))&&(!p.useRsi||r>50);
      const shortMom=(!p.useAdx||(dmi.adx>=p.minAdx&&dmi.diMinus>dmi.diPlus))&&(!p.useRsi||r<50);
      const normalLong=utBuy&&longTrend&&longMom&&volOk&&regimeOk,normalShort=utSell&&shortTrend&&shortMom&&volOk&&regimeOk;
      let newsLong=false,newsShort=false;
      if(p.newsMode&&!isNaN_(nb)&&nb>0){
        const span=c.high-c.low,body=span>0?Math.abs(close-c.open)/span:0;
        const expansion=atr>=nb*p.newsAtrRatio&&span>=nb*p.newsBarRatio&&span<=nb*p.newsMaxBarRatio&&body>=p.newsMinBody;
        const ready=lastNews===null||k-lastNews>p.newsCooldown;
        newsLong=expansion&&ready&&close>c.open&&close>prevHigh&&longTrend&&longMom&&volOk&&regimeOk;
        newsShort=expansion&&ready&&close<c.open&&close<prevLow&&shortTrend&&shortMom&&volOk&&regimeOk;
      }
      if(normalLong||newsLong){const source=normalLong&&newsLong?"BOTH":normalLong?"TREND":"BREAKOUT";if(newsLong&&!normalLong)lastNews=k;
        res={side:1,source,stopMult:newsLong&&!normalLong?p.newsStopMult:p.stopMult};}
      else if(normalShort||newsShort){const source=normalShort&&newsShort?"BOTH":normalShort?"TREND":"BREAKOUT";if(newsShort&&!normalShort)lastNews=k;
        res={side:-1,source,stopMult:newsShort&&!normalShort?p.newsStopMult:p.stopMult};}
    }
    out.push(res);
  }
  out.atr=feat.map(x=>x.atr);return out;
}
// The paper trade plan for a signal on candle k (entry at that candle's close).
function fusionPlan(candles, signals, k, over={}) {
  const p={...FUSION_DEFAULTS,...over},s=signals[k];if(!s)return null;
  const atr=signals.atr[k],entry=candles[k].close;
  return {side:s.side,source:s.source,entry,stop:entry-s.side*atr*s.stopMult,tp1:entry+s.side*atr*p.tp1Mult,tp1Share:p.tp1Percent/100,
          trail:p.runnerAtr*atr,trailAtrLen:p.atrPeriod,trailMult:p.runnerAtr,breakevenAfterTp1:p.moveBe,atr,ts:candles[k].ts};
}

// ---- inlined from stepq.mjs ----
// Step Index Q v2 for the cloud worker: a line-by-line port of the Python engine's StepQ (quorum/agents/ported.py).
// Parity with Python is enforced by stepq.test.mjs against fixtures written by the engine.
// Advisory research only. Nothing here places an order.

const SQ_TINY = 1e-9;
const sqNaN = x => x !== x;
// Python's min()/max() keep the first argument unless a later one compares strictly better, so a NaN
// in the second slot never wins. Math.min/Math.max would return NaN there, so mimic Python exactly.
const pyMin = (a,b) => (b < a ? b : a);
const pyMax = (a,b) => (b > a ? b : a);

class WMA { constructor(n){this.n=n;this.buf=[];this.total=0;this.num=0;this.den=n*(n+1)/2;}
  update(x){ if(sqNaN(x))return NaN;
    if(this.buf.length<this.n){this.buf.push(x);this.total+=x;this.num+=x*this.buf.length;return this.buf.length===this.n?this.num/this.den:NaN;}
    const old=this.buf.shift();this.buf.push(x);this.num+=this.n*x-this.total;this.total+=x-old;return this.num/this.den;} }
class HMA { constructor(n){this.half=new WMA(Math.max(1,Math.trunc(n/2)));this.full=new WMA(n);this.smooth=new WMA(Math.max(1,Math.round(Math.sqrt(n))));}
  update(x){const a=this.half.update(x),b=this.full.update(x);return this.smooth.update(sqNaN(a)||sqNaN(b)?NaN:2*a-b);} }
class RollingWindow { constructor(n){this.n=n;this.hi=[];this.lo=[];}
  update(high,low){this.hi.push(high);this.lo.push(low);if(this.hi.length>this.n){this.hi.shift();this.lo.shift();}
    return this.hi.length===this.n?[Math.max(...this.hi),Math.min(...this.lo)]:[NaN,NaN];} }
class Pivots { constructor(left=3,right=3){this.left=left;this.right=right;this.highs=[];this.lows=[];this.support=NaN;this.resistance=NaN;}
  push(bar){this.highs.push(bar[1]);this.lows.push(bar[2]);
    const m=this.highs.length-1,w=this.left+this.right+1;if(m+1<w)return;
    const centre=m-this.right,lows=this.lows.slice(m-w+1,m+1),highs=this.highs.slice(m-w+1,m+1);
    if(this.lows[centre]===Math.min(...lows))this.support=this.lows[centre];
    if(this.highs[centre]===Math.max(...highs))this.resistance=this.highs[centre];
    if(this.highs.length>4*w){this.highs.splice(0,2*w);this.lows.splice(0,2*w);} } }

const STEPQ_DEFAULTS = Object.freeze({pressMin:15,pullbackAtr:0.55,maxExtAtr:0.75,roomR:1.25,adxMin:18,spanAtr:1.8,slopeMajor:0.025,
  minSpacing:6,newSwingAtr:0.9,tp1R:1.0,tp1Share:0.25,trailAtr:1.25,structBuf:0.15,minStructAtr:0.5,maxStructAtr:3.0,stopAtrFallback:1.5});
const UT_KEY = 1.0, REGIME_SLOPE = 0.08;

// Per-candle features. Every value uses only candles up to and including its own.
function features(candles) {
  const atrRma=new RMA(14),ema7=new EMA(7),ema18=new EMA(18),rsi7=new RSI(7),hmaFast=new HMA(21),hmaSlow=new HMA(55),dmi=new DMI(14);
  const win10=new RollingWindow(10),win5=new RollingWindow(5),m15=new Resampler(900),pivots=new Pivots(3,3);
  const f={atr:[],hullFast:[],hullSlow:[],fastSlope:[],slowSlope:[],regimeSlope:[],pressure:[],utBull:[],utBear:[],pullRange:[],roomRes:[],roomSup:[],adx:[],span10:[],structLo:[],structHi:[]};
  let prev=null,prevHa=NaN,ut=NaN;
  for(const c of candles){
    const tr=trueRange(c,prev),atrRaw=atrRma.update(tr),atr=sqNaN(atrRaw)?NaN:pyMax(atrRaw,SQ_TINY);
    const ha=(c.open+c.high+c.low+c.close)/4,prevUt=sqNaN(ut)?0:ut,loss=UT_KEY*tr;
    if(ha>prevUt&&prevHa>prevUt)ut=pyMax(prevUt,ha-loss);
    else if(ha<prevUt&&prevHa<prevUt)ut=pyMin(prevUt,ha+loss);
    else ut=ha>prevUt?ha-loss:ha+loss;
    prevHa=ha;
    const hf=hmaFast.update(c.close),hs=hmaSlow.update(c.close);
    f.hullFast.push(hf);f.hullSlow.push(hs);
    const k=f.hullFast.length-1,back=(s,n)=>k-n>=0?s[k-n]:NaN;
    f.atr.push(atr);
    f.fastSlope.push((hf-back(f.hullFast,1))/atr);
    f.slowSlope.push((hs-back(f.hullSlow,2))/atr);
    f.regimeSlope.push((hs-back(f.hullSlow,8))/pyMax(atr*8,SQ_TINY));
    const e7=ema7.update(c.close),e18=ema18.update(c.close),r7=rsi7.update(c.close);
    f.pressure.push(pyMax(-100,pyMin(100,55*(e7-e18)/atr+1.15*(r7-50))));
    f.utBull.push(ha>ut);f.utBear.push(ha<ut);
    const done=m15.push(c);if(done!==null)pivots.push(done);
    const res=pivots.resistance,sup=pivots.support;
    f.roomRes.push(sqNaN(res)||res<=c.close?999:(res-c.close)/pyMax(1.5*atr,SQ_TINY));
    f.roomSup.push(sqNaN(sup)||sup>=c.close?999:(c.close-sup)/pyMax(1.5*atr,SQ_TINY));
    dmi.update(c,tr);f.adx.push(dmi.adx);
    const [hi10,lo10]=win10.update(c.high,c.low);f.span10.push((hi10-lo10)/atr);
    const full5=win5.hi.length===5,priorHi=full5?Math.max(...win5.hi):NaN,priorLo=full5?Math.min(...win5.lo):NaN;
    f.pullRange.push((priorHi-priorLo)/atr);
    const [hi5,lo5]=win5.update(c.high,c.low);f.structHi.push(hi5);f.structLo.push(lo5);
    prev=c;
  }
  return f;
}

// Per-candle decisions: null, or {side, source}. `out.feat` carries the features the plan needs.
function stepQSignals(candles, over={}) {
  const p={...STEPQ_DEFAULTS,...over},f=features(candles),out=new Array(candles.length).fill(null);
  let lastBar=null,lastSide=0,lastPrice=null;
  for(let k=1;k<candles.length;k++){
    const c=candles[k],prev=candles[k-1],atr=f.atr[k],src=c.close;
    if(sqNaN(atr))continue;
    const hull=f.hullFast[k],hullPrev=f.hullFast[k-1];
    const majorBull=f.slowSlope[k]>p.slopeMajor,majorBear=f.slowSlope[k]<-p.slopeMajor;
    const strongBull=f.regimeSlope[k]>REGIME_SLOPE,strongBear=f.regimeSlope[k]<-REGIME_SLOPE;
    const rangeOk=f.adx[k]>=p.adxMin&&f.span10[k]>=p.spanAtr;
    const extOk=Math.abs(src-hull)/atr<=p.maxExtAtr;
    const spaced=lastBar===null||k-lastBar>=p.minSpacing;
    const far=lastPrice===null||Math.abs(src-lastPrice)>=p.newSwingAtr*atr;
    const newBuy=lastSide!==1||far,newSell=lastSide!==-1||far;
    const pullOk=f.pullRange[k]>=p.pullbackAtr;
    const candBuy=majorBull&&f.fastSlope[k]>0&&src>prev.high&&src>hull&&prev.low<=hullPrev&&pullOk&&f.pressure[k]>p.pressMin&&f.utBull[k];
    const candSell=majorBear&&f.fastSlope[k]<0&&src<prev.low&&src<hull&&prev.high>=hullPrev&&pullOk&&f.pressure[k]<-p.pressMin&&f.utBear[k];
    let side=0;
    if(rangeOk&&candBuy&&extOk&&f.roomRes[k]>=p.roomR&&spaced&&newBuy&&!strongBear)side=1;
    else if(rangeOk&&candSell&&extOk&&f.roomSup[k]>=p.roomR&&spaced&&newSell&&!strongBull)side=-1;
    if(side){out[k]={side,source:"step_q"};lastBar=k;lastSide=side;lastPrice=c.close;}
  }
  out.feat=f;return out;
}

// The paper trade plan for a signal on candle k (entry at that candle's close): structure stop, 25% off at 1R, ATR trail.
function stepQPlan(candles, signals, k, over={}) {
  const p={...STEPQ_DEFAULTS,...over},s=signals[k];if(!s)return null;
  const f=signals.feat,atr=f.atr[k],entry=candles[k].close,side=s.side;
  const edge=side>0?f.structLo[k]-p.structBuf*atr:f.structHi[k]+p.structBuf*atr;
  let dist=side*(entry-edge);
  if(!(p.minStructAtr*atr<=dist&&dist<=p.maxStructAtr*atr))dist=pyMax(p.stopAtrFallback*atr,SQ_TINY);
  return {side,source:s.source,entry,stop:entry-side*dist,tp1:entry+side*p.tp1R*dist,tp1Share:p.tp1Share,trail:p.trailAtr*atr,
          trailAtrLen:14,trailMult:p.trailAtr,breakevenAfterTp1:true,atr,ts:candles[k].ts};
}

// ---- inlined from us30.mjs ----
// The two US30 clock rules for the cloud worker: a port of the Python engine's WeeklyDip and AllDayLong
// (quorum/agents/scheduled.py). Times are on a fixed UTC+8 clock (Philippine time, no daylight saving).
// A candle counts as "now" when it closes. Parity with Python is enforced by us30.test.mjs against engine fixtures.
// Advisory research only. Nothing here places an order.

const US30_CLOCK = Object.freeze({tzOffsetHours:8,dayStartHour:7});
const off = h => Math.trunc(h*3600);
const localTs = (ts,h) => ts+off(h);
const weekdayOf = (ts,h) => (Math.floor(localTs(ts,h)/86400)+3)%7;          // Monday is 0
const minuteOfDay = (ts,h) => Math.floor((localTs(ts,h)%86400)/60);
const localMidnight = (ts,h) => Math.floor(localTs(ts,h)/86400)*86400-off(h);

// The usual gap between candles from the most recent ones; ties go to the gap seen first, like Python's Counter.
function inferTimeframe(candles,n=candles.length){
  if(n<2)return null;
  const tail=candles.slice(Math.max(0,n-31),n),counts=new Map();
  for(let i=1;i<tail.length;i++){const d=tail[i].ts-tail[i-1].ts;if(d>0)counts.set(d,(counts.get(d)||0)+1);}
  let best=null,top=0;for(const [d,c] of counts)if(c>top){best=d;top=c;}
  return best;
}

// Day slot of a timestamp on the rule clock (a trading day starts at dayStartHour) and the epoch at which a slot starts.
const daySlot=(ts,clock=US30_CLOCK)=>Math.floor((ts+off(clock.tzOffsetHours-clock.dayStartHour))/86400);
const daySlotStart=(slot,clock=US30_CLOCK)=>slot*86400-off(clock.tzOffsetHours-clock.dayStartHour);

// Daily closes of completed trading days. A day starts at dayStartHour on the rule clock; the current day is never included.
class DailyIndex {
  constructor(h,dayStart){this.offset=h;this.dayStart=dayStart;this.closes=[];this.day=null;this.lastClose=null;}
  dayOf(ts){return Math.floor((ts+off(this.offset-this.dayStart))/86400);}
  push(c){const d=this.dayOf(c.ts);
    if(this.day===null)this.day=d;
    else if(d!==this.day){this.closes.push(this.lastClose);this.day=d;}
    this.lastClose=c.close;}
  sma(days){if(this.closes.length<days)return null;const s=this.closes.slice(-days);return s.reduce((a,b)=>a+b,0)/days;}
}

const WEEKLY_DIP_DEFAULTS = Object.freeze({maDays:25,stopPct:0.05,entryWeekday:0,exitWeekday:2,startMinute:7*60+4,exitMinute:4*60+55});
const ALL_DAY_LONG_DEFAULTS = Object.freeze({stopPct:0.05,entryMinute:7*60+5,windowMinutes:5,exitMinute:5*60+50});

// Monday dip below the daily average: the first candle of the window that closes under it, once per week.
function weeklyDipSignals(candles,over={},clock=US30_CLOCK,seed=[]){
  return weeklyDipCore(candles,over,clock,{seed});
}
function weeklyDipCore(candles,over,clock,mode){
  const p={...WEEKLY_DIP_DEFAULTS,...over},h=clock.tzOffsetHours,dayStartMin=Math.trunc(clock.dayStartHour*60);
  const inWindow=now=>{const wd=weekdayOf(now,h),m=minuteOfDay(now,h);
    return (wd===p.entryWeekday&&m>=p.startMinute)||(wd===(p.entryWeekday+1)%7&&m<dayStartMin);};
  const daily=new DailyIndex(h,clock.dayStartHour),out=new Array(candles.length).fill(null);
  out.dailyCloses=0;
  let seeded=0;
  if(mode.seedClosesGiven){daily.closes=mode.closes;}
  else{
    // Earlier daily closes (from long broker history) fill only the days before the first stored candle; stored closes always win.
    const seed=mode.seed||[];
    if(seed.length&&candles.length){const first=daily.dayOf(candles[0].ts);daily.closes=seed.filter(s=>s.day<first&&Number.isFinite(s.close)).sort((a,b)=>a.day-b.day).map(s=>s.close);}
    seeded=daily.closes.length;
  }
  const skip=mode.skip||0;
  for(let k=0;k<candles.length;k++){
    if(k<skip)continue;                       // context-only candle: it feeds timeframe inference for later candles and may never emit a signal (its own window's averages are not known here)
    daily.push(candles[k]);
    const n=k+1,tf=inferTimeframe(candles,n);
    if(n<3||!tf)continue;
    const last=candles[k],now=last.ts+tf;
    if(!inWindow(now))continue;
    const ma=daily.sma(p.maDays);
    if(ma===null||last.close>=ma)continue;
    let again=false;
    for(let j=k-1;j>=0;j--){if(!inWindow(candles[j].ts+tf))break;if(candles[j].close<ma){again=true;break;}}
    if(again)continue;
    const ahead=((p.exitWeekday-weekdayOf(now,h))%7+7)%7;
    let exitTs=localMidnight(now,h)+ahead*86400+p.exitMinute*60;if(exitTs<=now)exitTs+=7*86400;
    out[k]={side:1,source:daily.closes.length-seeded<p.maDays?"weekly_dip_seeded":"weekly_dip",ma,exitTs,now};
  }
  out.dailyCloses=daily.closes.length;
  return out;
}

// True when a candle closing at `now` falls inside the weekly-dip entry window (the same test the signal loop uses).
function inDipWindow(now,over={},clock=US30_CLOCK){
  const p={...WEEKLY_DIP_DEFAULTS,...over},h=clock.tzOffsetHours,wd=weekdayOf(now,h),m=minuteOfDay(now,h),dayStartMin=Math.trunc(clock.dayStartHour*60);
  return (wd===p.entryWeekday&&m>=p.startMinute)||(wd===(p.entryWeekday+1)%7&&m<dayStartMin);
}

// Start (epoch) of the weekly-dip entry window that contains `now`: the entry weekday at startMinute, or the previous day's when `now` is already past midnight on the rule clock.
function dipWindowStart(now,over={},clock=US30_CLOCK){
  const p={...WEEKLY_DIP_DEFAULTS,...over},h=clock.tzOffsetHours,wd=weekdayOf(now,h);
  const back=wd===p.entryWeekday?0:((wd-p.entryWeekday)%7+7)%7;
  return localMidnight(now,h)-back*86400+p.startMinute*60;
}

// The weekly-dip signals computed from the current window only, with the completed daily closes supplied by the caller.
// Identical to weeklyDipSignals by construction: the signal loop is the same code path (shared body), `closes` are the completed daily closes of the days
// before the first fed candle, and the first `skip` candles are context only (they feed timeframe inference and nothing else). The caller guarantees at
// least maDays closes, so the source label is always "weekly_dip", exactly as the full-window run labels a window with >= maDays stored days.
function weeklyDipSignalsWindow(candles,closes,skip,over={},clock=US30_CLOCK){
  return weeklyDipCore(candles,over,clock,{closes:closes.slice(),skip,seeded:0,seedClosesGiven:true});
}

// Buy at the first candle that closes in the daily 7:05 to 7:10 window, hold to 5:50 the next morning.
function allDayLongSignals(candles,over={},clock=US30_CLOCK){
  const p={...ALL_DAY_LONG_DEFAULTS,...over},h=clock.tzOffsetHours,out=new Array(candles.length).fill(null);
  for(let k=1;k<candles.length;k++){
    const n=k+1,tf=inferTimeframe(candles,n);
    if(!tf)continue;
    const now=candles[k].ts+tf,m=minuteOfDay(now,h);
    if(!(p.entryMinute<=m&&m<=p.entryMinute+p.windowMinutes))continue;
    const prev=candles[k-1].ts+tf;
    if(localMidnight(prev,h)===localMidnight(now,h)&&minuteOfDay(prev,h)>=p.entryMinute)continue;
    let exitTs=localMidnight(now,h)+p.exitMinute*60;if(exitTs<=now)exitTs+=86400;
    out[k]={side:1,source:"all_day_long",exitTs,now};
  }
  return out;
}

// Long-only plans: stop a fixed percentage below the entry, no take-profit, timed exit.
function clockPlan(candles,signals,k,stopPct){
  const s=signals[k];if(!s)return null;
  const entry=candles[k].close;
  return {side:1,source:s.source,entry,stop:entry*(1-stopPct),tp1:null,tp1Share:null,trailMult:null,atr:null,exitTs:s.exitTs,ts:s.now};
}
const weeklyDipPlan=(c,s,k,over={})=>clockPlan(c,s,k,{...WEEKLY_DIP_DEFAULTS,...over}.stopPct);
const allDayLongPlan=(c,s,k,over={})=>clockPlan(c,s,k,{...ALL_DAY_LONG_DEFAULTS,...over}.stopPct);

// ---- inlined from rule-runner.mjs ----
// Runs the real rules on the candles the worker has already stored. Reads only; writes signal evidence.

const PH=US30_CLOCK.tzOffsetHours;
// Monday 07:04 Philippine time until the next trading day starts (Tuesday 07:00): the weekly dip's entry window.
const dipWindow=now=>{const wd=weekdayOf(now,PH),m=minuteOfDay(now,PH);return (wd===0&&m>=7*60+4)||(wd===1&&m<7*60);};
// DE30 follows the German open: Monday 15:04 Philippine time until the next trading day starts (Tuesday 07:00).
const dipWindowDE=now=>{const wd=weekdayOf(now,PH),m=minuteOfDay(now,PH);return (wd===0&&m>=15*60+4)||(wd===1&&m<7*60);};
// The all-day-long candle closes 07:05 to 07:10; stay awake until noon so a slow collector still gets recorded.
const dayWindow=now=>{const m=minuteOfDay(now,PH);return m>=7*60&&m<12*60;};

// gate(now): only evaluate while the rule can fire, so quiet hours cost no reads. warming(result): not enough history yet.
const RULES = Object.freeze([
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

async function evaluateRules(db,now,rules=RULES){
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

function ruleSpecs(rules=RULES){return rules.map(r=>({engine:"rule_runner",spec:{rule:r.rule},symbol:r.symbol,provider:(r.sources||["ANY"]).join("+"),timeframe:r.tf}));}

// ---- inlined from news-core.mjs ----
const NewsCore=(()=>{
// Economic calendar collector core (no imports, so the Worker can inline it): release time, consensus (forecast) and official actual, stored in the Quorum D1 database.
// Runs on GitHub Actions. Read-only public data, no accounts. Needs CF_ACCOUNT_ID, CF_D1_DATABASE_ID, CF_API_TOKEN.
// Consensus and release time come from the public weekly calendar feed (it publishes no actuals).
// Actuals come from the US Bureau of Labor Statistics public API for the releases that move gold and US30 most.
// Federal Funds Rate, PCE, jobless claims and JOLTS come from the public FRED CSV download.
// Other releases keep a NULL actual: unsourced is stored as unsourced, never guessed.

const FEEDS=["https://nfs.faireconomy.media/ff_calendar_thisweek.json","https://nfs.faireconomy.media/ff_calendar_nextweek.json"];
const BLS_URL="https://api.bls.gov/publicAPI/v1/timeseries/data/";
const DEFAULT_WORKER="github-news-collector";

// title in the calendar feed -> how to compute the number from BLS series
const BLS_MAP={
  "Non-Farm Employment Change":{series:"CES0000000001",kind:"level_change",unit:"K"},
  "Unemployment Rate":{series:"LNS14000000",kind:"rate",unit:"%"},
  "Average Hourly Earnings m/m":{series:"CES0500000003",kind:"mm",unit:"%"},
  "CPI m/m":{series:"CUSR0000SA0",kind:"mm",unit:"%"},
  "CPI y/y":{series:"CUUR0000SA0",kind:"yy",unit:"%"},
  "Core CPI m/m":{series:"CUSR0000SA0L1E",kind:"mm",unit:"%"},
  "Core CPI y/y":{series:"CUUR0000SA0L1E",kind:"yy",unit:"%"},
};

function parseNum(text){
  const m=String(text??"").trim().match(/^(-?\d+(?:\.\d+)?)\s*([KMBT%]?)$/i);
  return m?{num:Number(m[1]),unit:m[2].toUpperCase()}:{num:null,unit:null};
}

function normalizeEvent(item){
  const title=String(item?.title??"").trim(),country=String(item?.country??"").trim().toUpperCase();
  const release=Math.floor(Date.parse(item?.date)/1000);
  if(!title||!/^[A-Z]{2,4}$/.test(country)||!Number.isFinite(release)||release<=0)return null;
  const impact=String(item?.impact??"");
  if(!["High","Medium","Low"].includes(impact))return null;
  if(impact==="Low"&&country!=="USD")return null; // keep the table small: all medium/high, low only for USD
  const f=parseNum(item.forecast),p=parseNum(item.previous);
  const forecast=String(item.forecast??"").trim()||null,previous=String(item.previous??"").trim()||null;
  return {key:`${country}|${title}|${release}`,country,title,impact,release,unit:f.unit??p.unit??null,
    forecast,forecastNum:f.num,previous,previousNum:p.num};
}

const COLS="(event_key,country,title,impact,release_at,unit,forecast_text,forecast_num,forecast_first_text,previous_text,previous_num,first_seen_at,last_seen_at)";
async function storeEvents(query,events,now){
  // Forecast and previous are frozen once the release time has passed (the feed rewrites them afterwards).
  const upsert=` ON CONFLICT(event_key) DO UPDATE SET impact=excluded.impact,last_seen_at=excluded.last_seen_at,
    forecast_text=CASE WHEN excluded.last_seen_at<quorum_news_events.release_at THEN excluded.forecast_text ELSE quorum_news_events.forecast_text END,
    forecast_num=CASE WHEN excluded.last_seen_at<quorum_news_events.release_at THEN excluded.forecast_num ELSE quorum_news_events.forecast_num END,
    previous_text=CASE WHEN excluded.last_seen_at<quorum_news_events.release_at THEN excluded.previous_text ELSE quorum_news_events.previous_text END,
    previous_num=CASE WHEN excluded.last_seen_at<quorum_news_events.release_at THEN excluded.previous_num ELSE quorum_news_events.previous_num END`;
  for(let i=0;i<events.length;i+=7){ // D1 allows 100 bound parameters per statement
    const chunk=events.slice(i,i+7);
    await query(`INSERT INTO quorum_news_events${COLS} VALUES ${chunk.map(()=>"(?,?,?,?,?,?,?,?,?,?,?,?,?)").join(",")}${upsert}`,
      chunk.flatMap(e=>[e.key,e.country,e.title,e.impact,e.release,e.unit,e.forecast,e.forecastNum,e.forecast,e.previous,e.previousNum,now,now]));
  }
}

async function fetchFeeds(fetcher=globalThis.fetch){
  const events=[],errors=[];
  for(const url of FEEDS){
    try{
      const r=await fetcher(url,{headers:{"User-Agent":"quorum-research-collector (read-only public data)","Accept":"application/json"}});
      if(r.status===404&&url.includes("nextweek"))continue; // next week is not always published
      if(!r.ok){errors.push("HTTP_"+r.status);continue;}
      const body=await r.json();
      if(!Array.isArray(body)){errors.push("BAD_SHAPE");continue;}
      for(const item of body){const e=normalizeEvent(item);if(e)events.push(e);}
    }catch{errors.push("FETCH_FAILED");}
  }
  return {events,errors};
}

function seriesMap(series){
  const m=new Map();
  for(const d of series?.data??[]){
    const v=Number(d.value);
    if(/^M(0[1-9]|1[0-2])$/.test(d.period)&&Number.isFinite(v))m.set(`${d.year}-${d.period}`,v);
  }
  return m;
}
const prevMonth=(y,m)=>m===1?[y-1,12]:[y,m-1];
const key=(y,m)=>`${y}-M${String(m).padStart(2,"0")}`;
const round1=x=>Math.round(x*10)/10;

// The release at epoch reports the month before it. Returns null when BLS has not published that month yet.
function computeActual(rule,seriesData,release){
  const d=new Date(release*1000),[ry,rm]=prevMonth(d.getUTCFullYear(),d.getUTCMonth()+1);
  const data=seriesMap(seriesData),cur=data.get(key(ry,rm));
  if(cur===undefined)return null;
  const [py,pm]=prevMonth(ry,rm);
  let num;
  if(rule.kind==="rate")num=cur;
  else if(rule.kind==="level_change"){const p=data.get(key(py,pm));if(p===undefined)return null;num=Math.round(cur-p);}
  else if(rule.kind==="mm"){const p=data.get(key(py,pm));if(!p)return null;num=round1((cur/p-1)*100);}
  else if(rule.kind==="yy"){const p=data.get(key(ry-1,rm));if(!p)return null;num=round1((cur/p-1)*100);}
  else return null;
  return {num,text:`${num}${rule.unit}`};
}

async function fetchBls(seriesIds,year,fetcher=globalThis.fetch){
  const r=await fetcher(BLS_URL,{method:"POST",headers:{"Content-Type":"application/json"},
    body:JSON.stringify({seriesid:seriesIds,startyear:String(year-2),endyear:String(year)})});
  if(!r.ok)throw Error("BLS_HTTP_"+r.status);
  const body=await r.json();
  if(body?.status!=="REQUEST_SUCCEEDED"||!Array.isArray(body?.Results?.series))throw Error("BLS_BAD_RESPONSE");
  return Object.fromEntries(body.Results.series.map(s=>[s.seriesID,s]));
}

async function fillActuals(query,now,fetcher){
  const pending=(await query(
    "SELECT event_key,title,release_at FROM quorum_news_events WHERE country='USD' AND actual_text IS NULL AND release_at<=? AND release_at>=?",
    [now,now-4*86400])).filter(e=>BLS_MAP[e.title]&&(now-e.release_at<10800||(new Date(now*1000).getUTCHours()===23&&now%3600<900))); // BLS v1 allows 25 calls a day: poll 3 hours after a release, then once a day
  if(!pending.length)return {filled:0,checked:0};
  const ids=[...new Set(pending.map(e=>BLS_MAP[e.title].series))];
  const data=await fetchBls(ids,new Date(now*1000).getUTCFullYear(),fetcher);
  let filled=0;
  for(const e of pending){
    const rule=BLS_MAP[e.title],a=computeActual(rule,data[rule.series],e.release_at);
    if(!a)continue;
    await query("UPDATE quorum_news_events SET actual_text=?,actual_num=?,actual_source='BLS',actual_observed_at=? WHERE event_key=? AND actual_text IS NULL",[a.text,a.num,now,e.event_key]);
    filled++;
  }
  return {filled,checked:pending.length};
}

// Actuals for releases BLS does not publish, from the public FRED CSV download (no key, no account).
const FRED_MAP={
  "Federal Funds Rate":{series:"DFEDTARU",kind:"rate_next_day",unit:"%"},
  "Core PCE Price Index m/m":{series:"PCEPILFE",kind:"mm",unit:"%"},
  "PCE Price Index m/m":{series:"PCEPI",kind:"mm",unit:"%"},
  "Unemployment Claims":{series:"ICSA",kind:"weekly_k",unit:"K"},
  "JOLTS Job Openings":{series:"JTSJOL",kind:"jolts_m",unit:"M"},
};
const FRED_URL="https://fred.stlouisfed.org/graph/fredgraph.csv";

function parseFredCsv(text){
  const m=new Map();
  for(const line of String(text??"").split(/\r?\n/).slice(1)){
    const [d,v]=line.split(",");const n=Number(v);
    if(/^\d{4}-\d{2}-\d{2}$/.test(d??"")&&v!==""&&v!=="."&&Number.isFinite(n))m.set(d,n);
  }
  return m;
}
const ymd=t=>new Date(t*1000).toISOString().slice(0,10);
const monthKey=(y,m)=>{while(m<1){m+=12;y--;}return `${y}-${String(m).padStart(2,"0")}-01`;};

// Returns null until FRED has published the observation the release reports.
function computeFredActual(rule,obs,release){
  const d=new Date(release*1000),y=d.getUTCFullYear(),mo=d.getUTCMonth()+1;
  if(rule.kind==="rate_next_day"){const v=obs.get(ymd(release+86400));return v===undefined?null:{num:v,text:`${v.toFixed(2)}%`};}
  if(rule.kind==="weekly_k"){const v=obs.get(ymd(release-5*86400));return v===undefined?null:{num:Math.round(v/1000),text:`${Math.round(v/1000)}K`};}
  if(rule.kind==="jolts_m"){const v=obs.get(monthKey(y,mo-2));return v===undefined?null:{num:Math.round(v/10)/100,text:`${(v/1000).toFixed(2)}M`};}
  if(rule.kind==="mm"){
    const cur=obs.get(monthKey(y,mo-1)),prev=obs.get(monthKey(y,mo-2));
    if(cur===undefined||!prev)return null;
    const num=Math.round((cur/prev-1)*1000)/10;return {num,text:`${num}%`};
  }
  return null;
}

async function fetchFred(seriesId,sinceDate,fetcher=globalThis.fetch){
  const r=await fetcher(`${FRED_URL}?id=${encodeURIComponent(seriesId)}&cosd=${sinceDate}`,{headers:{"User-Agent":"quorum-research-collector (read-only public data)"}});
  if(!r.ok)throw Error("FRED_HTTP_"+r.status);
  return parseFredCsv(await r.text());
}

// Polled in the first cycle of each hour: FRED publishes some hours after the release.
async function fillFredActuals(query,now,fetcher){
  if(now%3600>=900)return {filled:0,checked:0};
  const pending=(await query(
    "SELECT event_key,title,release_at FROM quorum_news_events WHERE country='USD' AND actual_text IS NULL AND release_at<=? AND release_at>=?",
    [now-600,now-3*86400])).filter(e=>FRED_MAP[e.title]);
  if(!pending.length)return {filled:0,checked:0};
  const since=ymd(now-120*86400),cache={};
  let filled=0;
  for(const e of pending){
    const rule=FRED_MAP[e.title];
    cache[rule.series]??=await fetchFred(rule.series,since,fetcher);
    const a=computeFredActual(rule,cache[rule.series],e.release_at);
    if(!a)continue;
    await query("UPDATE quorum_news_events SET actual_text=?,actual_num=?,actual_source='FRED',actual_observed_at=? WHERE event_key=? AND actual_text IS NULL",[a.text,a.num,now,e.event_key]);
    filled++;
  }
  return {filled,checked:pending.length};
}

async function run({query,now=Math.floor(Date.now()/1000),fetcher=globalThis.fetch,workerId=DEFAULT_WORKER}){
  const beat=status=>query("INSERT INTO quorum_workers(worker_id,worker_type,status,heartbeat_at) VALUES (?,?,?,?) ON CONFLICT(worker_id) DO UPDATE SET status=excluded.status,heartbeat_at=excluded.heartbeat_at",[workerId,"collector",status,now]);
  const {events,errors}=await fetchFeeds(fetcher);
  if(events.length){
    try{await storeEvents(query,events,now);}
    catch(e){
      // Record the failure with a safe status and diagnostics instead of an unexplained crash. Heartbeat may itself fail (same D1 outage).
      const code=String(e?.message??"").replace(/[^A-Za-z0-9_]/g,"").slice(0,48)||"STORE_FAILED";
      try{await beat("FAILED_"+code);}catch{}
      return {ok:false,status:"FAILED_"+code,events:events.length,actuals:{filled:0,checked:0},errors,detail:e?.detail??null,d1Status:e?.status??null,d1Code:e?.code??null};
    }
  }
  let actuals={filled:0,checked:0},actualError=null;
  const clean=e=>String(e?.message??"").replace(/[^A-Za-z0-9_]/g,"").slice(0,48)||"ACTUALS_FAILED";
  try{actuals=await fillActuals(query,now,fetcher);}catch(e){actualError=clean(e);}
  try{const f=await fillFredActuals(query,now,fetcher);actuals={filled:actuals.filled+f.filled,checked:actuals.checked+f.checked};}
  catch(e){actualError??=clean(e);}
  const status=!events.length?"FAILED_"+(errors[0]??"NO_EVENTS"):actualError?"PARTIAL_"+actualError:errors.length?"PARTIAL_"+errors[0]:"ONLINE";
  await beat(status);
  return {ok:events.length>0,status,events:events.length,actuals,errors};
}

return {run};
})();
const runNews=NewsCore.run;
// ---- inlined from advisory.mjs ----
const AdvisoryCore=(()=>{
// Advisory view and rule-based explainer. No imports, so the Worker can inline it (see build-single.mjs).
// Everything shown is built from stored evidence (quorum_advisory_evidence), market profiles, live rule state and the news table.
// The explainer restates stored findings and their caveats; it is not a language model and it cannot create new evidence.
// Advisory research only. Nothing here places an order or changes a rule.

const MARKETS=[
  {symbol:"STEP_INDEX",label:"Step Index",stance:"NO_EDGE",headline:"A synthetic random walk: no directional rule can be expected to beat its costs. Quorum does not suggest trading it for profit; use a demo only to practise execution."},
  {symbol:"XAUUSD",label:"XAUUSD (gold)",stance:"NO_EDGE",headline:"No scalping, news-reaction or multi-hour rule survives costs. One overnight pattern is worth a forward demo test. Volatility and session timing are the useful knowledge."},
  {symbol:"US30",label:"US30",stance:"ONE_CANDIDATE",headline:"One candidate: your Monday dip rule, under live paper test. The all-day-long rule has no evidence."},
  {symbol:"BTCUSD",label:"BTCUSD (Bitcoin)",stance:"NO_EDGE",headline:"Newly added as the 24/7 market. Your Zone Break rule shows nothing; Quorum is collecting and researching it and reports after a week."},
];
const parse=s=>{try{return s?JSON.parse(s):null}catch{return null}};
const median=a=>{const s=a.filter(Number.isFinite).sort((x,y)=>x-y);return s.length?s[Math.floor(s.length/2)]:null};
const r1=x=>Number.isFinite(x)?Math.round(x*10)/10:null;

// ---- Live conditions: recomputed every hour from the stored closed candles ----
const LIVE_STREAMS=[["STEP_INDEX","DERIV_PUBLIC",300],["XAUUSD","BIQUOTE_AGGREGATE",900],["XAUUSD","BIQUOTE_AGGREGATE",300],["US30","BIQUOTE_AGGREGATE",300],["BTCUSD","BIQUOTE_AGGREGATE",300]];
const bps=r=>r.close>0?(r.high-r.low)/r.close*1e4:null;
// rows: closed candles in time order. baseline: typical bar range in bps over the long history, when the timeframe matches.
function computeLive(rows,now,tf,baseline=null){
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
async function refreshLive(db,now){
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
function nextMondayDipEntry(now){
  const d=new Date(now*1000);let t=Date.UTC(d.getUTCFullYear(),d.getUTCMonth(),d.getUTCDate(),23,4,0)/1000;
  while(new Date(t*1000).getUTCDay()!==0||t<=now)t+=86400;
  return t;
}

function buildSuggestions(ctx){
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
function explain(s,ev){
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

async function advisoryData(db,now){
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
const NAMED={XAUUSD:/gold|xau/i,US30:/us30|dow\b|monday|all.?day/i,STEP_INDEX:/step|synthetic/i,BTCUSD:/btc|bitcoin|crypto/i};
function answerQuestion(question,market,evidence){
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

const ADVISORY_PAGE='<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Quorum AI | Market advisory</title><style>'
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

return {advisoryData,answerQuestion,ADVISORY_PAGE,refreshLive};
})();
const {advisoryData,answerQuestion,ADVISORY_PAGE,refreshLive}=AdvisoryCore;
// ---- inlined from strategies.mjs ----
// Strategy library: every strategy Quorum has researched, per market, with its verdict, plain-language rules and how to
// test it on a demo account. No imports (the Worker inlines it). Advisory research only; nothing here places an order.
// Times are Philippine time (UTC+8), the clock the rules were written in.

const PINE_DIP=`//@version=5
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

const PINE_ALLDAY=`//@version=5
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
const PINE={us30_weekly_dip:{file:"quorum-us30-monday-dip.pine",text:PINE_DIP},us30_all_day_long:{file:"quorum-us30-all-day-long.pine",text:PINE_ALLDAY}};

const DEMO_STEPS=(sym,extra)=>[
  `Open a demo account on Exness and find the symbol (usually "${sym}"). Use the smallest lot your broker allows (shown in the symbol specification) while testing.`,
  ...extra,
  "Keep a note of every trade: time, entry, stop, exit. Compare after at least 10 trades with what Quorum recorded.",
];

// status: CANDIDATE (worth a live paper test), NO_EDGE (tested, not recommended), WATCH (researched, too little data)
const STRATEGIES=[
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

function strategyPine(id){return Object.hasOwn(PINE,id)?PINE[id]:null;}

// ---- inlined from home.mjs ----
// Home dashboard: what Quorum has, per market, and where to find the researched strategies. No imports (the Worker inlines it).
// Built from stored evidence only. Advisory research and paper trading only; nothing here places an order.

const MARKETS=[["US30","US30","BIQUOTE_AGGREGATE",300],["XAUUSD","XAUUSD (gold)","BIQUOTE_AGGREGATE",300],["BTCUSD","BTCUSD (Bitcoin)","BIQUOTE_AGGREGATE",300],["STEP_INDEX","Step Index","DERIV_PUBLIC",300]];
const pick=(o,k)=>o?.[k]??null;

// strategies: the library; advisory: result of advisoryData (suggestions, live conditions, news, evidence).
async function homeData(db,now,strategies,advisory,budget=null){
  const q=async(sql,...p)=>{try{return (await db.prepare(sql).bind(...p).all()).results??[];}catch{return [];}};
  const markets=[];
  for(const [symbol,label,provider,tf] of MARKETS){
    const s=(await q("SELECT (SELECT MIN(epoch) FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=?) AS first,(SELECT MAX(epoch) FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=?) AS last",symbol,provider,tf,symbol,provider,tf))[0]??{};
    const px=(await q("SELECT close FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=? ORDER BY epoch DESC LIMIT 1",symbol,provider,tf))[0];
    const adv=(advisory?.markets??[]).find(m=>m.symbol===symbol);
    const live=(adv?.live??[]).find(l=>l.timeframe_seconds===tf&&l.status==="OK")??(adv?.live??[]).find(l=>l.status==="OK")??null;
    const lib=strategies.filter(x=>x.market===symbol);
    markets.push({symbol,label,provider,timeframe_seconds:tf,bars:s.last&&s.first?Math.round((s.last-s.first)/tf)+1:0,last_epoch:s.last??null,price:px?.close??null,
      fresh:s.last?now-s.last<1500:false,stance:adv?.stance??null,headline:adv?.headline??null,live,
      researched:lib.length,candidates:lib.filter(x=>x.status==="CANDIDATE").length,watch:lib.filter(x=>x.status==="WATCH").length,noEdge:lib.filter(x=>x.status==="NO_EDGE").length});
  }
  const ruleState=await q("SELECT rule,status,bars,last_epoch,last_signal_epoch FROM quorum_rule_state");
  const signals=await q("SELECT rule,epoch,side,entry,stop,exit_epoch FROM quorum_rule_signals ORDER BY epoch DESC LIMIT 40");
  const evById=Object.fromEntries((advisory?.evidence??[]).map(e=>[e.id,e]));
  const lib=strategies.map(s=>({id:s.id,market:s.market,name:s.name,status:s.status,verdict:s.verdict,rules:s.rules,demo:s.demo,caveats:s.caveats,
    pine:s.pine?`/api/strategy/${s.pine}.pine`:null,
    evidence:s.evidence.map(id=>evById[id]).filter(Boolean).map(e=>({id:e.id,title:e.title,verdict:e.verdict,summary:e.summary})),
    live:s.ruleId?{classification:"OBSERVATIONAL_UNQUALIFIED",state:ruleState.find(r=>r.rule===s.ruleId)??null,lastSignal:signals.find(x=>x.rule===s.ruleId)??null,signals:signals.filter(x=>x.rule===s.ruleId).length}:null}));
  const workers=(await q("SELECT worker_id,status,heartbeat_at FROM quorum_workers ORDER BY heartbeat_at DESC LIMIT 30")).map(w=>{const age=now-w.heartbeat_at;return {id:w.worker_id,status:w.status,age,group:age<2700?"active":age<21600?"idle":"retired"};});
  const events=(await q("SELECT event_type,component,severity,created_at FROM quorum_system_events WHERE created_at>? ORDER BY created_at DESC LIMIT 200",now-86400));
  const evCounts={};for(const e of events)evCounts[e.event_type]=(evCounts[e.event_type]||0)+1;
  const warn=events.filter(e=>e.severity==="WARNING"||e.severity==="ERROR").length;
  const d=new Date(now*1000),daysToSun=(7-d.getUTCDay())%7;
  let nextDip=Date.UTC(d.getUTCFullYear(),d.getUTCMonth(),d.getUTCDate()+daysToSun,23,4)/1000;if(nextDip<=now)nextDip+=7*86400;
  return {asOf:now,markets,strategies:lib,workers,budget,health:{warnings24h:warn,eventTypes:evCounts,workersOnline:workers.filter(w=>w.group==="active").length,workersIdle:workers.filter(w=>w.group==="idle").length,workersRetired:workers.filter(w=>w.group==="retired").length,workers:workers.length},
    next:{mondayDipEntry:nextDip,upcoming:advisory?.news?.upcoming??[],news:{total:advisory?.news?.total??0,withActual:advisory?.news?.withActual??0}},
    note:"Research and paper trading only. Strategies here are research evidence, not trade instructions."};
}

// The page script is a real function so it can be tested; it is serialised into the page.
function pageMain(){
  const $=id=>document.getElementById(id);
  function el(tag,text,cls){const e=document.createElement(tag);if(text!==undefined&&text!==null)e.textContent=String(text);if(cls)e.className=cls;return e;}
  const clean=s=>String(s??"—").replace(/_/g," ");
  const when=e=>e?new Date(e*1000).toLocaleString("en-PH",{timeZone:"Asia/Manila",weekday:"short",month:"short",day:"numeric",hour:"2-digit",minute:"2-digit",hour12:false}):"—";
  const ago=s=>s<90?Math.round(s)+"s ago":s<5400?Math.round(s/60)+" min ago":Math.round(s/3600)+" h ago";
  const STATUS={CANDIDATE:["Candidate","cand"],NO_EDGE:["Tested: no edge","none"],WATCH:["To watch","watch"]};
  const MKT={STEP_INDEX:"Step Index",XAUUSD:"XAUUSD (gold)",US30:"US30",BTCUSD:"BTCUSD (Bitcoin)"};
  let DATA=null,cur="US30";
  function badge(st){const b=STATUS[st]||[st,"watch"];return el("span",b[0],"badge "+b[1]);}
  function row(k,v){const r=el("div",undefined,"row");r.append(el("span",k,"muted"),el("strong",v));return r;}
  function copy(text,btn){const done=()=>{btn.textContent="Copied";setTimeout(()=>{btn.textContent=btn.dataset.label},1500)};
    try{navigator.clipboard.writeText(text).then(done,()=>{btn.textContent="Select the text and copy"})}catch(e){btn.textContent="Select the text and copy"}}
  function matrix(){
    const s=el("section",undefined,"panel");s.append(el("h2","Has Quorum researched a strategy for this pair?"));
    const t=el("table"),hd=el("tr");["Pair","Strategies researched","Result","Ready to test on a demo?",""].forEach(h=>hd.append(el("th",h)));t.append(hd);
    DATA.markets.forEach(m=>{const r=el("tr");
      const res=m.candidates?m.candidates+" candidate"+(m.candidates>1?"s":"")+(m.watch?", "+m.watch+" to watch":"")+", "+m.noEdge+" with no edge":m.watch?"No proven edge. "+m.watch+" idea"+(m.watch>1?"s":"")+" to watch, "+m.noEdge+" with no edge":m.researched?"None found: all "+m.noEdge+" tested show no edge":"Nothing researched yet";
      const strategies=DATA.strategies.filter(x=>x.market===m.symbol),ready=strategies.filter(x=>x.pine&&x.status==="CANDIDATE").length;
      const demo=ready?"Yes: script and steps on the card":strategies.some(x=>x.status==="WATCH")?"Manual forward test only: steps on the card":strategies.some(x=>x.pine)?"Only for curiosity (no edge)":"Nothing to run: no rule worth testing";
      const go=el("button","Open "+m.label,"link");go.addEventListener("click",()=>show(m.symbol));
      const td=el("td");td.append(go);
      [m.label,String(m.researched),res,demo].forEach(v=>r.append(el("td",v)));r.append(td);t.append(r)});
    s.append(t);return s;}
  function marketCards(){
    const w=el("div",undefined,"cards");
    DATA.markets.forEach(m=>{const c=el("article",undefined,"card"+(cur===m.symbol?" sel":""));
      c.append(el("div",m.label,"eyebrow"),el("div",m.price==null?"—":m.price.toLocaleString("en-US",{maximumFractionDigits:3}),"value"));
      const l=m.live;
      c.append(el("div",l?clean(l.regime)+" volatility · "+(l.range_ratio_24h==null?"—":l.range_ratio_24h+"x normal")+" · 24h "+(l.change_24h_pct==null?"—":l.change_24h_pct+"%"):"Live conditions not computed yet","muted"));
      c.append(el("div",(m.fresh?"Data live":"Data stale")+" · "+m.bars+" bars stored"+(m.last_epoch?" · last "+when(m.last_epoch):""),m.fresh?"good":"warn"));
      const b=el("button",m.candidates?m.candidates+" candidate strategy":m.watch?m.watch+" idea"+(m.watch>1?"s":"")+" to watch":"No strategy with an edge","link");b.addEventListener("click",()=>show(m.symbol));c.append(b);w.append(c)});
    return w;}
  function strategyCard(s){
    const d=el("details",undefined,"strat"),sm=el("summary");
    sm.append(badge(s.status),el("strong"," "+s.name));d.append(sm);
    d.append(el("p",s.verdict));
    const r=s.rules;d.append(el("h3","Rules in plain words"));
    [["Enter",r.entry],["Stop",r.stop],["Exit",r.exit],["Size",r.size],["Clock",r.clock]].forEach(([k,v])=>d.append(row(k,v)));
    const plain=["Strategy: "+MKT[s.market]+" · "+s.name,"Enter: "+r.entry,"Stop: "+r.stop,"Exit: "+r.exit,"Size: "+r.size,"Clock: "+r.clock].join("\n");
    const bar=el("div",undefined,"actions"),cb=el("button","Copy the rules");cb.dataset.label="Copy the rules";cb.addEventListener("click",()=>copy(plain,cb));bar.append(cb);
    if(s.pine){const a=el("a","Download TradingView script");a.setAttribute("href",s.pine);a.setAttribute("download","");bar.append(a);
      const pb=el("button","Copy the script");pb.dataset.label="Copy the script";pb.addEventListener("click",async()=>{try{const x=await fetch(s.pine);copy(await x.text(),pb)}catch(e){pb.textContent="Download it instead"}});bar.append(pb);}
    d.append(bar);
    if(s.pine)d.append(el("p","The script was written from the rule definition and has not been compiled by Quorum. Paste it into TradingView's Pine Editor; if it shows an error, tell Quorum and it will be fixed.","muted"));
    d.append(el("h3","How to test it on a demo account"));const ol=el("ol");s.demo.forEach(x=>ol.append(el("li",x)));d.append(ol);
    d.append(el("h3","What Quorum is seeing now"));
    if(s.live){const st=s.live.state;d.append(row("Live state",st?clean(st.status)+" · "+st.bars+" bars · checked "+when(st.last_epoch):"Not evaluated yet"),row("Last signal",s.live.lastSignal?when(s.live.lastSignal.epoch)+" · entry "+s.live.lastSignal.entry+" · stop "+s.live.lastSignal.stop:"None recorded"));
      if(s.id==="us30_weekly_dip")d.append(row("Next entry window opens",when(DATA.next.mondayDipEntry)+" (Manila)"));}
    else d.append(el("p","This idea is research only; Quorum does not run it live.","muted"));
    d.append(el("h3","Evidence"));
    s.evidence.forEach(e=>{const p=el("div",undefined,"ev");p.append(el("strong",e.title+" · "+clean(e.verdict)),el("div",e.summary,"muted"));d.append(p)});
    d.append(el("h3","Caveats"));const ul=el("ul");s.caveats.forEach(x=>ul.append(el("li",x)));d.append(ul);
    return d;}
  function show(sym){
    cur=sym;const tabs=$("tabs");tabs.replaceChildren();
    DATA.markets.forEach(m=>{const b=el("button",m.label);b.setAttribute("aria-current",String(m.symbol===sym));b.addEventListener("click",()=>show(m.symbol));tabs.append(b)});
    const m=DATA.markets.find(x=>x.symbol===sym),v=$("view");v.replaceChildren();
    const ban=el("div",undefined,"banner "+(m.candidates||m.watch?"cand":"none"));ban.append(el("strong",m.label+" · "+(m.candidates?"one researched candidate":m.watch?"no proven edge, "+(m.watch>1?m.watch+" ideas":"one idea")+" to watch":"no strategy with an edge found")),el("div",m.headline||""));v.append(ban);
    const p=el("section",undefined,"panel");p.append(el("h2","Strategies Quorum has researched for "+m.label),el("p","Open a strategy to see its rules, how to test it on a demo account, and what Quorum is seeing now.","muted"));
    const list=DATA.strategies.filter(x=>x.market===sym);
    if(!list.length)p.append(el("p","Nothing researched yet.","muted"));
    list.sort((a,b)=>(a.status==="CANDIDATE"?0:1)-(b.status==="CANDIDATE"?0:1)).forEach((s,i)=>{const c=strategyCard(s);if(i===0&&s.status==="CANDIDATE")c.setAttribute("open","");p.append(c)});
    v.append(p);
    const l=m.live,lp=el("section",undefined,"panel");lp.append(el("h2","Live conditions"));
    if(l){[["Volatility",clean(l.regime)+" · last 24h range is "+(l.range_ratio_24h==null?"—":l.range_ratio_24h+"x")+" its "+l.reference],["24h change",(l.change_24h_pct==null?"—":l.change_24h_pct+"%")],["Bars stored in 24h",l.stored_bars_24h+" of "+l.expected_bars_24h]].forEach(([k,x])=>lp.append(row(k,x)))}
    else lp.append(el("p","Not computed yet. This refreshes hourly.","muted"));
    v.append(lp);
    const ev=DATA.next.upcoming;
    if(sym!=="STEP_INDEX"){const np=el("section",undefined,"panel");np.append(el("h2","Next high-impact USD releases"),el("p",DATA.next.news.total+" events stored, "+DATA.next.news.withActual+" with an official actual.","muted"));
      if(!ev.length)np.append(el("p","None stored.","muted"));else{const t=el("table"),hd=el("tr");["Release (Manila)","Event","Consensus","Previous","Actual"].forEach(h=>hd.append(el("th",h)));t.append(hd);ev.forEach(e=>{const r=el("tr");[when(e.release_at),e.title,e.forecast_text||"—",e.previous_text||"—",e.actual_text||"—"].forEach(x=>r.append(el("td",x)));t.append(r)});np.append(t)}
      v.append(np);}
    if(location.hash!=="#"+sym)try{history.replaceState(null,"","#"+sym)}catch(e){}}
  function health(){
    const h=DATA.health,s=el("section",undefined,"panel");s.append(el("h2","System health"),el("p",h.workersOnline+" workers active · "+h.workersIdle+" idle · "+h.workersRetired+" retired (old Deriv gold and US30 streams, no longer collected) · "+h.warnings24h+" warnings in 24 hours.","muted"));
    DATA.workers.filter(w=>w.group!=="retired").forEach(w=>s.append(row(w.id.replace(/_/g," "),clean(w.status)+" · "+ago(w.age)+(w.group==="idle"?" · idle":""))));return s;}
  async function load(){
    try{const r=await fetch("/api/home");if(!r.ok)throw new Error("HTTP "+r.status);DATA=await r.json();}
    catch(e){$("error").textContent="Could not load the dashboard: "+(e&&e.message||"error");$("error").hidden=false;return;}
    $("error").textContent="";$("error").hidden=true;
    $("sub").textContent="Updated "+when(DATA.asOf)+" Manila · "+DATA.note;
    const top=$("top");top.replaceChildren(marketCards(),matrix());
    const h=location.hash.replace("#","");show(DATA.markets.some(m=>m.symbol===h)?h:cur);
    $("foot").replaceChildren(health());}
  // Polite polling: nothing is requested while the tab is hidden, requests never overlap, and a failed load backs off (2 min, 4 min, 8 min, capped).
  let busy=false,lastAt=0,fails=0;
  async function poll(force){
    if(busy||(!force&&document.hidden))return;
    if(!force&&Date.now()-lastAt<120000*Math.min(4,Math.pow(2,fails)))return;
    busy=true;lastAt=Date.now();
    try{await load();fails=$("error").hidden?0:Math.min(fails+1,2);}finally{busy=false;}
  }
  $("refresh").addEventListener("click",()=>poll(true));poll(true);
  setInterval(()=>poll(false),30000);
  document.addEventListener("visibilitychange",()=>{if(!document.hidden)poll(false);});
}

const CSS=":root{color-scheme:dark;--bg:#0b1220;--panel:#131f31;--border:#283a52;--muted:#a8b9cf;--teal:#55dfc4;--gold:#f4c77b;--red:#ff8d93}*{box-sizing:border-box}body{margin:0;color:#edf4ff;background:var(--bg);font:15px/1.5 system-ui,sans-serif}main{max-width:1180px;margin:0 auto;padding:22px}header{display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;align-items:flex-start}h1{font-size:28px;margin:2px 0}h2{font-size:18px;margin:0 0 10px}h3{font-size:14px;margin:16px 0 6px;color:var(--teal)}.eyebrow{color:var(--teal);font-size:11px;letter-spacing:.13em;text-transform:uppercase}.muted{color:var(--muted)}.good{color:var(--teal)}.warn{color:var(--gold)}a,button.link{color:var(--teal)}button,a.btn{font:inherit;color:inherit;background:#182a40;border:1px solid var(--border);border-radius:8px;padding:8px 12px;cursor:pointer}button:hover{border-color:var(--teal)}button:focus-visible,a:focus-visible,summary:focus-visible{outline:2px solid var(--teal)}button.link{background:none;border:0;padding:4px 0;text-decoration:underline}.chip{font-size:12px;color:var(--teal);border:1px solid #36535b;border-radius:30px;padding:6px 12px}.cards{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin:16px 0}.card,.panel{background:var(--panel);border:1px solid var(--border);border-radius:14px;padding:16px;margin-bottom:14px;min-width:0}.card{margin:0}.card.sel{border-color:var(--teal)}.value{font-size:26px;font-weight:750;font-variant-numeric:tabular-nums}table{border-collapse:collapse;width:100%;font-size:14px;text-align:left}th,td{border-bottom:1px solid var(--border);padding:9px 8px;vertical-align:top}th{color:var(--muted);font-size:12px}#tabs{display:flex;gap:8px;flex-wrap:wrap;margin:6px 0 12px}#tabs button[aria-current=true]{border-color:var(--teal);color:var(--teal)}.banner{border:1px solid var(--border);border-radius:12px;padding:12px 14px;margin-bottom:14px}.banner.cand{border-color:#36535b;background:#12302f}.banner.none{background:#241f12;border-color:#4b4126}.badge{font-size:12px;border-radius:20px;padding:3px 10px;border:1px solid var(--border);margin-right:6px}.badge.cand{color:var(--teal);border-color:var(--teal)}.badge.watch{color:#9ec5ff;border-color:#40608f}.badge.none{color:var(--gold);border-color:#6a5a30}.strat{border:1px solid var(--border);border-radius:10px;padding:10px 14px;margin:10px 0;background:#0f1a2b}summary{cursor:pointer;padding:4px 0}.row{display:flex;justify-content:space-between;gap:14px;border-bottom:1px solid var(--border);padding:8px 0}.row strong{text-align:right;overflow-wrap:anywhere}.actions{display:flex;gap:10px;flex-wrap:wrap;margin:12px 0}.actions a{color:var(--teal);border:1px solid var(--border);border-radius:8px;padding:8px 12px;text-decoration:none}.ev{border-left:3px solid var(--border);padding:4px 10px;margin:8px 0}.notice{padding:12px;border:1px solid #6a5a30;background:#24291e;border-radius:10px;color:#f2d69c}@media(max-width:800px){.cards{grid-template-columns:1fr}.row{flex-direction:column;gap:2px}.row strong{text-align:left}main{padding:14px}}";

const HOME_PAGE='<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Quorum AI | Dashboard</title><style>'+CSS+'</style></head><body><main>'
+'<header><div><div class="eyebrow">Quorum AI · research only</div><h1>What Quorum knows</h1><div class="muted" id="sub">Loading…</div></div>'
+'<div><span class="chip">REAL ORDERS DISABLED</span> <button id="refresh">Refresh</button> <a href="/advisory">Market advisory</a> · <a href="/dashboard/classic">Detailed dashboard</a></div></header>'
+'<div id="error" role="alert" class="notice" hidden></div><div id="top"></div>'
+'<nav id="tabs" aria-label="Markets"></nav><div id="view"></div><div id="foot"></div>'
+'<p class="muted">Research and paper trading only. A strategy marked candidate is worth testing on a demo account; it is not a trade instruction and not a promise of profit.</p></main>'
+'<script>('+pageMain.toString()+')()</script></body></html>';

// ---- inlined from lab.mjs ----
const LabCore=(()=>{
// Strategy Evolution Lab: authenticated routes and dashboard page for the Cloudflare Worker.
// The Worker only stores, authorises and displays. Research runs in the Python runner (GitHub Actions); uploaded strategy
// text is data and is never executed here. Every route is private and fails closed. Real trading does not exist.
const LAB_LIMITS={upload:262144,note:200,nonce:64,nonceWindow:300};
// Chunked data uploads. A chunk is <=150000 raw bytes (<=200000 base64 characters) so one D1 row stays far below its 2 MB row limit
// and one request far below the Worker body limit. Pending bytes are capped so uploads can never crowd out the collectors.
const FILE_LIMITS={chunk:150000,kinds:{CANDLES:{max:8000000,exts:[".csv",".txt"]},TRADES:{max:2000000,exts:[".csv",".txt"]}},
  pendingBytes:40000000,activeUploads:5,perDay:20,staleSeconds:86400,metaBytes:2000,maxOffset:50400};
const TFS={M5:300,M15:900};
const CONVENTIONS=["bid","ask","mid","last","unknown"];
const META_KEYS=["spread","commission","slippage","fillModel","notes","pairedCandlesFileId","chartTimezone","source"];
const LANGS={".pine":"pine",".mq5":"mq5",".mqh":"mq5",".json":"json"};
const MARKETS=["XAUUSD","US30","BTCUSD"];
const TF={M1:60,M5:300,M15:900};
const BACKOFF=[300,1800,7200,43200],MAX_ATTEMPTS=5;
const H={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"};
const j=(o,s=200,extra={})=>Response.json(o,{status:s,headers:{...H,...extra}});
const safe=async(p,fallback)=>{try{return await (typeof p==="function"?p():p);}catch{return fallback;}};
const hex=async s=>[...new Uint8Array(await crypto.subtle.digest("SHA-256",new TextEncoder().encode(s)))].map(b=>b.toString(16).padStart(2,"0")).join("");

// ---- request guards ------------------------------------------------------------------------------------------------
function sameOrigin(request){
  const o=request.headers.get("Origin"),u=new URL(request.url);
  if(!o||o!==u.origin)return false;
  const site=request.headers.get("Sec-Fetch-Site");
  return !site||site==="same-origin";
}
// Replay protection: every write carries a single-use nonce; a repeat is refused.
async function consumeNonce(db,nonce,now){
  if(typeof nonce!=="string"||!/^[A-Za-z0-9-]{16,64}$/.test(nonce))return false;
  await db.prepare("DELETE FROM lab_nonces WHERE seen_at<?").bind(now-LAB_LIMITS.nonceWindow*2).run();
  const r=await db.prepare("INSERT OR IGNORE INTO lab_nonces(nonce,seen_at) VALUES (?,?)").bind(nonce,now).run();
  return (r.meta?.changes??r.changes??0)===1;
}
async function readJson(request,max){
  if(!/^application\/json\b/i.test(request.headers.get("Content-Type")||""))return {error:"JSON_REQUIRED",status:415};
  const len=Number(request.headers.get("Content-Length")||"0");
  if(len>max)return {error:"TOO_LARGE",status:413};
  const text=await request.text();
  if(new TextEncoder().encode(text).length>max)return {error:"TOO_LARGE",status:413};
  try{const v=JSON.parse(text);return v&&typeof v==="object"&&!Array.isArray(v)?{value:v}:{error:"BAD_JSON",status:400};}catch{return {error:"BAD_JSON",status:400};}
}
function validateUpload(b){
  const name=typeof b.filename==="string"?b.filename:"";
  const ext=(name.match(/\.[A-Za-z0-9]+$/)||[""])[0].toLowerCase();
  if(!/^[A-Za-z0-9._ -]{1,80}$/.test(name)||name.includes(".."))return "BAD_FILENAME";
  const language=LANGS[ext];if(!language)return "UNSUPPORTED_FILE_TYPE";
  if(b.fixture===true){
    if(!/^FIXTURE_[A-Z0-9]{1,12}$/.test(b.symbol))return "FIXTURE_SYMBOL_REQUIRED";
    if(typeof b.provider!=="string"||!/^FIXTURE_[A-Z0-9_]{3,40}$/.test(b.provider))return "BAD_PROVIDER";
  }else if(!MARKETS.includes(b.symbol))return "UNSUPPORTED_MARKET";
  if(b.timeframe!==undefined&&!Object.prototype.hasOwnProperty.call(TF,b.timeframe))return "BAD_TIMEFRAME";
  if(typeof b.source!=="string"||!b.source.trim())return "EMPTY_SOURCE";
  if(b.source.includes("\u0000")||/[\u0001-\u0008\u000e-\u001f]/.test(b.source))return "BINARY_CONTENT";
  if(new TextEncoder().encode(b.source).length>LAB_LIMITS.upload)return "TOO_LARGE";
  return null;
}

function validateFileStart(b){
  const kind=FILE_LIMITS.kinds[b.kind];
  if(b.kind==="TICKS")return "TICKS_NOT_UPLOADABLE";   // tick archives are far larger than D1 can hold: use /api/lab/tick-import
  if(!kind)return "UNSUPPORTED_KIND";
  const name=typeof b.filename==="string"?b.filename:"";
  const ext=(name.match(/\.[A-Za-z0-9]+$/)||[""])[0].toLowerCase();
  if(!/^[A-Za-z0-9._ -]{1,80}$/.test(name)||name.includes(".."))return "BAD_FILENAME";
  if(!kind.exts.includes(ext))return "UNSUPPORTED_FILE_TYPE";
  if(!Number.isInteger(b.size)||b.size<1)return "EMPTY_FILE";
  if(b.size>kind.max)return "TOO_LARGE";
  if(typeof b.sha256!=="string"||!/^[0-9a-f]{64}$/.test(b.sha256))return "BAD_SHA256";
  if(b.chunkCount!==Math.ceil(b.size/FILE_LIMITS.chunk))return "BAD_CHUNK_COUNT";
  if(b.fixture===true){if(!/^FIXTURE_[A-Z0-9]{1,12}$/.test(b.symbol))return "FIXTURE_SYMBOL_REQUIRED";}
  else if(!MARKETS.includes(b.symbol))return "UNSUPPORTED_MARKET";
  if(typeof b.provider!=="string"||!/^[A-Z0-9_]{3,32}$/.test(b.provider))return "BAD_PROVIDER";
  if(!Number.isInteger(b.utcOffsetSeconds)||Math.abs(b.utcOffsetSeconds)>FILE_LIMITS.maxOffset)return "TIMEZONE_REQUIRED";
  if(b.kind==="CANDLES"){
    if(!TFS[b.timeframe])return "UNSUPPORTED_TIMEFRAME";
    if(!CONVENTIONS.includes(b.priceConvention))return "PRICE_CONVENTION_REQUIRED";
  }
  const m=b.meta??{};
  if(typeof m!=="object"||Array.isArray(m)||Object.keys(m).some(k=>!META_KEYS.includes(k)||!["string","number"].includes(typeof m[k])))return "BAD_METADATA";
  if(new TextEncoder().encode(JSON.stringify(m)).length>FILE_LIMITS.metaBytes)return "BAD_METADATA";
  return null;
}
const B64=/^[A-Za-z0-9+/]*={0,2}$/;
const b64bytes=s=>{if(typeof s!=="string"||s.length%4||!B64.test(s))return null;try{const bin=atob(s),u=new Uint8Array(bin.length);for(let i=0;i<bin.length;i++)u[i]=bin.charCodeAt(i);return u;}catch{return null;}};
const hexBytes=async u=>[...new Uint8Array(await crypto.subtle.digest("SHA-256",u))].map(b=>b.toString(16).padStart(2,"0")).join("");
const changes=r=>r.meta?.changes??r.changes??0;
async function fileRoute(db,path,b,t){
  if(path==="/api/lab/file/start"){
    const bad=validateFileStart(b);if(bad)return j({error:bad},bad==="TICKS_NOT_UPLOADABLE"?422:422);
    const id=(await hex(["file",b.kind,b.sha256,b.symbol,b.provider,b.timeframe||"",b.utcOffsetSeconds,b.priceConvention||"",b.fixture===true?"F":"R"].join("\u0000"))).slice(0,32);
    const prior=await db.prepare("SELECT status FROM lab_files WHERE file_id=?").bind(id).first();
    if(prior&&prior.status!=="ABORTED")return j({fileId:id,status:"ALREADY_UPLOADED",state:prior.status,chunkSize:FILE_LIMITS.chunk},200);
    const pend=await db.prepare("SELECT COALESCE(SUM(size_bytes),0) AS n, COUNT(*) AS c FROM lab_files WHERE status IN ('UPLOADING','PENDING_VALIDATION','REJECTED')").bind().first();
    if((pend?.n??0)+b.size>FILE_LIMITS.pendingBytes)return j({error:"STORAGE_BUDGET_EXHAUSTED",pendingBytes:pend?.n??0,limit:FILE_LIMITS.pendingBytes},507);
    const act=await db.prepare("SELECT COUNT(*) AS c FROM lab_files WHERE status='UPLOADING'").bind().first();
    if((act?.c??0)>=FILE_LIMITS.activeUploads)return j({error:"TOO_MANY_ACTIVE_UPLOADS"},429);
    const day=await db.prepare("SELECT COUNT(*) AS c FROM lab_files WHERE created_at>?").bind(t-86400).first();
    if((day?.c??0)>=FILE_LIMITS.perDay)return j({error:"DAILY_UPLOAD_LIMIT"},429);
    if(prior){await db.prepare("DELETE FROM lab_files WHERE file_id=? AND status='ABORTED'").bind(id).run();}
    await db.prepare("INSERT INTO lab_files(file_id,kind,filename,size_bytes,sha256,chunk_count,symbol,provider,timeframe_seconds,utc_offset_seconds,price_convention,meta_json,fixture,created_at,uploaded_by) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)")
      .bind(id,b.kind,b.filename,b.size,b.sha256,b.chunkCount,b.symbol,b.provider,TFS[b.timeframe]??null,b.utcOffsetSeconds,b.priceConvention??null,JSON.stringify(b.meta??{}),b.fixture===true?1:0,t,"owner").run();
    return j({fileId:id,status:"UPLOADING",chunkSize:FILE_LIMITS.chunk,chunkCount:b.chunkCount},201);
  }
  const fid=typeof b.fileId==="string"&&/^[0-9a-f]{32}$/.test(b.fileId)?b.fileId:null;
  if(!fid)return j({error:"BAD_FILE_ID"},422);
  const f=await db.prepare("SELECT * FROM lab_files WHERE file_id=?").bind(fid).first();
  if(!f)return j({error:"NOT_FOUND"},404);
  if(path==="/api/lab/file/chunk"){
    if(f.status!=="UPLOADING")return j({error:"NOT_UPLOADING",state:f.status},409);
    if(!Number.isInteger(b.n)||b.n<0||b.n>=f.chunk_count)return j({error:"BAD_CHUNK_NUMBER"},422);
    const raw=b64bytes(b.data);if(!raw)return j({error:"BAD_BASE64"},422);
    const want=b.n<f.chunk_count-1?FILE_LIMITS.chunk:f.size_bytes-(f.chunk_count-1)*FILE_LIMITS.chunk;
    if(raw.length!==want)return j({error:"BAD_CHUNK_LENGTH",expected:want},422);
    if(typeof b.sha256!=="string"||await hexBytes(raw)!==b.sha256)return j({error:"CHUNK_HASH_MISMATCH"},422);
    const r=await db.prepare("INSERT OR IGNORE INTO lab_file_chunks(file_id,chunk_no,bytes,sha256,data) VALUES (?,?,?,?,?)").bind(fid,b.n,raw.length,b.sha256,b.data).run();
    if(changes(r)===1)return j({chunk:b.n,status:"STORED"},201);
    const have=await db.prepare("SELECT sha256 FROM lab_file_chunks WHERE file_id=? AND chunk_no=?").bind(fid,b.n).first();
    return have?.sha256===b.sha256?j({chunk:b.n,status:"DUPLICATE"}):j({error:"CHUNK_CONFLICT"},409);
  }
  if(path==="/api/lab/file/finish"){
    if(f.status==="PENDING_VALIDATION")return j({fileId:fid,status:"PENDING_VALIDATION"});
    if(f.status!=="UPLOADING")return j({error:"NOT_UPLOADING",state:f.status},409);
    const s=await db.prepare("SELECT COUNT(*) AS c, COALESCE(SUM(bytes),0) AS n FROM lab_file_chunks WHERE file_id=?").bind(fid).first();
    if(s.c!==f.chunk_count||s.n!==f.size_bytes)return j({error:"INCOMPLETE",received:s.c,expected:f.chunk_count,bytes:s.n},409);
    await db.prepare("UPDATE lab_files SET status='PENDING_VALIDATION',finished_at=? WHERE file_id=? AND status='UPLOADING'").bind(t,fid).run();
    return j({fileId:fid,status:"PENDING_VALIDATION",note:"The runner re-checks the SHA-256 over the whole file, parses it, and records provenance. Nothing is trusted until then."},202);
  }
  if(path==="/api/lab/file/abort"){
    if(f.status!=="UPLOADING")return j({error:"NOT_UPLOADING",state:f.status},409);
    await db.prepare("UPDATE lab_files SET status='ABORTED',reason='aborted by owner',finished_at=? WHERE file_id=?").bind(t,fid).run();
    await db.prepare("DELETE FROM lab_file_chunks WHERE file_id=?").bind(fid).run();
    return j({fileId:fid,status:"ABORTED"});
  }
  return j({error:"NOT_FOUND"},404);
}

// ---- reads (every table may be absent before the first runner start: degrade, never fail) --------------------------------
// Email Notifications section. Only sanitized, fixed-vocabulary text reaches the page: no hosts, addresses or secrets exist in D1,
// and any error text outside a conservative pattern is replaced by a generic label.
const safeErr=e=>e==null||e===""?null:(/^[A-Za-z0-9_ .:-]{1,60}$/.test(String(e))?String(e):"DELIVERY_ERROR");
function emailSection(statusJson,rows,now){
  let st=null;try{st=statusJson?JSON.parse(statusJson):null;}catch{st=null;}
  const list=(rows??[]).map(r=>({kind:r.kind,test:r.kind==="TEST_NOTIFICATION",status:r.status,attempts:r.attempts,createdAt:r.created_at,deliveredAt:r.delivered_at??null,error:safeErr(r.last_error)}));
  const lastDelivered=list.find(r=>r.status==="DELIVERED")??null,lastTest=list.find(r=>r.test)??null,lastError=list.find(r=>r.error)??null;
  const checkedAt=st&&Number.isInteger(st.checked_at)?st.checked_at:null;
  const configured=st?st.enabled===true:null;
  return {configured,configuredNote:configured===null?"Not reported yet: the runner has not checked delivery settings.":configured?"Email delivery is configured (secrets present in the runner).":"Email delivery is NOT configured: add the GitHub Actions secrets listed in docs/EMAIL_NOTIFICATIONS.md.",
    checkedAt,stale:checkedAt!==null&&now-checkedAt>3*3600,lastDelivered,lastTest,lastError:lastError?{at:lastError.createdAt,error:lastError.error,status:lastError.status}:null,recent:list};
}
// Job totals without a full-table aggregate on every build: the live statuses use the (status, lease_until) index, and the lifetime DONE
// total (which only grows) is cached for DONE_TTL seconds against the stable raw database handle. Only the DONE figure can be that stale.
const DONE_TTL=600,DONE_MEMO=new WeakMap(),rawKey=db=>db?.[Symbol.for("quorum.rawdb")]??db;
// A database read that FAILED must never look like an empty result. This reader returns [] for a table that does not exist yet (a legitimately empty,
// not-yet-created table) but records any other failure in `failed`, keyed by table, so every consumer can say "unavailable" instead of "0".
const tableOf=sql=>{let t=String(sql),p;do{p=t;t=t.replace(/\([^()]*\)/g,"");}while(t!==p);   // drop (sub)queries: the statement's own table is its top-level FROM
  return (/\bFROM\s+([A-Za-z_][A-Za-z0-9_]*)/i.exec(t)||[])[1]||"unknown";};
function trackedReader(db){
  const failed=new Set();
  const all=async(sql,p=[])=>{
    try{return (await db.prepare(sql).bind(...p).all()).results??[];}
    catch(e){if(!/no such table/i.test(String(e&&e.message||e)))failed.add(tableOf(sql));return [];}
  };
  all.failed=failed;return all;
}
async function jobStatusCounts(db,now,all){
  const bad=()=>all.failed&&all.failed.has("lab_jobs");
  const live=await all("SELECT status,COUNT(*) AS n FROM lab_jobs WHERE status IN ('PENDING','RUNNING','DEAD') GROUP BY status");
  if(bad())return null;                                                         // unavailable, not zero
  const k=rawKey(db);let m=typeof k==="object"&&k?DONE_MEMO.get(k):null;
  if(!(m&&now-m.at<DONE_TTL)){
    const d=await all("SELECT COUNT(*) AS n FROM lab_jobs WHERE status='DONE'");
    if(bad())return null;                                                       // a failed count is never memoised as 0
    m={at:now,n:d[0]?.n??0};if(typeof k==="object"&&k)DONE_MEMO.set(k,m);
  }
  return m.n?[...live,{status:"DONE",n:m.n}]:live;
}
// Latest data-quality report of EVERY enabled dataset (one primary-key seek each). The previous query took only reports in the single newest
// bucket, which silently dropped any dataset whose latest report sits in an earlier bucket and scanned the whole table on every call.
async function latestQuality(db,all){
  const keys=await all("SELECT symbol||':'||provider||':'||timeframe_seconds AS k FROM quorum_markets WHERE enabled=1 ORDER BY 1");
  if(!keys.length)return all("SELECT dataset_key,bucket,report_json FROM lab_quality_reports WHERE bucket=(SELECT MAX(bucket) FROM lab_quality_reports) ORDER BY dataset_key");
  const rows=await Promise.all(keys.map(x=>all("SELECT dataset_key,bucket,report_json FROM lab_quality_reports WHERE dataset_key=? ORDER BY bucket DESC LIMIT 1",[x.k])));
  return rows.flat();
}
// Health of the research runner. In scheduled drain mode (one durable row per invocation in lab_runner_runs) a heartbeat age alone cannot say whether the
// runner is healthy, so the state is derived from the last run's outcome, how long ago the schedule last fired relative to its own interval, and backlog age.
// A silent schedule (workflow disabled, Actions allowance exhausted, GitHub outage) is never "healthy": after 3 intervals it is EXTERNALLY_BLOCKED.
const RUNNER_STATES={
  HEALTHY_WAITING:["Healthy, waiting for the next scheduled run","green"],ACTIVELY_PROCESSING:["Processing now","green"],DELAYED_SCHEDULE:["Scheduled run is late","amber"],
  INTERRUPTED:["Last run was interrupted","red"],BUDGET_EXHAUSTED:["Budget exhausted (waiting for the reset)","amber"],GOVERNANCE_UNAVAILABLE:["Governance unavailable: protected research stopped","red"],
  PRIVATE_UNAVAILABLE:["Private package unavailable: research not started","red"],EXTERNALLY_BLOCKED:["No scheduled run seen: workflow disabled, allowance exhausted or GitHub outage","red"],
  NEEDS_OWNER_ATTENTION:["Needs owner attention","red"],NEVER_STARTED:["Never started","grey"],CONTINUOUS:["Continuous runner","green"],CONTINUOUS_STALE:["Continuous runner not reporting","red"]};
function runnerHealth(runs,backlog,worker,now){
  const list=(runs||[]).filter(r=>r.stop_reason!=="ALREADY_RUNNING");
  if(!list.length){
    const hb=worker?.heartbeat_at??null;
    if(hb===null)return {state:"NEVER_STARTED",healthy:false};
    const ok=now-hb<900&&worker.status!=="STOPPED";
    return {state:ok?"CONTINUOUS":"CONTINUOUS_STALE",healthy:ok};
  }
  const r=list[0],interval=r.interval_s||7200,age=now-r.started_at,detail={lastStartedAt:r.started_at,intervalSeconds:interval,nextExpectedAt:r.started_at+interval,lastStop:r.stop_reason??null,lastDurationSeconds:r.duration_s??null,billedMinutesEstimate:r.billed_minutes_est??null,backlogJobs:backlog?.n??0,oldestPendingAgeSeconds:backlog?.oldestAge??0};
  const out=(state,healthy)=>({state,healthy,...detail});
  if(r.status==="RUNNING"){
    const alive=now-r.heartbeat_at<=1200&&now-r.started_at<=(r.max_seconds||2700)+900;
    return out(alive?"ACTIVELY_PROCESSING":"INTERRUPTED",alive);
  }
  if(r.status==="INTERRUPTED")return out("INTERRUPTED",false);
  if(r.stop_reason==="PRIVATE_UNAVAILABLE")return out("PRIVATE_UNAVAILABLE",false);
  if(r.stop_reason==="GOVERNANCE_UNAVAILABLE")return out("GOVERNANCE_UNAVAILABLE",false);
  if(r.stop_reason==="BUDGET_D1"||r.stop_reason==="MONTHLY_MINUTE_CAP")return out("BUDGET_EXHAUSTED",false);
  if(age>3*interval)return out("EXTERNALLY_BLOCKED",false);
  if(age>1.5*interval)return out("DELAYED_SCHEDULE",false);
  const stuck=(backlog?.oldestAge??0)>3*interval,failing=list.slice(0,3).length===3&&list.slice(0,3).every(x=>(x.jobs_failed||0)>0&&(x.jobs_done||0)===0);
  if(stuck||failing)return out("NEEDS_OWNER_ATTENTION",false);
  return out("HEALTHY_WAITING",true);
}
async function overview(db,now,budget){
  const all=trackedReader(db);
  const idRows=await all("SELECT i.artifact_id,i.engine,i.relation,i.lineage_root,i.linked_to,i.fp_version  FROM rl_identity i ORDER BY i.seq DESC LIMIT 100");
  const runRows=await all("SELECT run_id,started_at,heartbeat_at,ended_at,status,stop_reason,interval_s,max_seconds,jobs_done,jobs_failed,duration_s,billed_minutes_est FROM lab_runner_runs ORDER BY started_at DESC LIMIT 6");
  const bl=runRows.length?(await all("SELECT COUNT(*) AS n,MIN(created_at) AS o FROM lab_jobs WHERE status='PENDING'"))[0]:null;
  const [jobs,uploads,strategies,states,rejections,experiments,watches,outbox,datasets,quality,runner,control,mails]=await Promise.all([
    jobStatusCounts(db,now,all),
    all("SELECT upload_id,filename,language,symbol,status,reason,artifact_id,uploaded_at FROM lab_uploads ORDER BY uploaded_at DESC LIMIT 30"),
    all("SELECT artifact_id,root_id,parent_id,filename,symbol,provider,timeframe_seconds,source_sha256,uploaded_at FROM lab_strategies ORDER BY uploaded_at DESC LIMIT 50"),
    all("SELECT s.artifact_id,s.state,s.at,s.evidence FROM rl_states s JOIN (SELECT artifact_id,MAX(seq) AS m FROM rl_states GROUP BY artifact_id) x ON x.m=s.seq ORDER BY s.at DESC LIMIT 100"),
    all("SELECT artifact_id,reason,at,detail FROM rl_rejections ORDER BY seq DESC LIMIT 30"),
    all("SELECT artifact_id,kind,outcome,at,detail FROM rl_experiments ORDER BY seq DESC LIMIT 30"),
    all("SELECT w.artifact_id,w.symbol,w.state,w.reason,w.frozen_at,w.last_ts,w.last_issue,(SELECT COUNT(*) FROM pp_trades t WHERE t.artifact_id=w.artifact_id) AS trades FROM pp_watch w ORDER BY w.updated DESC LIMIT 30"),
    all("SELECT status,COUNT(*) AS n FROM lab_outbox GROUP BY status"),
    all("SELECT dataset_id,symbol,provider,timeframe_seconds,bars,first_ts,last_ts,raw_sha256,imported_at FROM lab_datasets ORDER BY imported_at DESC LIMIT 20"),
    latestQuality(db,all),
    all("SELECT status,heartbeat_at FROM quorum_workers WHERE worker_id='lab-runner'"),
    all("SELECT k,v FROM lab_control WHERE k IN ('research_paused','email_status')"),
    all("SELECT kind,status,attempts,created_at,delivered_at,last_error FROM lab_outbox ORDER BY created_at DESC LIMIT 6")]);
  const parse=s=>{try{return JSON.parse(s);}catch{return null;}};
  const bad=t=>all.failed.has(t);
  const runnerUnavailable=bad("quorum_workers")||bad("lab_runner_runs")||bad("lab_jobs");     // runner health is never derived from reads that failed
  const eligibilityUnavailable=bad("pp_watch")||bad("rl_states");                              // nor is eligibility
  const hb=runner[0]?.heartbeat_at??null;
  // The research ledger is append-only, so a withdrawn candidate keeps its REVIEW_ELIGIBLE row. Every display state therefore takes the watch's current
  // state into account: a candidate whose eligibility was withdrawn (or halted) must never be counted as demo-eligible.
  const watchState=Object.fromEntries(watches.map(w=>[w.artifact_id,w.state]));
  const effective=(id,st)=>st==="REVIEW_ELIGIBLE"&&eligibilityUnavailable?"ELIGIBILITY_UNVERIFIED":st==="REVIEW_ELIGIBLE"&&(watchState[id]==="SUSPENDED"||watchState[id]==="HALTED")?"ELIGIBILITY_WITHDRAWN":st;
  const idById=Object.fromEntries(idRows.map(r=>[r.artifact_id,{engine:r.engine,relation:r.relation,root:r.lineage_root,linkedTo:r.linked_to,fp:r.fp_version,members:idRows.filter(x=>x.lineage_root===r.lineage_root).length}]));
  const stateById=Object.fromEntries(states.map(s=>[s.artifact_id,effective(s.artifact_id,s.state)]));
  return {asOf:now,orders:"DISABLED",research:"ADVISORY_ONLY",
    unavailable:[...all.failed].sort(),
    eligibility:eligibilityUnavailable?{status:"UNAVAILABLE",note:"Eligibility could not be read; no candidate is shown as eligible."}:{status:"AVAILABLE"},
    runner:runnerUnavailable?{status:"UNAVAILABLE",heartbeatAt:null,ageSeconds:null,healthy:null,classification:"DATA_UNAVAILABLE",label:"Runner status unavailable (a database read failed)",detail:null,recentRuns:[]}:(()=>{const h=runnerHealth(runRows,bl?{n:bl.n,oldestAge:bl.o?now-bl.o:0}:null,runner[0],now);return {status:runner[0]?.status??"NEVER_STARTED",heartbeatAt:hb,ageSeconds:hb?now-hb:null,healthy:h.healthy,classification:h.state,label:(RUNNER_STATES[h.state]||[h.state])[0],detail:h,recentRuns:runRows.slice(0,3).map(x=>({startedAt:x.started_at,stop:x.stop_reason,status:x.status,done:x.jobs_done,failed:x.jobs_failed,minutes:x.billed_minutes_est}))};})(),
    paused:control.find(c=>c.k==='research_paused')?.v==="1",email:emailSection(control.find(c=>c.k==='email_status')?.v,mails,now),jobs:jobs===null?null:Object.fromEntries(jobs.map(x=>[x.status,x.n])),
    uploads,strategies:strategies.map(s=>({...s,state:stateById[s.artifact_id]??"DRAFT",lineage:idById[s.artifact_id]??null})),
    stages:states.map(s=>({artifactId:s.artifact_id,state:effective(s.artifact_id,s.state),ledgerState:s.state,at:s.at,evidence:parse(s.evidence)})),
    rejected:rejections.map(r=>({...r,detail:parse(r.detail)})),experiments:experiments.map(r=>({...r,detail:parse(r.detail)})),
    paper:watches.map(w=>({...w,demoEligible:!eligibilityUnavailable&&w.state==="REVIEW_ELIGIBLE",note:w.state==="REVIEW_ELIGIBLE"?"Eligible for HUMAN review of a supervised demo test; not a trade instruction.":(w.state==="SUSPENDED"?"Eligibility withdrawn: the evidence deteriorated. Not eligible; a changed strategy is a new version.":null)})),
    outbox:bad("lab_outbox")?null:Object.fromEntries(outbox.map(x=>[x.status,x.n])),datasets,quality:quality.map(q=>({key:q.dataset_key,bucket:q.bucket,report:parse(q.report_json)})),
    budget:budget??null,
    meaning:{historicalResearchSuccess:"Passed training, a one-time holdout, stress and regime gates (not a profit claim).",
      prospectiveDemoEligibility:"Enough post-freeze paper trades, positive after costs and stress; a human must still review."}};
}
async function strategyDetail(db,id){
  if(!/^[0-9a-f]{64}$/.test(id))return null;
  const one=async(sql,p)=>(await safe(()=>db.prepare(sql).bind(...p).first(),null));
  const all=async(sql,p)=>(await safe(()=>db.prepare(sql).bind(...p).all(),{results:[]})).results??[];
  const s=await one("SELECT * FROM lab_strategies WHERE artifact_id=?",[id]);
  const art=await one("SELECT id,manifest,parent_id FROM evolution_artifacts WHERE id=?",[id]);
  if(!s&&!art)return null;
  const versions=await all("SELECT id,parent_id FROM evolution_artifacts WHERE parent_id=? OR id=?",[id,id]);
  const history=await all("SELECT state,at,evidence FROM rl_states WHERE artifact_id=? ORDER BY seq",[id]);
  return {artifactId:id,original:s?{filename:s.filename,sha256:s.source_sha256,uploadedAt:s.uploaded_at,source:s.source_text}:null,
    manifest:art?(()=>{try{return JSON.parse(art.manifest);}catch{return null;}})():null,parentId:art?.parent_id??null,versions,
    history:history.map(h=>({...h,evidence:(()=>{try{return JSON.parse(h.evidence);}catch{return null;}})()}))};
}
function exportText(detail){
  const src=detail.original?.source??detail.manifest?.source;if(typeof src!=="string")return null;
  const hdr=["// Quorum research export (read-only evidence, not a trading instruction). Artifact "+detail.artifactId,
    "// Original upload SHA-256: "+(detail.original?.sha256??"n/a (research challenger)"),
    "// TradingView parity: NOT verified unless a TradingView trade-list comparison is recorded for this artifact.",
    "// Real trading is disabled in Quorum."];
  const lines=src.split("\n");
  // keep //@version first, as Pine requires
  return lines[0].startsWith("//@version")?[lines[0],...hdr,...lines.slice(1)].join("\n"):[...hdr,...lines].join("\n");
}

// ---- outbox (the consumer side; mirrors quorum/lab_outbox.py) ------------------------------------------------------------
// Delivery-time eligibility. A DEMO_REVIEW_ELIGIBLE notice is re-checked against CURRENT eligibility immediately before it is handed to the consumer.
// A candidate that was suspended, halted, retired or rejected since the notice was queued gets its notice WITHDRAWN (row and attempt history kept) and it is never returned.
// If eligibility cannot be read the call throws (the route answers 503): nothing is delivered on a guess, and the notices stay PENDING.
async function currentEligibility(db,artifactId){
  const w=await db.prepare("SELECT state FROM pp_watch WHERE artifact_id=?").bind(artifactId).first();
  const st=await db.prepare("SELECT state FROM rl_states WHERE artifact_id=? ORDER BY seq DESC LIMIT 1").bind(artifactId).first();
  if(!w)return {ok:false,why:"NO_WATCH"};
  if(w.state!=="REVIEW_ELIGIBLE")return {ok:false,why:"WATCH_"+w.state};
  if(!st||st.state!=="REVIEW_ELIGIBLE")return {ok:false,why:"LEDGER_"+(st?st.state:"NO_STATE")};
  return {ok:true,why:"ELIGIBLE"};
}
async function outboxDue(db,now,limit=20){
  const rows=(await db.prepare("SELECT outbox_id,kind,payload_json,attempts,created_at FROM lab_outbox WHERE status='PENDING' AND next_attempt_at<=? ORDER BY created_at LIMIT ?").bind(now,limit).all()).results??[];
  const out=[];
  for(const r of rows){
    if(r.kind!=="DEMO_REVIEW_ELIGIBLE"){out.push(r);continue;}
    let aid=null;try{aid=JSON.parse(r.payload_json).artifact_id||null;}catch{}
    const e=aid?await currentEligibility(db,aid):{ok:false,why:"NO_ARTIFACT"};
    if(e.ok){out.push(r);continue;}
    const n=r.attempts+1;
    await db.prepare("INSERT OR IGNORE INTO lab_outbox_attempts VALUES (?,?,?,?,?)").bind(r.outbox_id,n,now,"WITHDRAWN_BEFORE_DELIVERY",e.why).run();
    await db.prepare("UPDATE lab_outbox SET status='WITHDRAWN',attempts=?,last_error=? WHERE outbox_id=? AND status='PENDING'").bind(n,"ELIGIBILITY_"+e.why,r.outbox_id).run();
  }
  return out;
}
async function outboxAck(db,id,outcome,now,note=""){
  const row=await db.prepare("SELECT status,attempts FROM lab_outbox WHERE outbox_id=?").bind(id).first();
  if(!row)return "UNKNOWN";
  if(row.status==="DELIVERED"||row.status==="DEAD"||row.status==="WITHDRAWN")return row.status;
  const n=row.attempts+1,txt=String(note).slice(0,LAB_LIMITS.note);
  await db.prepare("INSERT OR IGNORE INTO lab_outbox_attempts VALUES (?,?,?,?,?)").bind(id,n,now,outcome,txt).run();
  if(outcome==="DELIVERED"){await db.prepare("UPDATE lab_outbox SET status='DELIVERED',attempts=?,delivered_at=? WHERE outbox_id=?").bind(n,now,id).run();return "DELIVERED";}
  if(n>=MAX_ATTEMPTS){await db.prepare("UPDATE lab_outbox SET status='DEAD',attempts=?,last_error=? WHERE outbox_id=?").bind(n,txt,id).run();return "DEAD";}
  await db.prepare("UPDATE lab_outbox SET attempts=?,last_error=?,next_attempt_at=? WHERE outbox_id=?").bind(n,txt,now+BACKOFF[Math.min(n-1,BACKOFF.length-1)],id).run();
  return "RETRY";
}
async function dailyReport(db,now){
  const all=async(sql,p=[])=>(await safe(()=>db.prepare(sql).bind(...p).all(),{results:[]})).results??[];
  const states=await all("SELECT s.state AS state,COUNT(*) AS n FROM rl_states s JOIN (SELECT artifact_id,MAX(seq) AS m FROM rl_states GROUP BY artifact_id) x ON x.m=s.seq GROUP BY s.state");
  const rej=await all("SELECT reason,COUNT(*) AS n FROM rl_rejections GROUP BY reason ORDER BY n DESC LIMIT 5");
  const sent=await all("SELECT kind,status,COUNT(*) AS n FROM lab_outbox WHERE created_at>=? GROUP BY kind,status",[now-86400]);
  return {asOf:now,orders:"DISABLED",strategiesByStage:Object.fromEntries(states.map(s=>[s.state,s.n])),topRejections:rej,notificationsLast24h:sent,
    note:"Most days nothing qualifies; that is the filters working. Research evidence only."};
}

// ---- routes --------------------------------------------------------------------------------------------------------------
const OVERVIEW={v:null,at:0},OVERVIEW_TTL=60;
const resetOverviewCache=()=>{OVERVIEW.v=null;OVERVIEW.at=0;};
async function labRoute(request,env,ctx,{authorizeOwner,authorizeAutomation=async()=>false,budget=async()=>null,now=()=>Math.floor(Date.now()/1000)}){
  const url=new URL(request.url),path=url.pathname;
  if(path!=="/lab"&&!path.startsWith("/api/lab/"))return null;
  const db=env.RESEARCH_DB,t=now();
  if(request.method!=="GET")resetOverviewCache();   // any write (test notification, upload, pause) shows up immediately
  const automationPaths=path==="/api/lab/outbox/pending"||path==="/api/lab/outbox/ack"||path==="/api/lab/report/daily";
  const ok=(await authorizeOwner(request,env,ctx))||(automationPaths&&await authorizeAutomation(request,env,ctx));
  if(!ok)return j({error:"OWNER_AUTH_REQUIRED"},403);
  if(path==="/lab"&&request.method==="GET")return new Response(LAB_PAGE,{headers:{...H,"Content-Type":"text/html; charset=utf-8",
    "Content-Security-Policy":"default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"}});
  try{
    if(request.method==="GET"){
      if(path==="/api/lab/overview"){            // short server-side memo: several open tabs cost one set of D1 reads per minute
        if(OVERVIEW.v&&t-OVERVIEW.at<OVERVIEW_TTL&&url.searchParams.get("fresh")!=="1")return j(OVERVIEW.v);
        const v=await overview(db,t,await budget());if(!v.unavailable.length){OVERVIEW.v=v;OVERVIEW.at=t;}return j(v);   // a degraded view is shown, flagged, and never cached
      }
      if(path==="/api/lab/strategy"||path==="/api/lab/export"){
        const d=await strategyDetail(db,url.searchParams.get("id")||"");if(!d)return j({error:"NOT_FOUND"},404);
        if(path==="/api/lab/strategy")return j(d);
        const text=exportText(d);if(!text)return j({error:"NO_SOURCE"},404);
        return new Response(text,{headers:{...H,"Content-Type":"text/plain; charset=utf-8","Content-Disposition":"attachment; filename=\"quorum-"+d.artifactId.slice(0,12)+".pine\""}});
      }
      if(path==="/api/lab/files"){
        const rows=(await safe(()=>db.prepare("SELECT f.file_id,f.kind,f.filename,f.size_bytes,f.chunk_count,f.symbol,f.provider,f.timeframe_seconds,f.price_convention,f.status,f.reason,f.dataset_id,f.fixture,f.created_at,(SELECT COUNT(*) FROM lab_file_chunks c WHERE c.file_id=f.file_id) AS chunks_received FROM lab_files f ORDER BY f.created_at DESC LIMIT 30").bind().all(),{results:[]})).results??[];
        return j({files:rows,limits:{chunk:FILE_LIMITS.chunk,pendingBytes:FILE_LIMITS.pendingBytes,kinds:FILE_LIMITS.kinds},asOf:t});
      }
      if(path==="/api/lab/outbox/pending"){
        try{return j({items:await outboxDue(db,t),asOf:t});}
        catch{return j({error:"ELIGIBILITY_UNAVAILABLE",items:[]},503);}      // fail closed: nothing is delivered when current eligibility cannot be read
      }
      if(path==="/api/lab/report/daily")return j(await dailyReport(db,t));
      return j({error:"NOT_FOUND"},404);
    }
    if(request.method!=="POST")return j({error:"METHOD_NOT_ALLOWED"},405);
    // Writes: same-origin browser calls only (owner), or the authenticated automation for outbox acknowledgements.
    const isAck=path==="/api/lab/outbox/ack";
    if(!isAck&&!sameOrigin(request))return j({error:"CROSS_ORIGIN_REFUSED"},403);
    const isFile=path.startsWith("/api/lab/file/");
    const body=await readJson(request,path==="/api/lab/upload"?LAB_LIMITS.upload+4096:path==="/api/lab/file/chunk"?Math.ceil(FILE_LIMITS.chunk*4/3)+1024:isFile?8192:4096);
    if(body.error)return j({error:body.error},body.status);
    const b=body.value;
    if(!isAck&&!await consumeNonce(db,request.headers.get("X-Quorum-Nonce"),t))return j({error:"REPLAY_OR_MISSING_NONCE"},409);
    if(isFile)return await fileRoute(db,path,b,t);
    if(path==="/api/lab/upload"){
      const bad=validateUpload(b);if(bad)return j({error:bad},422);
      const tfName=b.timeframe===undefined?"M5":b.timeframe;   // M5 stays the default so existing upload ids are unchanged
      const id=await hex(tfName==="M5"?["pine",b.symbol,b.source].join("\u0000"):["pine",b.symbol,b.source,tfName].join("\u0000")),language=LANGS[(b.filename.match(/\.[A-Za-z0-9]+$/)[0]).toLowerCase()];
      const r=await db.prepare("INSERT OR IGNORE INTO lab_uploads(upload_id,filename,language,source_text,symbol,provider,timeframe_seconds,uploaded_at,uploaded_by) VALUES (?,?,?,?,?,?,?,?,?)")
        .bind(id,b.filename,language,b.source,b.symbol,b.fixture===true?b.provider:"BIQUOTE_AGGREGATE",TF[tfName],t,"owner").run();
      const fresh=(r.meta?.changes??r.changes??0)===1;
      return j({uploadId:id,status:fresh?"PENDING_VALIDATION":"ALREADY_UPLOADED",note:"Validation and research run in the cloud runner; the original is preserved unmodified."},fresh?201:200);
    }
    if(path==="/api/lab/control"){
      if(b.action!=="pause"&&b.action!=="resume")return j({error:"BAD_ACTION"},422);
      await db.prepare("INSERT INTO lab_control(k,v,updated_at,updated_by) VALUES ('research_paused',?,?,'owner') ON CONFLICT(k) DO UPDATE SET v=excluded.v,updated_at=excluded.updated_at,updated_by=excluded.updated_by").bind(b.action==="pause"?"1":"0",t).run();
      return j({paused:b.action==="pause"});
    }
    if(path==="/api/lab/outbox/test"){
      const key=await hex("test|"+t+"|"+(request.headers.get("X-Quorum-Nonce")||"")),payload=JSON.stringify({kind:"TEST_NOTIFICATION",message:"TEST NOTIFICATION - NOT A STRATEGY DISCOVERY. Quorum email delivery check only. No strategy, result or action is implied. Orders are disabled.",orders_enabled:false});
      await db.prepare("INSERT OR IGNORE INTO lab_outbox(outbox_id,kind,dedupe_key,cooldown_key,evidence_ref,payload_json,next_attempt_at,created_at) VALUES (?,?,?,?,?,?,?,?)").bind(key.slice(0,24),"TEST_NOTIFICATION",key,"TEST","test",payload,t,t).run();
      return j({queued:key.slice(0,24)},201);
    }
    if(isAck){
      if(typeof b.outbox_id!=="string"||!/^[0-9a-f]{24}$/.test(b.outbox_id)||(b.outcome!=="DELIVERED"&&b.outcome!=="FAILED"))return j({error:"BAD_ACK"},422);
      return j({status:await outboxAck(db,b.outbox_id,b.outcome,t,b.note??"")});
    }
    return j({error:"NOT_FOUND"},404);
  }catch(e){return j({error:"LAB_UNAVAILABLE_OR_SCHEMA_NOT_APPLIED"},503);}
}

const LAB_PAGE=`<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Quorum Strategy Evolution Lab</title>
<style>:root{color-scheme:dark;--bg:#0b1220;--panel:#131f31;--b:#283a52;--m:#a8b9cf;--t:#55dfc4;--g:#f4c77b;--r:#ff8d93}*{box-sizing:border-box}body{margin:0;background:var(--bg);color:#edf4ff;font:15px/1.5 system-ui,sans-serif}main{max-width:1100px;margin:0 auto;padding:20px}h1{font-size:24px;margin:0}h2{font-size:16px;margin:0 0 8px}.p{background:var(--panel);border:1px solid var(--b);border-radius:12px;padding:14px;margin:12px 0}.m{color:var(--m)}.ok{color:var(--t)}.w{color:var(--g)}.bad{color:var(--r)}table{border-collapse:collapse;width:100%;font-size:13px}th,td{border-bottom:1px solid var(--b);padding:6px;text-align:left;vertical-align:top;overflow-wrap:anywhere}th{color:var(--m)}button,input,select,textarea{font:inherit;color:inherit;background:#182a40;border:1px solid var(--b);border-radius:8px;padding:8px}button{cursor:pointer}textarea{width:100%;min-height:120px;font-family:ui-monospace,monospace;font-size:12px}a{color:var(--t)}.row{display:flex;gap:8px;flex-wrap:wrap;margin:8px 0}</style></head><body><main>
<h1>Strategy Evolution Lab</h1><p class="m">Research and paper testing only. No orders are ever placed. <a href="/dashboard">Back to dashboard</a></p>
<div class="p" id="status">Loading…</div>
<div class="p"><h2>Upload a strategy</h2><div class="row"><input id="fn" placeholder="file name, e.g. my_rule.pine" size="28"><select id="sym"><option>XAUUSD</option><option>US30</option><option>BTCUSD</option></select><select id="utf" title="Timeframe the strategy is meant for"><option value="M5">M5</option><option value="M15">M15</option><option value="M1">M1</option></select><button id="up">Upload</button><button id="pause">Pause research</button><button id="resume">Resume research</button></div><textarea id="src" placeholder="Paste Pine v5 source (max 256 KB). Only the safe Pine subset is interpreted; anything else is rejected with a reason. Uploaded code is never executed."></textarea><div id="msg" class="m"></div></div>
<div class="p"><h2>Upload candle data or a TradingView trade list</h2><p class="m">Large files are sent in small verified pieces. The timezone and price convention are required and never guessed. Tick archives are imported by the runner, not uploaded here.</p><div class="row"><select id="fk"><option>CANDLES</option><option>TRADES</option></select><select id="fs"><option>XAUUSD</option><option>US30</option><option>BTCUSD</option></select><input id="fp" placeholder="provider label, e.g. MT5_EXPORT" size="24"><select id="ft"><option>M5</option><option>M15</option></select><input id="fo" placeholder="UTC offset seconds of the file clock" size="22"><select id="fc"><option>bid</option><option>ask</option><option>mid</option><option>last</option><option>unknown</option></select></div><div class="row"><input type="file" id="ff" accept=".csv,.txt"><button id="fgo">Upload file</button><progress id="fprog" value="0" max="1" style="width:200px"></progress></div><div id="fmsg" class="m" role="status"></div><div id="files"></div></div>
<div class="p" id="email"><h2>Email Notifications</h2><div id="emailstat" class="m">Loading…</div>
<div class="row"><button id="test">Send test notification</button></div>
<p class="m" id="emsg"></p><p class="m">A test is clearly labelled "TEST" in its subject and body and is never a strategy discovery. It is queued and sent by the research runner within about an hour (when email delivery is configured), and counts as delivered only when you actually receive it. Credentials are never shown here.</p></div>
<div class="p"><h2>Strategies and research stage</h2><div id="strat"></div></div>
<div class="p"><h2>Uploads and validation</h2><div id="uploads"></div></div>
<div class="p"><h2>Prospective paper testing</h2><div id="paper"></div></div>
<div class="p"><h2>Rejected history</h2><div id="rej"></div></div>
<div class="p"><h2>Recent experiments</h2><div id="exp"></div></div>
<div class="p"><h2>Datasets and data quality</h2><div id="data"></div></div>
<div class="p"><h2>Jobs, runner health and quota</h2><div id="ops"></div></div>
<script>
const $=id=>document.getElementById(id),esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const when=t=>t?new Date(t*1000).toISOString().replace("T"," ").slice(0,16)+"Z":"-";
const tbl=(h,rows)=>rows.length?"<table><tr>"+h.map(x=>"<th>"+x+"</th>").join("")+"</tr>"+rows.map(r=>"<tr>"+r.map(c=>"<td>"+c+"</td>").join("")+"</tr>").join("")+"</table>":'<span class="m">Nothing yet.</span>';
async function post(path,body){const r=await fetch(path,{method:"POST",headers:{"Content-Type":"application/json","X-Quorum-Nonce":crypto.randomUUID()},body:JSON.stringify(body)});return {s:r.status,b:await r.json().catch(()=>({}))};}
async function load(){
  const r=await fetch("/api/lab/overview");if(!r.ok){$("status").textContent="Cannot load ("+r.status+"). If this is the first use, the lab tables may not be applied yet.";return;}
  const d=await r.json(),run=d.runner;
  $("status").innerHTML='Runner: <b class="'+(run.healthy?"ok":"bad")+'">'+esc(run.status)+"</b> (last heartbeat "+(run.ageSeconds==null?"never":Math.round(run.ageSeconds/60)+" min ago")+"). Research "+(d.paused?'<b class="w">PAUSED</b>':"running")+". Orders: "+esc(d.orders)+".";
  $("strat").innerHTML=tbl(["Strategy","Market","Stage","Lineage","Original SHA-256","Uploaded",""],d.strategies.map(s=>[esc(s.filename),esc(s.symbol),esc(s.state),esc(s.lineage?(s.lineage.relation==="SEMANTIC_MATCH"?"Matches earlier hypothesis (shared lineage; similarity, not proof of equivalence)":"Own lineage")+" · "+s.lineage.members+" in lineage":"Not registered (earlier record)"),esc(s.source_sha256.slice(0,12)),when(s.uploaded_at),'<a href="/api/lab/export?id='+s.artifact_id+'">verified export</a> · <a href="/api/lab/strategy?id='+s.artifact_id+'">versions</a>']));
  $("uploads").innerHTML=tbl(["File","Market","Status","Reason","When"],d.uploads.map(u=>[esc(u.filename),esc(u.symbol),esc(u.status),esc(u.reason||""),when(u.uploaded_at)]));
  $("paper").innerHTML=tbl(["Strategy","State","Post-freeze trades","Frozen","Note"],d.paper.map(w=>[esc(w.artifact_id.slice(0,12)),esc(w.state+(w.reason?" ("+w.reason+")":"")),w.trades,when(w.frozen_at),esc(w.note||w.last_issue||"")]))+'<p class="m">'+esc(d.meaning.prospectiveDemoEligibility)+"</p>";
  $("rej").innerHTML=tbl(["Strategy","Reason","When"],d.rejected.map(x=>[esc(x.artifact_id.slice(0,12)),esc(x.reason),when(x.at)]));
  $("exp").innerHTML=tbl(["Strategy","Kind","Outcome","When"],d.experiments.map(x=>[esc(x.artifact_id.slice(0,12)),esc(x.kind),esc(x.outcome),when(x.at)]));
  $("data").innerHTML=tbl(["Dataset","Market","Bars","Range","SHA-256 (upload)"],d.datasets.map(x=>[esc(x.dataset_id.slice(0,12)),esc(x.symbol),x.bars,when(x.first_ts)+" → "+when(x.last_ts),esc((x.raw_sha256||"").slice(0,12))]))+tbl(["Live data","Bars","Gaps","Unresolved defects","Qualified from","Verdict","Age (s)"],d.quality.map(q=>[esc(q.key),q.report?.bars,q.report?.gap_total??q.report?.gap_count,q.report?.unresolved_total??"",q.report?.qualified_from?when(q.report.qualified_from):"",esc((q.report?.verdict||"")+(q.report?.reason?" ("+q.report.reason+")":"")),q.report?.age_seconds]));
  const e=d.email,mk=r=>r?(r.test?"TEST ":"")+esc(r.status)+" at "+when(r.deliveredAt||r.createdAt):"none yet";
  $("emailstat").innerHTML='Configuration: <b class="'+(e.configured?"ok":e.configured===false?"bad":"w")+'">'+(e.configured===null?"UNKNOWN":e.configured?"CONFIGURED":"NOT CONFIGURED")+"</b> — "+esc(e.configuredNote)+(e.checkedAt?" (checked "+when(e.checkedAt)+(e.stale?", STALE":"")+")":"")+"<br>Last test: "+mk(e.lastTest)+"<br>Last delivery: "+mk(e.lastDelivered)+"<br>Last error: "+(e.lastError?esc(e.lastError.error)+" ("+esc(e.lastError.status)+", "+when(e.lastError.at)+")":"none")+
    tbl(["Kind","Status","Attempts","Created"],e.recent.map(r=>[esc(r.kind),esc(r.status),r.attempts,when(r.createdAt)]));
  const b=d.budget;$("ops").innerHTML="Jobs: "+esc(JSON.stringify(d.jobs))+"<br>Notifications: "+esc(JSON.stringify(d.outbox))+"<br>D1 read budget: "+(b?esc(b.level)+" — "+b.rowsRead+" rows read today ("+esc(JSON.stringify(b.bySource))+"). "+esc(b.coverage||""):"unavailable");
}
$("up").onclick=async()=>{const r=await post("/api/lab/upload",{filename:$("fn").value,symbol:$("sym").value,timeframe:$("utf").value,source:$("src").value});$("msg").textContent=r.s<300?"Accepted for validation: "+r.b.status:"Refused: "+(r.b.error||r.s);load();};
$("pause").onclick=async()=>{await post("/api/lab/control",{action:"pause"});load();};$("resume").onclick=async()=>{await post("/api/lab/control",{action:"resume"});load();};
$("test").onclick=async()=>{const r=await post("/api/lab/outbox/test",{});$("emsg").textContent=r.s<300?"TEST notification queued. It counts as delivered only once you actually receive it.":"Refused: "+(r.b.error||r.s);load();};

const hexOf=async u=>[...new Uint8Array(await crypto.subtle.digest("SHA-256",u))].map(b=>b.toString(16).padStart(2,"0")).join("");
const b64=u=>{let s="";for(let i=0;i<u.length;i+=8192)s+=String.fromCharCode.apply(null,u.subarray(i,i+8192));return btoa(s);};
async function sendFile(){
  const f=$("ff").files[0],say=m=>$("fmsg").textContent=m;
  if(!f){say("Choose a file first.");return;}
  const off=Number($("fo").value);if($("fo").value.trim()===""||!Number.isInteger(off)){say("Enter the file clock's UTC offset in seconds (0 for UTC). It is required.");return;}
  const buf=new Uint8Array(await f.arrayBuffer()),CH=150000,count=Math.ceil(buf.length/CH),kind=$("fk").value;
  const st=await post("/api/lab/file/start",{kind:kind,filename:f.name,size:buf.length,sha256:await hexOf(buf),chunkCount:count,symbol:$("fs").value,provider:$("fp").value.trim().toUpperCase(),
    timeframe:kind==="CANDLES"?$("ft").value:undefined,utcOffsetSeconds:off,priceConvention:kind==="CANDLES"?$("fc").value:undefined});
  if(st.s>=300){say("Refused: "+(st.b.error||st.s));return;}
  if(st.b.status==="ALREADY_UPLOADED"){say("Already uploaded ("+st.b.state+").");load();return;}
  $("fprog").max=count;$("fprog").value=0;
  for(let n=0;n<count;n++){
    const part=buf.subarray(n*CH,Math.min(buf.length,(n+1)*CH));let ok=false,last="";
    for(let a=0;a<4&&!ok;a++){const r=await post("/api/lab/file/chunk",{fileId:st.b.fileId,n:n,sha256:await hexOf(part),data:b64(part)});ok=r.s<300;last=r.b.error||r.s;if(!ok)await new Promise(res=>setTimeout(res,500*(a+1)));}
    if(!ok){say("Stopped at piece "+(n+1)+" of "+count+": "+last+". Re-select the same file and upload again; finished pieces are kept.");return;}
    $("fprog").value=n+1;say("Sent "+(n+1)+" of "+count+" pieces");
  }
  const fin=await post("/api/lab/file/finish",{fileId:st.b.fileId});
  say(fin.s<300?"Uploaded. The runner will verify, parse and qualify it; the result appears below.":"Not finished: "+(fin.b.error||fin.s));load();
}
$("fgo").onclick=sendFile;
async function loadFiles(){const r=await fetch("/api/lab/files");if(!r.ok)return;const d=await r.json();
  $("files").innerHTML=tbl(["File","Kind","Market","Provider","Pieces","Status","Reason"],d.files.map(x=>[esc(x.filename),esc(x.kind+(x.fixture?" (FIXTURE)":"")),esc(x.symbol),esc(x.provider),x.chunks_received+"/"+x.chunk_count,esc(x.status),esc(x.reason||"")]));}
// Poll politely: every 5 minutes, never while the tab is hidden, and once on return to the tab (each refresh costs about a dozen D1 queries).
let lastPoll=Date.now();
function poll(){if(document.hidden)return;lastPoll=Date.now();load();loadFiles();}
load();loadFiles();setInterval(()=>{if(Date.now()-lastPoll>=290000)poll();},30000);
document.addEventListener("visibilitychange",()=>{if(!document.hidden&&Date.now()-lastPoll>=60000)poll();});
</script></main></body></html>`;

return {labRoute};
})();
const {labRoute}=LabCore;
// ---- inlined from app.mjs ----
const AppCore=(()=>{
// Unified Quorum AI dashboard (preview route /app). Its only import (vta-runner.mjs) is stripped by the bundler, which defines it at module scope.
// Read-only. Every figure comes from stored production data or an existing endpoint; nothing here places an order,
// and no credential, token, OAuth code or internal account identifier is ever read or returned.

// Plain-language explanations for diagnostic codes. The original code is always kept next to the explanation.
const REASONS={
  NOT_SIGNIFICANT_AFTER_MULTIPLE_TESTING:"The fresh-data result was not strong enough once all related research on this market is counted.",
  STATISTICAL_VALIDITY_NOT_ESTABLISHED:"The fresh-data result cannot be judged reliably (too few trades, extreme skew or unmodelled dependence), so it cannot qualify.",
  TOO_FEW_TRAIN_TRADES:"Too few trades in the training period to judge the idea fairly.",
  TRAIN_NOT_PROFITABLE:"Lost money, or broke even, on the training data.",
  TRAIN_PROFIT_FACTOR_LOW:"Wins did not outweigh losses by enough on the training data.",
  NEIGHBOUR_FRAGILE:"Results collapsed when the settings were nudged slightly, which suggests luck rather than a real edge.",
  NOT_SELECTED_IN_ROUND:"A weaker candidate that was not taken forward in this round.",
  HOLDOUT_NOT_POSITIVE:"Not profitable on the held-back test data.",
  FAILS_TWO_PIP_SPREAD:"Stopped working when a wider trading cost was applied.",
  FAILS_ADVERSE_SLIPPAGE:"Stopped working when slightly worse fills were assumed.",
  NOT_BETTER_THAN_RANDOM_ENTRY:"Did no better than entering at random.",
  NOT_BETTER_THAN_STOP_AWARE_RANDOM_ENTRY:"Did no better than random entries that use the same stops.",
  UNRESOLVED_DEFECTS_AND_TAIL_TOO_SHORT:"The stored candles have unexplained gaps and the clean recent stretch is shorter than the 1,000 candles required.",
  UNRESOLVED_DEFECTS:"The stored candles have unexplained gaps.",
  TAIL_TOO_SHORT:"Not enough clean, gap-free candles yet (1,000 required).",
  NO_DATA:"No usable candles could be loaded for this dataset.",
  ALL_GAPS_EXPLAINED:"Every gap is explained by evidence, so the data is usable.",
  DATA_NOT_QUALIFIED:"The data does not meet the quality bar, so no strategy search was run on it.",
  NO_CANDIDATE:"The search ran but produced no candidate worth testing.",
  FAMILY_EXHAUSTED:"Every idea in this family has already been tried.",
  AWAITING_FRESH_HOLDOUT:"Waiting for new, unseen data before the final test can be run.",
  INSTRUMENT_METADATA_REQUIRED:"Needs verified instrument details (such as tick size) from the broker before it can be tested.",
  REJECTED:"Did not pass the research gates.",
  DEFECTS_BEFORE_QUALIFIED_FROM:"Only the most recent clean stretch of candles can be used; older candles contain defects."
};
const GAP_CLASSES={DAILY_BREAK:"Scheduled daily break",PROVIDER_HAS_NO_DATA:"Provider returned nothing when asked again",UNEXPLAINED_MISSING:"Missing and not explained"};

const MARKETS=[["XAUUSD","XAUUSD (gold)"],["US30","US30"],["BTCUSD","BTCUSD (Bitcoin)"],["STEP_INDEX","Step Index"]];

const parse=s=>{try{return JSON.parse(s);}catch{return null;}};
const compactRound=r=>{
  const x=parse(r.result_json)||{};
  return {kind:r.kind,state:r.status,at:r.updated_at,symbol:x.instrument??null,provider:x.provider??null,tf:x.timeframe_seconds??null,
    status:x.status??null,reason:x.reason??null,candidates:x.candidates_tested??null,screened:x.screened??null,neighbours:x.neighbours_positive??null,
    trainRejections:x.rejected_on_training??null,qualified:x.qualified_bars??null,execution:x.execution??null,loadError:x.dataset_load_error??null,
    diagnostics:x.interpreter_diagnostics??null,raw:String(r.result_json||"").slice(0,1800)};
};

const COUNT_TTL=900,COUNT_CAP=5000,COUNT_MEMO=new WeakMap();
// Bounded (LIMIT) count, deliberately not a full-table COUNT(*). Stored-candle count for streams that no quality assessment covers (the live native cTrader stream). Bounded to the newest COUNT_CAP rows and cached
// 15 minutes per isolate, so it never costs a full-table count and at most about COUNT_CAP rows per stream every 15 minutes.
async function boundedCount(db,s,now){
  const base=db?.[Symbol.for("quorum.rawdb")]??db;   // each request gets a new metered wrapper, so key the cache on the raw handle
  let m=COUNT_MEMO.get(base);if(!m){m=new Map();COUNT_MEMO.set(base,m);}
  const key=s.symbol+":"+s.provider+":"+s.tf,hit=m.get(key);if(hit&&now-hit.at<COUNT_TTL)return hit;   // the cached value is the count object itself
  let v=null;
  try{const r=(await db.prepare("SELECT COUNT(epoch) AS n,MIN(epoch) AS first FROM (SELECT epoch FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=? ORDER BY epoch DESC LIMIT ?)").bind(s.symbol,s.provider,s.tf,COUNT_CAP).all()).results?.[0];
    if(r)v={n:r.n,first:r.first,capped:r.n>=COUNT_CAP,at:now};}catch{v=null;}
  m.set(key,v);return v;
}
const DEAD_NOTES=[[/mintick|instrument metadata/i,"The job needed verified instrument details (tick size) that were not attached. Later rounds report this as a blocked requirement instead of failing.","None for the job itself: it is obsolete. Supplying verified broker instrument details is already listed under pending requirements."]];
const deadNote=e=>{for(const [re,t,a] of DEAD_NOTES)if(re.test(e||""))return [t,a];return ["The job used up its retries. The error is kept as evidence.","Review the error text. The runner will not retry this job by itself."];};

// One lean read-only summary. A failed query yields null for that section so the page can say "unavailable" instead of guessing.
// Same idea as lab.mjs: live statuses by index, lifetime DONE per kind cached for DONE_TTL seconds; rounds read per kind from the end of the index.
const DONE_TTL=600,DONE_MEMO=new WeakMap();
async function jobCounts(db,now,q){
  const live=await q("SELECT kind,status,COUNT(*) AS n FROM lab_jobs WHERE status IN ('PENDING','RUNNING','DEAD') GROUP BY kind,status");
  if(live===null)return null;
  const base=db?.[Symbol.for("quorum.rawdb")]??db;let m=typeof base==="object"&&base?DONE_MEMO.get(base):null;
  if(!(m&&now-m.at<DONE_TTL)){const d=await q("SELECT kind,COUNT(*) AS n FROM lab_jobs WHERE status='DONE' GROUP BY kind");if(d===null)return null;m={at:now,rows:d.map(r=>({kind:r.kind,status:"DONE",n:r.n}))};if(typeof base==="object"&&base)DONE_MEMO.set(base,m);}
  return [...live,...m.rows];
}
async function recentRounds(q){
  const parts=await Promise.all(["DISCOVERY_ROUND","RESEARCH_ROUND"].map(k=>q("SELECT kind,status,updated_at,result_json FROM lab_jobs WHERE kind=? AND result_json IS NOT NULL ORDER BY updated_at DESC LIMIT 24",k)));
  if(parts.some(x=>x===null))return null;
  return parts.flat().sort((a,b)=>b.updated_at-a.updated_at).slice(0,24);
}
async function appData(db,now,budget=null){
  const q=async(sql,...p)=>{try{return (await db.prepare(sql).bind(...p).all()).results??[];}catch{return null;}};
  const [streams,gateway,jobs,rounds,events,workers,vault,rej,dead]=await Promise.all([
    q("SELECT m.symbol,m.provider,m.timeframe_seconds AS tf,c.status,c.last_candle_epoch,c.last_attempt_at,c.last_success_at,c.failure_count FROM quorum_markets m LEFT JOIN quorum_collectors c ON c.symbol=m.symbol AND c.provider=m.provider AND c.timeframe_seconds=m.timeframe_seconds WHERE m.enabled=1 ORDER BY m.symbol,m.provider,m.timeframe_seconds"),
    q("SELECT provider,status,reason,failures,next_probe_at,updated_at FROM quorum_provider_gateway"),
    jobCounts(db,now,q),
    recentRounds(q),
    q("SELECT severity,event_type,COUNT(*) AS n,MAX(created_at) AS last_at FROM quorum_system_events WHERE created_at>? GROUP BY severity,event_type ORDER BY n DESC LIMIT 20",now-86400),
    q("SELECT worker_id,status,heartbeat_at FROM quorum_workers ORDER BY heartbeat_at DESC LIMIT 40"),
    q("SELECT status,updated_at FROM quorum_ct_vault WHERE id=1"),
    q("SELECT reason,COUNT(*) AS n FROM rl_rejections GROUP BY reason ORDER BY n DESC LIMIT 20"),
    q("SELECT kind,attempts,updated_at,error,params_json FROM lab_jobs WHERE status='DEAD' ORDER BY updated_at DESC LIMIT 10")]);
  if(streams)await Promise.all(streams.filter(s=>/CTRADER/.test(s.provider)).map(async s=>{s.stored=await boundedCount(db,s,now);}));
  const nextMidnight=(Math.floor(now/86400)+1)*86400;
  let governance;try{await db.prepare("SELECT 1 FROM rl_identity LIMIT 1").bind().first();governance={mode:"ENFORCING"};}catch(e){governance={mode:/no such table|does not exist/i.test(String(e&&e.message||e))?"NOT_INITIALISED":"UNAVAILABLE"};}
  const unavailable=Object.entries({streams,gateway,jobs,rounds,events,workers,rejections:rej,deadJobs:dead}).filter(([,v])=>v===null).map(([k])=>k);
  return {asOf:now,orders:"DISABLED",governance,unavailable,streams,gateway,jobs,rounds:rounds?rounds.map(compactRound):null,events,
    workers:workers?workers.map(w=>({id:w.worker_id,status:w.status,age:now-w.heartbeat_at})):null,
    deadJobs:dead?dead.map(j=>{let p={};try{p=JSON.parse(j.params_json||"{}");}catch{}return {kind:j.kind,attempts:j.attempts,at:j.updated_at,symbol:p.symbol||null,provider:p.provider||null,tf:p.tf||null,error:String(j.error||"").slice(0,200),note:deadNote(j.error)[0],action:deadNote(j.error)[1]};}):null,
    ctrader:vault&&vault[0]?{status:vault[0].status,updatedAt:vault[0].updated_at}:null,rejections:rej,budget,
    next:{dailyResearchRoundAt:nextMidnight,note:"Research rounds are scheduled once per UTC day per dataset; the runner checks for due work every 10 minutes."},
    markets:MARKETS.map(([symbol,label])=>({symbol,label})),gapClasses:GAP_CLASSES,reasons:REASONS};
}

const HEAD={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"};
const CSP="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'";
const MEMO={v:null,at:0};
async function appRoute(request,env,ctx,{authorizeOwner,budget=async()=>null,now=()=>Math.floor(Date.now()/1000)}){
  const path=new URL(request.url).pathname;
  if(path!=="/app"&&path!=="/app/"&&path!=="/api/app/summary"&&path!=="/api/app/mtf")return null;
  if(request.method!=="GET")return new Response("Method not allowed",{status:405});
  if(!await authorizeOwner(request,env,ctx)){
    return path.startsWith("/api/")?Response.json({error:"OWNER_AUTH_REQUIRED"},{status:403,headers:HEAD}):new Response("Forbidden",{status:403,headers:HEAD});
  }
  if(path==="/api/app/mtf"){   // MTF Scalper research paper tests: two small reads, only when that tab is open
    try{return Response.json({asOf:now(),tests:await vtaSummary(env.RESEARCH_DB),trading_enabled:false},{headers:HEAD});}
    catch{return Response.json({error:"MTF_RESEARCH_UNAVAILABLE"},{status:503,headers:HEAD});}
  }
  if(path!=="/api/app/summary")return new Response(APP_PAGE,{headers:{...HEAD,"Content-Type":"text/html; charset=utf-8","Content-Security-Policy":CSP}});
  const t=now();
  try{
    if(!(MEMO.v&&t-MEMO.at<60)){const v=await appData(env.RESEARCH_DB,t,await budget());if(v.unavailable.length)return Response.json(v,{headers:HEAD});MEMO.v=v;MEMO.at=t;}   // one set of reads per minute however many tabs are open; a degraded read is shown, flagged and never cached
    return Response.json(MEMO.v,{headers:HEAD});
  }catch{return Response.json({error:"APP_SUMMARY_UNAVAILABLE"},{status:503,headers:HEAD});}
}

// ---- page script (a real function so it can be tested, then serialised into the page) --------------------------------------
function appMain(){
  const TABS=[["overview","Overview"],["markets","Markets"],["discovery","Discovery"],["lab","Strategy Lab"],["mtf","MTF Scalper research"],["reports","Reports"],["system","System"]];
  const MANILA={timeZone:"Asia/Manila",month:"short",day:"numeric",hour:"2-digit",minute:"2-digit",hour12:false};
  const STALE_AFTER=300;
  const PROVIDERS={BIQUOTE_AGGREGATE:"Biquote (aggregated)",DERIV_PUBLIC:"Deriv public feed",DERIV_CTRADER_DEMO:"Deriv cTrader demo (native)",CTRADER_DERIV_DEMO_NATIVE:"cTrader desktop export (native snapshot)"};
  const STAGES={DRAFT:["Provisional","amber"],VALIDATED:["Provisional","amber"],BACKTESTED:["Provisional","amber"],STRESS_TESTED:["Research-qualified","blue"],PROSPECTIVE_TESTING:["Research-qualified · paper testing","blue"],REVIEW_ELIGIBLE:["Demo-eligible · human review","green"],ELIGIBILITY_WITHDRAWN:["Eligibility withdrawn","red"],ELIGIBILITY_UNVERIFIED:["Eligibility cannot be verified right now","amber"],REJECTED:["Rejected","red"]};
  // Tracked requirements and owner actions. These are NOT live measurements: they mirror docs/COMPLETION_LEDGER.md and are labelled as such.
  const TRACKED=[
    ["Live cTrader token refresh","Pending until a refresh genuinely becomes due and is observed."],
    ["Step Index swap-charge verification","Pending. The demo history showed no non-zero swap; no new trade will be requested."],
    ["Public vs native feed identity","Unverified. The two feeds are compared and remain different."],
    ["Original Premium Fusion instrument metadata","Pending verified provenance before any broker profile is attached."],
    ["Remaining Exness execution specifications","Pending broker evidence."],
    ["Friday early-close and holiday calendar","Not modelled; needs provider-specific evidence."]
  ];
  const $=id=>document.getElementById(id);
  const el=(tag,props,...kids)=>{const e=document.createElement(tag);if(props)for(const k in props){const v=props[k];if(v===null||v===undefined||v===false)continue;if(k==="class")e.className=v;else if(k==="text")e.textContent=v;else if(k.slice(0,2)==="on")e.addEventListener(k.slice(2),v);else e.setAttribute(k,v===true?"":v);}
    for(const c of kids.flat())if(c!==null&&c!==undefined&&c!==false)e.append(c.nodeType?c:document.createTextNode(String(c)));return e;};
  const clean=s=>String(s??"—").replace(/_/g," ");
  const when=e=>Number.isFinite(e)&&e>0?new Date(e*1000).toLocaleString("en-PH",MANILA)+" Manila":"—";
  const utc=e=>Number.isFinite(e)&&e>0?new Date(e*1000).toISOString().replace("T"," ").slice(0,16)+" UTC":"—";
  const ago=s=>!Number.isFinite(s)?"—":s<90?Math.round(s)+" s ago":s<5400?Math.round(s/60)+" min ago":s<172800?Math.round(s/3600)+" h ago":Math.round(s/86400)+" d ago";
  const num=v=>Number.isFinite(v)?v.toLocaleString("en-US"):"—";
  const badge=(text,tone)=>el("span",{class:"badge "+(tone||"grey"),text});
  const prov=p=>PROVIDERS[p]||clean(p);
  const isNative=p=>p==="DERIV_CTRADER_DEMO"||p==="CTRADER_DERIV_DEMO_NATIVE";
  const reasonText=code=>{const R=(S.sum&&S.sum.reasons)||{};return String(code||"").split(/[,;]\s*/).filter(Boolean).map(c=>R[c.trim()]||clean(c)).join(" ");};
  // Provenance: every card says whether it shows a live measurement, a historical result, hand-maintained ledger text, or nothing available.
  const KIND={live:["LIVE","green","Measured from the production database moments ago."],hist:["HISTORICAL","blue","A result computed on past data. It describes the past and is not a prediction."],ledger:["LEDGER","amber","Maintained by hand in the completion ledger. Not a live measurement."],na:["UNAVAILABLE","grey","Could not be read right now."]};
  const KIND_BY_TITLE={"Active research markets":"live","Latest research activity":"hist","Qualified datasets":"live","Strategies":"live","Native and public provider status":"live","Important pending requirements":"ledger","Owner actions":"live","Next scheduled research":"live","Recent discoveries":"hist","Daily report delivery":"live"};
  const tag=k=>{const x=KIND[k];return x?el("span",{class:"badge "+x[1]+" tag",title:x[2],text:x[0]}):null;};
  const GLOSS={"Stored candles":"Every price bar held in the database, including bars that sit next to gaps.","Qualified candles":"Only the clean, gap-free recent stretch that research is allowed to use. At least 1,000 are required.","Net R":"Profit measured in units of the risk taken per trade. +1R means a win equal to the amount risked.","Drawdown":"The biggest fall from a peak in account value during the test.","ATR 14":"Average True Range over 14 bars: the typical bar size, used to scale stops and costs.","Regime":"A label for current market behaviour, such as trending or ranging.","Holdout net R":"Result on data kept hidden during design and used once at the end.","ATR":"Average True Range: the typical size of a price bar, used to scale stops and costs.","Holdout":"Data kept hidden during design and used once at the end to check the idea was not just fitted to the past.","Neighbour test":"Nudges each setting slightly. A real edge survives; a lucky fit collapses.","Profit factor":"Total wins divided by total losses. Above 1 means wins outweigh losses.","Regime":"A label for current market behaviour, such as trending or ranging.","PHT":"Philippine time (UTC+8), the same as Manila.","Shadow account":"A pretend account that follows a strategy with normalized units. No real money.","Provisional":"Passed early checks only; not yet research-qualified."};
  const term=l=>GLOSS[l]?el("abbr",{title:GLOSS[l],tabindex:"0",class:"term",text:l}):l;
  function card(title,body,extra,kind){const k=kind||KIND_BY_TITLE[title]||null;return el("section",{class:"card"+(extra?" "+extra:"")},title?el("h3",null,title," ",k?tag(k):null):null,body);}
  function kv(rows){const d=el("dl",{class:"kv"});rows.forEach(([k,v])=>d.append(el("dt",null,typeof k==="string"&&GLOSS[k]?term(k):k),el("dd",null,v)));return d;}
  function table(head,rows,cls){const t=el("table",{class:cls||""}),th=el("tr");head.forEach(h=>th.append(el("th",{text:h,scope:"col"})));t.append(el("thead",null,th));
    const tb=el("tbody");rows.forEach(r=>{const tr=el("tr");r.forEach((c,i)=>tr.append(el("td",{"data-label":head[i]||""},c)));tb.append(tr);});t.append(tb);return el("div",{class:"tablewrap"+(cls&&/cards/.test(cls)?" cardwrap":""),tabindex:"0"},t);}
  function details(title,body,open){const d=el("details",open?{open:true}:null,el("summary",{text:title}),el("div",{class:"dbody"},body));return d;}
  function note(text,tone){return el("p",{class:"note "+(tone||"")},text);}
  function raw(text){return el("pre",{class:"raw",text});}

  // ---- data layer: cached per endpoint, never shown as live once older than STALE_AFTER ------------------------------------
  const S={sum:null,lab:null,files:null,daily:null,home:null,research:null,ct:null,at:{},err:{},tab:"overview",sub:null};
  async function get(key,url,force){
    const now=Date.now()/1000;
    if(!force&&S[key]&&S.at[key]&&now-S.at[key]<60)return S[key];
    try{const r=await fetch(url,{cache:"no-store"});if(!r.ok)throw new Error(r.status===403?"Sign-in required (HTTP 403)":"HTTP "+r.status);S[key]=await r.json();S.at[key]=now;S.err[key]=null;}
    catch(e){S.err[key]=e&&e.message||"error";}
    return S[key];
  }
  const stale=key=>!S.at[key]||Date.now()/1000-S.at[key]>STALE_AFTER;
  function freshness(keys){const out=[];keys.forEach(k=>{if(S.err[k])out.push("Could not refresh "+k+" ("+S.err[k]+")"+(S[k]?"; showing the last good copy from "+ago(Date.now()/1000-S.at[k]):""));else if(S[k]&&stale(k))out.push(k+" data is "+ago(Date.now()/1000-S.at[k])+" old");});
    return out.length?el("div",{class:"banner warn",role:"status"},out.join(" · ")):null;}
  const loading=()=>el("p",{class:"note",text:"Loading…"});
  const unavailable=what=>note(what+" is unavailable right now.","warn");

  // ---- derived facts (real data only) ----------------------------------------------------------------------------------------
  function qualityMap(){const m={};((S.lab&&S.lab.quality)||[]).forEach(q=>{m[q.key]=q.report||{};});return m;}
  function streamsFor(sym){return ((S.sum&&S.sum.streams)||[]).filter(s=>s.symbol===sym);}
  function assessedAt(s){const q=((S.lab&&S.lab.quality)||[]).find(x=>x.key===s.symbol+":"+s.provider+":"+s.tf);return q&&Number.isFinite(q.bucket)?q.bucket*3600:null;}
  function qualityFor(s){return qualityMap()[s.symbol+":"+s.provider+":"+s.tf]||null;}
  function collectorTone(s,now){
    if(s.status==null)return ["No collector run yet","grey"];
    const age=s.last_success_at?now-s.last_success_at:null;
    if(s.failure_count>0&&(age===null||age>900))return ["Failing · "+clean(s.status),"red"];
    if(/^(ONLINE|CT_HISTORY_PAGE_STORED)$/.test(s.status))return [clean(s.status),"green"];
    if(/GAP/.test(s.status))return ["Source gap noted","amber"];
    if(/STALE|CLOSED/.test(s.status))return ["Stale or market closed (unverified)","amber"];
    return [clean(s.status),"amber"];
  }
  function overall(){
    const now=Date.now()/1000,reasons=[];let level="green";
    const bump=l=>{if(l==="red")level="red";else if(l==="amber"&&level!=="red")level="amber";};
    if(!S.sum){return {level:"grey",label:"Unknown",reasons:["Summary data not loaded yet."]};}
    const r=S.lab&&S.lab.runner;
    const gone=[...(((S.lab&&S.lab.unavailable)||[])),...(((S.sum&&S.sum.unavailable)||[]))];
    if(gone.length){bump("amber");reasons.push("Some data could not be read ("+[...new Set(gone)].join(", ")+"). Anything shown as unavailable is not zero.");}
    if(r&&r.classification==="DATA_UNAVAILABLE"){bump("amber");reasons.push("Research runner status unavailable: a database read failed.");}
    else if(r){if(!r.healthy){bump("red");reasons.push(r.classification&&r.classification!=="CONTINUOUS_STALE"&&r.classification!=="NEVER_STARTED"?"Research runner: "+r.label+".":"Research runner heartbeat is "+(r.ageSeconds==null?"missing":ago(r.ageSeconds))+".");}}else{bump("amber");reasons.push("Research runner status unavailable.");}
    (S.sum.streams||[]).forEach(s=>{const [t,tone]=collectorTone(s,now);if(tone==="red"){bump("red");reasons.push(clean(s.symbol)+" · "+prov(s.provider)+": "+t);}});
    (S.sum.gateway||[]).forEach(g=>{if(g.status==="OPEN"&&g.failures>0){bump("amber");reasons.push(prov(g.provider)+": circuit open ("+clean(g.reason)+"), retrying "+when(g.next_probe_at)+".");}});
    if(S.sum.budget&&S.sum.budget.level&&S.sum.budget.level!=="NORMAL"){bump("amber");reasons.push("Database read budget level: "+S.sum.budget.level+".");}
    if(S.lab&&S.lab.paused){bump("amber");reasons.push("Research is paused by the owner.");}
    if(!reasons.length)reasons.push("Runner healthy and no collector failures reported.");
    return {level,label:level==="green"?"Healthy":level==="amber"?"Needs attention":level==="red"?"Intervention may be required":"Unknown",reasons};
  }
  function demoEligible(){return ((S.lab&&S.lab.paper)||[]).filter(p=>p.demoEligible);}
  function stageCounts(){const c={};((S.lab&&S.lab.stages)||[]).forEach(s=>{const k=(STAGES[s.state]||[s.state])[0];c[k]=(c[k]||0)+1;});return c;}


  // ---- shared research data (one lazy fetch per stream, cached 60 s) --------------------------------------------------------------
  const STREAMS=[["STEP_INDEX","DERIV_PUBLIC",300,"Step Index · public Deriv · M5"],["STEP_INDEX","DERIV_CTRADER_DEMO",300,"Step Index · native cTrader · M5"],["XAUUSD","BIQUOTE_AGGREGATE",300,"XAUUSD · M5"],["XAUUSD","BIQUOTE_AGGREGATE",900,"XAUUSD · M15"],["US30","BIQUOTE_AGGREGATE",300,"US30 · M5"],["BTCUSD","BIQUOTE_AGGREGATE",300,"BTCUSD · M5"]];
  const research=(sym,prov,tf,force)=>get("r:"+sym+":"+prov+":"+tf,"/api/research?symbol="+encodeURIComponent(sym)+"&provider="+encodeURIComponent(prov)+"&tf="+tf,force);
  const fmt=(v,n=2)=>typeof v==="number"&&Number.isFinite(v)?v.toLocaleString("en-US",{minimumFractionDigits:n,maximumFractionDigits:n}):"—";
  const hm=e=>new Date(e*1000).toLocaleTimeString("en-PH",{timeZone:"Asia/Manila",hour:"2-digit",minute:"2-digit",hour12:false});
  const pj=r=>{try{return r?JSON.parse(r):null;}catch(e){return null;}};
  const post=async(url,body)=>{try{const r=await fetch(url,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});let b={};try{b=await r.json();}catch(e){}return {s:r.status,b};}catch(e){return {s:0,b:{error:"network"}};}};
  function svg(tag,attrs,label){const e=document.createElementNS("http://www.w3.org/2000/svg",tag);for(const k in attrs)e.setAttribute(k,attrs[k]);if(label!==undefined)e.textContent=label;return e;}
  // Closed-candle chart: stored bars only, a dashed marker where the stored sequence has a gap (never an invented candle).
  function drawChart(host,ohlcEl,rows,tf,limit,offset){
    host.replaceChildren();const end=Math.max(0,rows.length-offset),sl=rows.slice(Math.max(0,end-limit),end);
    if(!sl.length){host.append(note("No stored closed candles for this stream."));ohlcEl.textContent="";return;}
    const lo0=Math.min(...sl.map(r=>r.low)),hi0=Math.max(...sl.map(r=>r.high)),pad=Math.max((hi0-lo0)*.08,Math.abs(hi0)*.00001),lo=lo0-pad,hi=hi0+pad,L=14,R=765,T=16,B=300,w=(R-L)/sl.length,y=v=>T+(B-T)*(hi-v)/(hi-lo);
    const g=svg("svg",{viewBox:"0 0 850 340",role:"img","aria-label":"Stored closed candles for the selected stream, Manila time"});
    for(let j=0;j<=5;j++){const yy=T+(B-T)*j/5;g.append(svg("line",{x1:L,y1:yy,x2:R,y2:yy,class:"ax"}),svg("text",{x:R+8,y:yy+4,class:"axt"},fmt(hi-(hi-lo)*j/5)));}
    sl.forEach((r,i)=>{const x=L+w*(i+.5),up=r.close>=r.open;
      if(i&&r.epoch-sl[i-1].epoch!==tf)g.append(svg("line",{x1:x-w/2,x2:x-w/2,y1:T,y2:B,class:"gapline"}));
      g.append(svg("line",{x1:x,x2:x,y1:y(r.high),y2:y(r.low),class:up?"cu":"cd"}),svg("rect",{x:x-Math.max(1,w*.3),y:Math.min(y(r.open),y(r.close)),width:Math.max(1,w*.6),height:Math.max(1,Math.abs(y(r.open)-y(r.close))),class:up?"cu f":"cd f"}));
      if(i===0||i===sl.length-1||i%Math.max(1,Math.ceil(sl.length/5))===0)g.append(svg("text",{x:x,y:B+20,class:"axt","text-anchor":i===0?"start":i===sl.length-1?"end":"middle"},hm(r.epoch)));});
    const cross=svg("line",{y1:T,y2:B,class:"cross",visibility:"hidden"});g.append(cross);
    const show=r=>{ohlcEl.textContent=when(r.epoch)+"  ·  O "+fmt(r.open)+"  H "+fmt(r.high)+"  L "+fmt(r.low)+"  C "+fmt(r.close);};show(sl.at(-1));
    const pt=ev=>{const rc=g.getBoundingClientRect(),px=(ev.clientX-rc.left)/rc.width*850,i=Math.max(0,Math.min(sl.length-1,Math.floor((px-L)/w))),x=L+w*(i+.5);cross.setAttribute("x1",x);cross.setAttribute("x2",x);cross.setAttribute("visibility","visible");show(sl[i]);};
    g.addEventListener("pointermove",pt);g.addEventListener("pointerdown",pt);g.addEventListener("pointerleave",()=>{cross.setAttribute("visibility","hidden");show(sl.at(-1));});
    host.append(g);
  }
  function pairsEl(rows){return kv(rows.map(r=>[r[0],r[1]]));}
  function chartPanel(s){
    const box=el("div"),d=el("details",null,el("summary",null,"Price chart and technical details ",tag("live")),el("div",{class:"dbody"},box));let done=false;
    d.addEventListener("toggle",async()=>{
      if(!d.open||done)return;done=true;box.replaceChildren(loading());
      const r=await research(s.symbol,s.provider,s.tf);box.replaceChildren();
      if(!r||!r.candles){done=false;box.append(unavailable("Chart data"));if(S.err["r:"+s.symbol+":"+s.provider+":"+s.tf])box.append(note(S.err["r:"+s.symbol+":"+s.provider+":"+s.tf],"warn"));return;}
      const rows=r.candles,bars=el("select",{"aria-label":"Visible bars"},["30","60","120"].map(v=>el("option",{value:v,text:v+" bars",selected:v==="120"?true:null}))),sl=el("input",{type:"range",min:"0",max:String(Math.max(0,rows.length-30)),value:"0","aria-label":"Scroll back"}),host=el("div",{class:"chart"}),oh=el("p",{class:"note"});
      const redraw=()=>{sl.max=String(Math.max(0,rows.length-Number(bars.value)));drawChart(host,oh,rows,s.tf,Number(bars.value),Math.min(Number(sl.value),Number(sl.max)));};
      bars.addEventListener("change",()=>{sl.value="0";redraw();});sl.addEventListener("input",redraw);
      box.append(el("div",{class:"actions"},bars,el("label",{class:"muted"},"Scroll back ",sl)),host,oh,note("Time axis in Manila. Dashed vertical lines mark gaps in the stored sequence; gaps are never filled with invented candles.","muted"));redraw();
      const a=r.analysis||{};
      box.append(details("Technical observations",pairsEl([["Evidence",clean(a.status)],["Contiguous bars",String(a.contiguous??0)],["SMA 8 / 21",fmt(a.ma8)+" / "+fmt(a.ma21)],["ATR 14",fmt(a.atr14)],["20-bar support / resistance",fmt(a.support)+" / "+fmt(a.resistance)],["Alignment",clean(a.alignment)],["Regime",clean(a.regime)]])));
      const q=r.quality||{};box.append(details("Data quality of the latest stored sample",pairsEl([["Sample bars",String(q.bars??0)],["Contiguous suffix",String(q.contiguous??0)],["Observed gaps",String(q.gaps??0)],["Missing grid intervals (includes sessions)",String(q.missing??0)]])));
      if(r.crossTimeframe)box.append(details("Cross-timeframe consistency (gold)",table(["Comparable M15","Differences","Missing M5 coverage","Status"],[[String(r.crossTimeframe.matched),String(r.crossTimeframe.mismatch),String(r.crossTimeframe.unmatched),clean(r.crossTimeframe.status)]])));
      box.append(details("Provider session calendar evidence",(r.calendar||[]).length?table(["UTC date","Opening times","Closing times","Observed"],r.calendar.map(x=>{const p=pj(x.evidence_json);return [x.utc_date,(p&&p.opens||[]).join(", "),(p&&p.closes||[]).join(", "),when(x.observed_at)];})):note("No verified provider schedule received. A missing calendar does not imply a closure.","muted")));
      box.append(details("Latest closed candles",table(["Closed bar","Open","High","Low","Close"],rows.slice(-15).reverse().map(c=>[when(c.epoch),fmt(c.open),fmt(c.high),fmt(c.low),fmt(c.close)]))));
    });
    return d;
  }
  // Market news (stored high-impact USD releases): used by Markets.
  function newsCard(){
    const H=S.home,up=H&&H.next&&H.next.upcoming;
    return card("Upcoming high-impact USD releases",!(H&&H.next&&H.next.news)?unavailable("Market news"):el("div",null,note((H.next.news.total)+" events stored, "+H.next.news.withActual+" with an official actual. Consensus is frozen at release time. These move gold, US30 and Bitcoin; they do not apply to Step Index.","muted"),
      (up||[]).length?table(["Release","Event","Consensus","Previous","Actual"],up.map(e=>[when(e.release_at),e.title,e.forecast_text||"—",e.previous_text||"—",e.actual_text||"—"])):note("No upcoming high-impact release is stored.")),"newscard","live");
  }
  // Advisory Q&A (answers only from stored evidence).
  function advisoryCard(){
    const q=el("input",{type:"text",maxlength:"300",placeholder:"e.g. Is there an edge in the US30 Monday dip?","aria-label":"Question"}),m=el("select",{"aria-label":"Market"},["ALL","STEP_INDEX","XAUUSD","US30","BTCUSD"].map(v=>el("option",{value:v,text:v==="ALL"?"Any market":clean(v)}))),out=el("div");
    const ask=async()=>{if(!q.value.trim())return;out.replaceChildren(loading());try{const r=await fetch("/api/advisory/explain?q="+encodeURIComponent(q.value)+"&market="+encodeURIComponent(m.value),{cache:"no-store"});if(!r.ok)throw new Error("HTTP "+r.status);const j=await r.json();
      out.replaceChildren(...(j.answer||[]).map(t=>el("p",{text:t})),(j.evidence||[]).length?el("p",{class:"muted"},"Evidence: ",(j.evidence||[]).map(e=>e.title+(e.source?" ("+e.source+")":"")).join("; ")):null,(j.caveats||[]).length?el("ul",{class:"plain"},j.caveats.map(c=>el("li",{text:c}))):null,(j.topics||[]).length?el("p",{class:"muted"},"Topics I can explain: "+j.topics.map(t=>t.title).join("; ")):null);}catch(e){out.replaceChildren(unavailable("The advisory answer"));}};
    q.addEventListener("keydown",e=>{if(e.key==="Enter")ask();});
    return card("Ask the advisory",el("div",null,note("Answers come only from evidence Quorum has stored. This is research context, not a trade instruction.","muted"),el("div",{class:"actions"},q,m,el("button",{class:"btn",type:"button",text:"Ask",onclick:ask})),out),"","hist");
  }
  // Historical-data and trade-list importer (same verified, chunked protocol as /lab).
  const hexOf=async u=>[...new Uint8Array(await crypto.subtle.digest("SHA-256",u))].map(b=>b.toString(16).padStart(2,"0")).join("");
  const b64=u=>{let s="";for(let i=0;i<u.length;i+=8192)s+=String.fromCharCode.apply(null,u.subarray(i,i+8192));return btoa(s);};
  function importerCard(){
    const kind=el("select",{"aria-label":"File type"},[["CANDLES","Historical candle data"],["TRADES","TradingView trade list"]].map(x=>el("option",{value:x[0],text:x[1]}))),
      sym=el("select",{"aria-label":"Instrument"},["XAUUSD","US30","BTCUSD","STEP_INDEX"].map(v=>el("option",{value:v,text:clean(v)}))),
      pv=el("input",{type:"text",placeholder:"Provider label, e.g. MT5_EXPORT","aria-label":"Provider label"}),tf=el("select",{"aria-label":"Timeframe"},["M5","M15"].map(v=>el("option",{value:v,text:v}))),
      off=el("input",{type:"text",placeholder:"UTC offset of the file clock, in seconds (0 = UTC)","aria-label":"UTC offset seconds"}),pc=el("select",{"aria-label":"Price convention"},["bid","ask","mid","last","unknown"].map(v=>el("option",{value:v,text:v}))),
      file=el("input",{type:"file",accept:".csv,.txt","aria-label":"File"}),prog=el("progress",{value:"0",max:"1"}),msg=el("p",{class:"note",role:"status"}),list=el("div");
    const loadFiles=async()=>{const d=await get("files","/api/lab/files",true);list.replaceChildren(d&&d.files&&d.files.length?table(["File","Kind","Market","Provider","Pieces","Status","Reason"],d.files.map(x=>[x.filename,x.kind+(x.fixture?" (FIXTURE)":""),clean(x.symbol),x.provider,x.chunks_received+"/"+x.chunk_count,clean(x.status),x.reason?reasonText(x.reason):"—"])):note("No files uploaded yet."));};
    const go=el("button",{class:"btn",type:"button",text:"Upload file",onclick:async()=>{
      const say=t=>{msg.textContent=t;},f=file.files[0];if(!f){say("Choose a file first.");return;}
      const o=Number(off.value);if(off.value.trim()===""||!Number.isInteger(o)){say("Enter the file clock's UTC offset in seconds (0 for UTC). It is required and never guessed.");return;}
      if(!pv.value.trim()){say("Enter a provider label.");return;}
      go.disabled=true;try{
        const buf=new Uint8Array(await f.arrayBuffer()),CH=150000,count=Math.ceil(buf.length/CH),k=kind.value;
        const st=await post("/api/lab/file/start",{kind:k,filename:f.name,size:buf.length,sha256:await hexOf(buf),chunkCount:count,symbol:sym.value,provider:pv.value.trim().toUpperCase(),timeframe:k==="CANDLES"?tf.value:undefined,utcOffsetSeconds:o,priceConvention:k==="CANDLES"?pc.value:undefined});
        if(st.s>=300){say("Refused: "+(st.b.error||st.s));return;}
        if(st.b.status==="ALREADY_UPLOADED"){say("Already uploaded ("+st.b.state+").");await loadFiles();return;}
        prog.max=count;prog.value=0;
        for(let n=0;n<count;n++){const part=buf.subarray(n*CH,Math.min(buf.length,(n+1)*CH));let ok=false,last="";
          for(let a=0;a<4&&!ok;a++){const r=await post("/api/lab/file/chunk",{fileId:st.b.fileId,n:n,sha256:await hexOf(part),data:b64(part)});ok=r.s<300;last=r.b.error||r.s;if(!ok)await new Promise(res=>setTimeout(res,500*(a+1)));}
          if(!ok){say("Stopped at piece "+(n+1)+" of "+count+": "+last+". Re-select the same file and upload again; finished pieces are kept.");return;}
          prog.value=n+1;say("Sent "+(n+1)+" of "+count+" pieces");}
        const fin=await post("/api/lab/file/finish",{fileId:st.b.fileId});
        say(fin.s<300?"Uploaded. The runner will verify, parse and qualify it; the result appears in the table below.":"Not finished: "+(fin.b.error||fin.s));await loadFiles();
      }finally{go.disabled=false;}}});
    loadFiles();
    return card("Import historical candles or a TradingView trade list",el("div",null,note("Large files are sent in small verified pieces. The timezone and price convention are required and never guessed. Tick archives are imported by the runner, not uploaded here.","muted"),
      el("div",{class:"form"},el("label",null,"File type",kind),el("label",null,"Instrument",sym),el("label",null,"Provider label",pv),el("label",null,"Timeframe (candles only)",tf),el("label",null,"UTC offset (seconds)",off),el("label",null,"Price convention (candles only)",pc),el("label",null,"File (.csv or .txt)",file),go,prog,msg),list),"","live");
  }
  // Research evidence for one stream (V12 coverage, experiments, registry, lineage, learning, shadow accounts, rules): lazy and per stream.
  function evidencePanel(kinds){
    const sel=el("select",{"aria-label":"Research stream"},STREAMS.map((x,i)=>el("option",{value:String(i),text:x[3]}))),out=el("div"),
      run=async(force)=>{const x=STREAMS[Number(sel.value)];out.replaceChildren(loading());const r=await research(x[0],x[1],x[2],force);out.replaceChildren();
        if(!r){out.append(unavailable("Research evidence for this stream"));if(S.err["r:"+x[0]+":"+x[1]+":"+x[2]])out.append(note(S.err["r:"+x[0]+":"+x[1]+":"+x[2]],"warn"));return;}
        const fr=freshness(["r:"+x[0]+":"+x[1]+":"+x[2]]);if(fr)out.append(fr);kinds(out,r,x);};
    sel.addEventListener("change",()=>run(false));run(false);
    return el("div",null,el("div",{class:"actions"},el("label",{class:"muted"},"Stream ",sel),el("button",{class:"btn secondary",type:"button",text:"Reload",onclick:()=>run(true)})),out);
  }
  function v12Sections(out,r){
    const v=r.v12||{},cv=v.coverage||{},rg=v.regime||{},m15=v.m15,latest=(v.jobs||[])[0],vd=latest&&latest.decision_json?pj(latest.decision_json):null;
    out.append(details("Historical coverage (V12)",el("div",null,kv([["Stored source candles",String(cv.n??0)],["Observed span (days)",fmt(cv.observedSpanDays)],["Earliest stored",when(cv.first)],["Latest stored",when(cv.last)],["History checkpoint",clean(v.history&&v.history.status)]].concat((cv.targets||[]).map(t=>[t.days+"-day target",t.spanReached?"Span reached · coverage unverified":"Not reached"]))),note("A long calendar span does not prove continuous coverage. Targets are 30, 90 and 365 days.","muted")),true));
    out.append(details("Closed-bar regime",el("div",null,kv([["Regime",clean(rg.regime)],["Volatility",clean(rg.volatility)],["EMA20 / EMA50",fmt(rg.ema20)+" / "+fmt(rg.ema50)],["Hull 21",fmt(rg.hma)],["RSI14 (simple)",fmt(rg.rsi)],["MACD histogram",fmt(rg.hist,4)],["Confirmed M15 direction",m15?(m15.direction===1?"Up":m15.direction===-1?"Down":"Flat"):"Unavailable"]]),note("Same-source completed bars only; no future candles used.","muted"))));
    out.append(details("Exploratory experiments",el("div",null,(v.jobs||[]).length?table(["Cutoff","State","Hypotheses scored","Phase","Forward start"],v.jobs.map(j=>[when(j.cutoff),clean(j.state),String(j.progress),String(j.phase),when(j.forward_start)])):note("Waiting for 210 contiguous closed bars."),
      kv([["Latest candidate",(vd&&vd.variant&&vd.variant.id)||"—"],["Historical qualification",vd?(vd.qualified===true?"Qualified for research only":vd.qualified===false?"Rejected":"Pending"):"Pending"],["Holdout net R",fmt(vd&&vd.holdBase&&vd.holdBase.netR)],["Stressed holdout net R",fmt(vd&&vd.holdStress&&vd.holdStress.netR)],["Prospective net R",fmt(vd&&vd.forwardBase&&vd.forwardBase.netR)]]))));
    out.append(details("Strategy evidence leaderboard",(r.leaderboard||[]).length?table(["Versioned strategy","Windows","Trades","Positive windows","Net R","Stress R","Max stress drawdown","Status"],r.leaderboard.map(x=>[x.id,String(x.windows),String(x.trades),String(x.positiveWindows),fmt(x.netR),fmt(x.stressNetR),fmt(x.maxStressDrawdown*100)+"%",clean(x.status)])):note("No completed evidence yet. No strategy is certified.")));
    const st=r.statistics||{};out.append(details("Statistical audit",kv([["Status",clean(st.status)],["Completed windows",String(st.n??0)],["Variants in sample",String(st.tested??0)],["Mean net R",fmt(st.mean)],["Descriptive standard error",fmt(st.descriptiveSE)]])));
  }
  function researchSections(out,r){
    out.append(details("Strategy registry · generated rule variants",(r.registry||[]).length?table(["Strategy ID","Family","Fast / slow","Lookback","Stop / target","Regime","Registered"],r.registry.map(x=>{const v=pj(x.definition_json)||{};return [x.strategy_id,v.family,fmt(v.fast,0)+" / "+fmt(v.slow,0),fmt(v.lookback,0),fmt(v.stop)+" / "+fmt(v.target),v.regime,when(x.created_at)];})):note("No variants registered yet."),false));
    out.append(details("Research supervisor · resumable jobs",(r.jobs||[]).length?table(["Cutoff","State","Tested / total","Updated"],r.jobs.map(j=>[when(j.cutoff),clean(j.state),(pj(j.scores_json)||[]).length+" / "+(pj(j.variants_json)||[]).length,when(j.updated_at)])):note("Waiting for contiguous bars.")));
    out.append(details("Frozen research lineage",(r.trials||[]).length?table(["Frozen","Forward start","State","Adaptive","Static control"],r.trials.map(t=>{const p=pj(t.plan_json)||{};return [when(t.created_at),when(t.forward_start),clean(t.state),(p.adaptive&&(p.adaptive.variant&&p.adaptive.variant.id||p.adaptive.family))||"None",(p.control&&(p.control.variant&&p.control.variant.id||p.control.family))||"None"];})):note("No frozen trials.")));
    out.append(details("Discovery notifications",(r.discoveries||[]).length?table(["Time","Event","Evidence"],r.discoveries.map(x=>[when(x.created_at),clean(x.event_type),x.message])):note("No discovery events yet.")));
    const done=(r.trials||[]).filter(t=>t.state==="COMPLETED");
    out.append(details("Adaptive vs static control",done.length?table(["Completed","Outcome","Adaptive net R","Control net R","Adaptive drawdown","Control drawdown"],done.map(t=>{const x=pj(t.result_json)||{};return [when(t.completed_at),clean(x.outcome),fmt(x.adaptive&&x.adaptive.netR),fmt(x.control&&x.control.netR),x.adaptive?fmt(x.adaptive.drawdown*100)+"%":"—",x.control?fmt(x.control.drawdown*100)+"%":"—"];})):note("No completed comparison. A single comparison cannot establish a learning edge; nothing is promoted automatically.")));
  }
  function shadowSections(out,r){
    out.append(note("Normalized hypothetical units, not real money, lots or positions.","muted"));
    out.append(details("Persistent shadow accounts · partial exits",(r.shadow||[]).length?table(["Account","State","Equity units","Closed positions","Open position","Next bar"],r.shadow.map(x=>{const a=pj(x.account_json)||{};return [x.id,clean(x.state),fmt(a.equity),String(a.closed??0),a.position?"OPEN · "+fmt(a.position.remaining,4):"None",when(x.next_epoch)];})):note("Awaiting a genuinely future qualifying trial."),true));
    const v=r.v12||{};
    out.append(details("Source-aware risk reservation book",el("div",null,kv([["Realized normalized equity",fmt(v.portfolio&&v.portfolio.realizedEquity)],["Reserved modeled initial loss",fmt(v.portfolio&&v.portfolio.reserved,3)],["Open virtual positions",String((v.portfolio&&v.portfolio.open)??0)]]),(v.book||[]).length?table(["Market","Source","State","Open","Reserve","Equity"],v.book.map(x=>[clean(x.symbol)+" M"+x.tf/60,prov(x.provider),clean(x.state),x.open?"Yes":"No",fmt(x.riskReserve,3),fmt(x.equity)])):note("No active shared-book slot."))));
    out.append(details("Latest simulated trade evidence",(r.paper||[]).length?table(["Bar","Arm","Direction","Entry","Exit","Net R","Equity","Exit reason"],r.paper.map(p=>{const t=pj(p.evidence_json)||{};return [when(p.epoch),p.arm,t.side===1?"Long":t.side===-1?"Short":"—",fmt(t.entry),fmt(t.exit),fmt(t.netR),fmt(t.equity),clean(t.reason)];})):note("No prospective simulated trades recorded.")));
  }
  function rulesSections(out,r){
    const ru=r.rules||{};
    if(!ru.available){out.append(note("Real-rule tables are not installed.","warn"));return;}
    out.append(note("Observational signals only. They come from fixed rules whatever the data quality; they are not data-qualified, not paper tests, and cannot become a champion. A signal is not evidence of profitability.","warn"));
    out.append(details("Rule state",(ru.state||[]).length?table(["Stream","Rule","Bars","Gaps","Status","Last candle","Last signal"],ru.state.map(x=>[clean(x.symbol)+" M"+x.timeframe_seconds/60+" · "+prov(x.provider),clean(x.rule),String(x.bars),String(x.gap_count),clean(x.status),when(x.last_epoch),when(x.last_signal_epoch)])):note("Not evaluated yet."),true));
    out.append(details("Recent signals",(ru.signals||[]).length?table(["Candle","Stream","Side","Rule","Entry","Stop","First target","Timed exit"],ru.signals.map(x=>[when(x.epoch),clean(x.symbol)+" M"+x.timeframe_seconds/60,x.side>0?"Buy":"Sell",clean(x.rule),fmt(x.entry),fmt(x.stop),x.tp1>0?fmt(x.tp1):"—",x.exit_epoch?when(x.exit_epoch):"—"])):note("No signal recorded yet.")));
  }

  // ---- tabs -------------------------------------------------------------------------------------------------------------------
  async function renderOverview(root){
    root.append(loading());
    await Promise.all([get("sum","/api/app/summary"),get("lab","/api/lab/overview")]);
    root.replaceChildren();
    if(!S.sum){root.append(unavailable("Summary"));if(S.err.sum)root.append(note(S.err.sum,"warn"));return;}
    const fr=freshness(["sum","lab"]);if(fr)root.append(fr);
    const ov=overall(),now=Date.now()/1000;
    const gv=S.sum.governance&&S.sum.governance.mode;
    if(gv&&gv!=="ENFORCING")root.append(note(gv==="NOT_INITIALISED"?"Research governance is not initialised: promotion and protected-data access are refused until the governance migration is applied. Market-data collection is unaffected. Owner action: approve the additive governance migration.":"Research governance is unavailable (cannot be read): promotion and protected-data access are refused. Market-data collection is unaffected; this clears by itself when it can be read.","warn"));
    root.append(el("section",{class:"hero "+ov.level},el("div",null,el("div",{class:"eyebrow",text:"Overall system health"}),el("h2",{text:ov.label}),el("ul",{class:"plain"},ov.reasons.map(r=>el("li",{text:r})))),
      el("div",{class:"herometa"},kv([["Orders","Disabled"],["Mode","Advisory research only"],["Updated",when(S.sum.asOf)]]))));
    const grid=el("div",{class:"grid"});
    // active markets
    const rows=[];S.sum.markets.forEach(m=>streamsFor(m.symbol).forEach(s=>{const [t,tone]=collectorTone(s,now);rows.push([m.label,[prov(s.provider),isNative(s.provider)?badge("native","blue"):null],"M"+s.tf/60,s.last_candle_epoch?ago(now-s.last_candle_epoch):"—",badge(t,tone)]);}));
    grid.append(card("Active research markets",rows.length?table(["Market","Provider","TF","Last candle","Collector"],rows,"cards"):note("No enabled markets."),"span2"));
    // research activity
    const rounds=(S.sum.rounds||[]).slice(0,5);
    grid.append(card("Latest research activity",rounds.length?el("ul",{class:"plain"},rounds.map(r=>el("li",null,badge(roundLabel(r)[0],roundLabel(r)[1])," ",clean(r.symbol||"—")+" · "+prov(r.provider)+" · "+ago(now-r.at)))):note("No research rounds recorded yet.")));
    // qualified datasets
    const q=(S.lab&&S.lab.quality)||[],ok=q.filter(x=>x.report&&x.report.verdict==="QUALIFIED"),tail=q.filter(x=>x.report&&x.report.verdict==="QUALIFIED_TAIL_ONLY");
    grid.append(card("Qualified datasets",el("div",null,kv([["Fully qualified",ok.length+" of "+q.length],["Clean recent stretch only",String(tail.length)]]),ok.length?el("ul",{class:"plain"},ok.map(x=>el("li",{text:x.key.replace(/:/g," · ")+" · "+num(x.report.qualified_bars)+" qualified candles"}))):note("No dataset has reached the 1,000-qualified-candle bar yet.","warn"))));
    // strategies
    const sc=stageCounts(),de=demoEligible();
    grid.append(card("Strategies",el("div",null,kv([["Demo-eligible",de.length?String(de.length):"None"],["Research-qualified",String(sc["Research-qualified"]||0)+(sc["Research-qualified · paper testing"]?" (+"+sc["Research-qualified · paper testing"]+" paper testing)":"")],["Provisional",String(sc.Provisional||0)],["Rejected",String(sc.Rejected||0)]]),note("Rejected strategies are never promoted. Demo-eligible only means a human may consider a supervised demo test.",""))));
    // providers
    const pv=[];(S.sum.gateway||[]).forEach(g=>pv.push([prov(g.provider),isNative(g.provider)?badge("native","blue"):badge("public","grey"),badge(g.status==="CLOSED"?"Healthy":"Circuit "+clean(g.status),g.status==="CLOSED"?"green":"amber"),g.failures?g.failures+" recent failures":"No failures"]));
    grid.append(card("Native and public provider status",el("div",null,pv.length?table(["Provider","Kind","Gateway","Failures"],pv):note("No provider gateway rows."),note("Native cTrader and public Deriv are tracked separately and are never merged. Their identity is unverified and they are known to differ."))));
    // pending
    grid.append(card("Important pending requirements",el("div",null,note("Tracked in the completion ledger (not live measurements).","muted"),el("ul",{class:"plain"},TRACKED.map(t=>el("li",null,el("strong",{text:t[0]+": "}),t[1]))))));
    // owner actions
    const act=[];
    if(S.lab&&S.lab.paused)act.push("Research is paused. Resume it from Strategy Lab when ready.");
    if(S.lab&&S.lab.email&&S.lab.email.configured===false)act.push("Email delivery is not configured.");
    ((S.sum.gateway)||[]).forEach(g=>{if(g.status==="OPEN"&&g.failures>=3)act.push(prov(g.provider)+" has failed "+g.failures+" times; check System → Data collectors.");});
    if(S.sum.ctrader&&S.sum.ctrader.status!=="VIEW_ONLY_DEMO_VERIFIED")act.push("Reconnect cTrader from System → cTrader Open API.");
    grid.append(card("Owner actions",act.length?el("ul",{class:"plain"},act.map(a=>el("li",{text:a}))):note("No owner action is required right now.","good")));
    grid.append(card("Next scheduled research",kv([["Next daily round","from "+utc(S.sum.next.dailyResearchRoundAt)+" ("+when(S.sum.next.dailyResearchRoundAt)+")"],["Runner",S.lab&&S.lab.runner?(S.lab.runner.healthy?"Healthy, heartbeat "+ago(S.lab.runner.ageSeconds):"Not healthy"):"—"]])));
    // discoveries
    const rj=(S.sum.rejections||[]).slice(0,4);
    grid.append(card("Recent discoveries",el("div",null,note("No strategy has passed every gate. Most days nothing qualifies; that is the filters working.","muted"),rj.length?el("ul",{class:"plain"},rj.map(r=>el("li",null,el("strong",{text:num(r.n)+"× "}),reasonText(r.reason)))):null)));
    // reports
    const em=S.lab&&S.lab.email;
    grid.append(card("Daily report delivery",em?kv([["Email",em.configured===null?"Not reported yet":em.configured?"Configured":"Not configured"],["Last delivered",em.lastDelivered?when(em.lastDelivered.deliveredAt):"Nothing delivered yet"],["Last error",em.lastError?clean(em.lastError.error):"None"]]):unavailable("Delivery status")));
    root.append(grid);
  }
  function roundLabel(r){
    if(r.status==="REJECTED")return ["Rejected","red"];
    if(r.status==="DATA_NOT_QUALIFIED")return ["Data not qualified","amber"];
    if(r.status==="AWAITING_FRESH_HOLDOUT")return ["Awaiting fresh data","amber"];
    if(r.status==="NO_CANDIDATE"||r.status==="FAMILY_EXHAUSTED")return ["No candidate","grey"];
    if(r.status==="INSTRUMENT_METADATA_REQUIRED")return ["Needs metadata","amber"];
    return [clean(r.status||r.state),"grey"];
  }

  async function renderMarkets(root,sub){
    root.append(loading());
    await Promise.all([get("sum","/api/app/summary"),get("lab","/api/lab/overview"),get("home","/api/home")]);
    root.replaceChildren();
    if(!S.sum){root.append(unavailable("Market data"));return;}
    const fr=freshness(["sum","lab"]);if(fr)root.append(fr);
    root.append(note("Stored candles are every candle held in the database. Qualified candles are only the clean, gap-free recent stretch that research may use (1,000 required). They are different numbers by design.","muted"));
    const now=Date.now()/1000,grid=el("div",{class:"grid wide"});
    S.sum.markets.forEach(m=>{
      const st=streamsFor(m.symbol);
      const body=el("div");
      if(!st.length)body.append(note("No enabled stream."));
      st.forEach(s=>body.append(streamBlock(s,now)));
      const d=el("details",{class:"market",open:sub===m.symbol||null},el("summary",null,el("strong",{text:m.label}),sessionBadge(st,now)),el("div",{class:"dbody"},body));
      d.firstChild.addEventListener("click",()=>{d.dataset.u="1";});d.addEventListener("toggle",()=>{if(d.open&&d.dataset.u)setRoute("markets",m.symbol,true);});
      grid.append(d);
    });
    root.append(grid);
    root.append(newsCard());
  }
  // Historical failures are evidence, not current health: the runner heartbeat and collectors above say how the system is now.
  function deadBlock(){
    const d=S.sum&&S.sum.deadJobs;if(!d)return null;
    if(!d.length)return note("No job has permanently failed.","muted");
    return el("div",null,el("h4",{text:"Historical failures (kept as evidence)"}),
      note("These jobs used up their retries in the past. They do not affect current health, and they are not retried or deleted so the record stays intact.","muted"),
      table(["When","Job","Dataset","Why it failed","Owner action"],d.map(j=>[when(j.at),clean(j.kind)+" · "+j.attempts+" attempts",clean(j.symbol||"—")+" · "+prov(j.provider)+(j.tf?" · M"+j.tf/60:""),el("span",null,j.note," ",el("code",{text:j.error})),j.action]),"cards"));
  }
  function sessionBadge(st,now){
    const q=st.map(qualityFor).find(Boolean);if(!st.length)return badge("No stream","grey");
    const newest=Math.max(...st.map(s=>s.last_candle_epoch||0));const age=now-newest;
    const cal=q&&q.calendar&&!/^none/.test(q.calendar)?q.calendar:null;
    if(age<900)return badge("Trading · data live","green");
    return badge(cal?"Closed or stale · "+ago(age):"Stale · "+ago(age),"amber");
  }
  function streamBlock(s,now){
    const q=qualityFor(s),[ct,tone]=collectorTone(s,now),min=(q&&q.min_qualified_bars)||1000;
    const native=isNative(s.provider);
    const b=el("div",{class:"stream"+(native?" native":"")});
    b.append(el("div",{class:"streamhead"},el("strong",{text:prov(s.provider)+" · M"+s.tf/60}),native?badge("NATIVE cTrader","blue"):badge("Public / aggregated","grey"),badge(ct,tone)));
    const qual=q?q.qualified_bars:null;
    const st=s.stored,at=assessedAt(s);
    const storedTxt=q?num(q.bars):st?(st.capped?num(st.n)+"+ (newest "+num(st.n)+" counted; refreshed every 15 min)":num(st.n)+" (counted "+ago(now-st.at)+")"):"Not available yet";
    const qualTxt=q?num(qual)+" of "+num(min)+" required":"Assessment pending. The research runner has not assessed this live stream yet. That does not mean data is missing: the stored candles above are real.";
    b.append(kv([["Latest candle",s.last_candle_epoch?utc(s.last_candle_epoch)+" · "+ago(now-s.last_candle_epoch):"—"],
      ["Stored candles",storedTxt],
      ["Qualified candles",qualTxt],
      ["Last assessed",q?(at?utc(at)+" · "+ago(now-at):"—"):"No assessment yet"],
      ["Qualification",q?el("span",null,badge(clean(q.verdict),q.verdict==="QUALIFIED"?"green":q.verdict==="QUALIFIED_TAIL_ONLY"?"amber":"red")," ",reasonText(q.reason)):badge("Pending","grey")],
      ["Data freshness",q&&q.age_seconds!=null?"Assessment saw the last candle "+ago(q.age_seconds)+" before it ran":"—"],
      ["Research eligibility",q&&q.verdict==="QUALIFIED"?"Eligible":q?"Not eligible yet: "+reasonText(q.reason):"Not eligible until assessed"],
      ["Broker verification","Not verified (no verified broker metadata attached)"]]));
    if(q){const pct=Math.max(0,Math.min(100,Math.round(100*(qual||0)/min)));
      b.append(el("div",{class:"progress",role:"progressbar","aria-valuemin":"0","aria-valuemax":String(min),"aria-valuenow":String(qual||0),"aria-label":"Qualified candles"},el("span",{style:"width:"+pct+"%"})),el("small",{class:"muted",text:pct+"% of the qualification minimum"}));}
    const gaps=(q&&q.gaps)||[];
    const gd=gaps.length?table(["From","To","Missing","Classification"],gaps.slice(0,40).map(g=>[utc(g.from),utc(g.to),num(g.bars)+" candles",el("span",null,badge(clean(g.class),g.class==="UNEXPLAINED_MISSING"?"amber":"grey")," ",(S.sum.gapClasses||{})[g.class]||""),])):note("No historical gaps recorded.");
    b.append(details("Historical gaps ("+(q?q.gap_total:0)+")",gd));
    b.append(details("Technical details",el("div",null,kv([["Collector status",clean(s.status)],["Last success",when(s.last_success_at)],["Consecutive failures",String(s.failure_count||0)],["Calendar",q?q.calendar:"—"]]),q?raw(JSON.stringify({classes:q.classes,first:q.first,last:q.last,unresolved_total:q.unresolved_total},null,1)):null)));
    b.append(chartPanel(s));
    if(native)b.append(note("Native cTrader candles are kept separate from the public Deriv feed. 301 of 301 overlapping desktop candles matched, which is scoped evidence, not proof the feeds are identical.","muted"));
    return b;
  }

  async function renderDiscovery(root,sub){
    root.append(loading());
    await Promise.all([get("sum","/api/app/summary"),get("lab","/api/lab/overview")]);
    root.replaceChildren();
    if(!S.sum||!S.sum.rounds){root.append(unavailable("Discovery results"));return;}
    const fr=freshness(["sum","lab"]);if(fr)root.append(fr);
    root.append(card("How to read this",el("ul",{class:"plain"},[
      ["Rejected","did not pass the research gates and is never promoted.","red"],["Provisional","passed early checks only.","amber"],["Research-qualified","passed training, holdout, stress and regime gates on history. This is not a profit claim.","blue"],["Demo-eligible","enough forward paper trades; a human may still choose to review it.","green"]].map(x=>el("li",null,badge(x[0],x[2])," ",x[1])))));
    const sc=stageCounts(),de=demoEligible();
    root.append(card("Strategy stages",kv([["Demo-eligible",de.length?String(de.length):"None"],["Research-qualified",String((sc["Research-qualified"]||0)+(sc["Research-qualified · paper testing"]||0))],["Provisional",String(sc.Provisional||0)],["Rejected",String(sc.Rejected||0)]])));
    const rows=S.sum.rounds.map(r=>{const [l,t]=roundLabel(r);return [when(r.at),r.kind==="DISCOVERY_ROUND"?"Discovery":"Research",clean(r.symbol||"—")+" · "+prov(r.provider),badge(l,t),r.candidates!=null?num(r.candidates):"—",r.neighbours||"—",reasonText(r.reason||r.status),
      details("Diagnostic details",el("div",null,kv([["Original code",String(r.reason||r.status||"—")],["Execution",String(r.execution||"—")],["Candidates screened",r.screened==null?"—":String(r.screened)],["Rejected on training",r.trainRejections?Object.entries(r.trainRejections).map(([k,v])=>k+": "+v).join(", "):"—"],["Data load error",r.loadError||"None"]]),raw(r.raw)))];});
    root.append(card("Discovery and research rounds",table(["When","Kind","Dataset","Outcome","Candidates tested","Neighbours positive","What it means","Details"],rows,"cards")));
    const rj=(S.sum.rejections||[]);
    root.append(card("Why candidates were rejected",rj.length?table(["Count","Plain-language reason","Code"],rj.map(r=>[num(r.n),reasonText(r.reason),el("code",{text:r.reason})])):note("No rejections recorded.")));
    const exp=(S.lab&&S.lab.experiments)||[];
    root.append(card("Recent experiments and robustness checks",exp.length?table(["When","Kind","Outcome","Details"],exp.slice(0,15).map(e=>[when(e.at),clean(e.kind),clean(e.outcome),details("Details",raw(JSON.stringify(e.detail,null,1)||""))])):note("No experiments recorded.")));
    const el2=el("div");
    el2.append(note("Strategies eligible for export are downloaded from Strategy Lab. No strategy is currently demo-eligible unless listed above."));
    root.append(advisoryCard());
    root.append(card("Research coverage, regime and experiments (V12)",evidencePanel(v12Sections),"","live"));
    root.append(card("Research registry, lineage and comparisons",evidencePanel(researchSections),"","hist"));
    root.append(card("Qualified and eligible strategies",de.length?table(["Strategy","Market","State"],de.map(p=>[p.artifact_id.slice(0,12),p.symbol,"Eligible for human review of a supervised demo test; not a trade instruction."])):el2));
  }

  async function renderLab(root,sub){
    root.append(loading());
    await Promise.all([get("lab","/api/lab/overview"),get("home","/api/home")]);
    root.replaceChildren();
    const L=S.lab;if(!L){root.append(unavailable("Strategy Lab"));return;}
    const fr=freshness(["lab"]);if(fr)root.append(fr);
    root.append(card("How the Strategy Lab works",el("ol",{class:"plain steps"},[
      "Upload the original TradingView strategy source (Pine). Quorum validates it and stores an unchanged copy.",
      "Quorum checks the data it needs is qualified and that the instrument details (such as tick size) are known.",
      "It backtests on training data only, then stress-tests nearby settings and costs.",
      "Only survivors get one fresh holdout test (it must also pass the multiple-testing policy qp-3, which counts every holdout look on that market across all engines) and then forward paper testing. Both metadata scenarios stay training-only and unverified until the broker is verified.",
      "Nothing here changes your original strategy or places an order."].map(t=>el("li",{text:t})))));
    const blockers=((S.sum&&S.sum.rounds)||[]).filter(r=>r.status==="INSTRUMENT_METADATA_REQUIRED");
    root.append(card("Required metadata and blockers",blockers.length?el("ul",{class:"plain"},blockers.slice(0,3).map(b=>el("li",null,badge("Blocked","amber")," ",reasonText(b.status)+" ("+when(b.at)+")"))):note("No strategy is currently blocked on missing metadata.")));
    // upload
    const fn=el("input",{id:"u-fn",type:"text",placeholder:"strategy.pine","aria-label":"File name"}),sym=el("select",{id:"u-sym","aria-label":"Instrument"},["XAUUSD","US30","BTCUSD","STEP_INDEX"].map(s=>el("option",{value:s,text:clean(s)}))),
      tf=el("select",{id:"u-tf","aria-label":"Timeframe"},[["300","M5"],["900","M15"]].map(x=>el("option",{value:x[0],text:x[1]}))),src=el("textarea",{id:"u-src",rows:"8",placeholder:"Paste the Pine source here","aria-label":"Pine source"}),msg=el("p",{class:"note",id:"u-msg",role:"status"});
    const up=el("button",{class:"btn",text:"Validate and store",onclick:async()=>{up.disabled=true;msg.textContent="Uploading…";try{const r=await fetch("/api/lab/upload",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({filename:fn.value,symbol:sym.value,timeframe:Number(tf.value),source:src.value})});const j=await r.json().catch(()=>({}));msg.textContent=r.ok?"Accepted. Validation will appear under 'Uploads and validation' after the runner processes it.":"Refused: "+(j.error||r.status);S.at.lab=0;}catch(e){msg.textContent="Upload failed.";}up.disabled=false;}});
    root.append(card("Upload a strategy",el("div",{class:"form"},el("label",null,"File name",fn),el("label",null,"Instrument",sym),el("label",null,"Timeframe",tf),el("label",null,"Pine source",src),up,msg)));
    // library
    const lib=L.strategies||[];
    root.append(card("Strategy library",lib.length?table(["Strategy","Market","Stage","Lineage","Original SHA-256","Uploaded","Actions"],lib.map(s=>{const st=STAGES[s.state]||[clean(s.state),"grey"];const ln=s.lineage;return [s.filename,clean(s.symbol),badge(st[0],st[1]),ln?(ln.relation==="SEMANTIC_MATCH"?badge("Shared lineage","amber"):badge("Own lineage","grey")):badge("Not registered","grey"),el("code",{text:s.source_sha256.slice(0,12)}),when(s.uploaded_at),el("span",{class:"actions"},el("button",{class:"link",text:"History",onclick:()=>showStrategy(s.artifact_id)}),el("a",{class:"link",href:"/api/lab/export?id="+s.artifact_id,download:"",text:"Export for cTrader/TradingView"}))];})):note("No strategies uploaded yet."),"strategies"));
    root.append(el("div",{id:"strategy-detail"}));
    // uploads
    root.append(card("Uploads and validation",(L.uploads||[]).length?table(["File","Market","Status","Reason","When"],L.uploads.map(u=>[u.filename,clean(u.symbol),badge(clean(u.status),/ACCEPT|VALID/.test(u.status)?"green":"amber"),u.reason?reasonText(u.reason):"—",when(u.uploaded_at)])):note("No uploads yet.")));
    // experiments / scenario A/B
    const ex=L.experiments||[];
    root.append(card("Experiments, parameter research and Scenario A/B sensitivity",ex.length?table(["When","Kind","Outcome","Details"],ex.slice(0,20).map(e=>[when(e.at),clean(e.kind),clean(e.outcome),details("Details",raw(JSON.stringify(e.detail,null,1)||""))])):note("No experiments recorded.")));
    // paper
    root.append(card("Prospective paper testing",(L.paper||[]).length?table(["Strategy","Market","State","Trades","Note"],L.paper.map(p=>[p.artifact_id.slice(0,12),p.symbol,badge(clean(p.state),p.demoEligible?"green":"blue"),String(p.trades),p.note||clean(p.reason)])):note("No strategy is in forward paper testing.")));
    root.append(card("Rejected history",(L.rejected||[]).length?table(["When","Strategy","Reason"],L.rejected.slice(0,25).map(r=>[when(r.at),r.artifact_id.slice(0,12),el("span",null,reasonText(r.reason)," ",el("code",{text:r.reason}))])):note("Nothing rejected yet.")));
    // control + data import map
    const ctl=el("div",{class:"actions"},el("button",{class:"btn secondary",text:L.paused?"Resume research":"Pause research",onclick:async()=>{await fetch("/api/lab/control",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({action:L.paused?"resume":"pause"})});S.at.lab=0;route();}}),
      el("a",{class:"btn secondary",href:"/lab",text:"Open the classic /lab page"}));
    root.append(card("Research control",el("div",null,ctl,note("Pausing stops new research jobs from being leased. It never touches collection or stored evidence.","muted")),"","live"));
    root.append(importerCard());
    // library of researched ideas from /api/home
    const H=S.home;
    root.append(card("Researched strategy ideas (market advisory)",H?table(["Idea","Market","Status","Verdict"],(H.strategies||[]).map(x=>[x.name,clean(x.market),clean(x.status),x.verdict])):unavailable("Advisory library")));
  }
  async function showStrategy(id){
    const box=$("strategy-detail");box.replaceChildren(loading());
    try{const r=await fetch("/api/lab/strategy?id="+encodeURIComponent(id));if(!r.ok)throw new Error("HTTP "+r.status);const d=await r.json();
      box.replaceChildren(card("Strategy history · "+id.slice(0,12),el("div",null,kv([["Original SHA-256",d.original?d.original.sha256:"n/a"],["Uploaded",d.original?when(d.original.uploadedAt):"—"],["Versions",String((d.versions||[]).length)]]),table(["When","Stage","Evidence"],(d.history||[]).map(h=>[when(h.at),clean(h.state),details("Evidence",raw(JSON.stringify(h.evidence,null,1)||""))])))));}
    catch(e){box.replaceChildren(unavailable("Strategy history"));}
  }

  // MTF Scalper research: paper tests ported from the owner's MTF Scalper study (cloud/vta.mjs). Paper only.
  async function renderMtf(root){
    root.append(loading());
    await get("mtf","/api/app/mtf");
    root.replaceChildren();
    const M=S.mtf;
    if(!M||!Array.isArray(M.tests)){root.append(unavailable("MTF Scalper research"));if(S.err.mtf)root.append(note(S.err.mtf,"warn"));return;}
    const fr=freshness(["mtf"]);if(fr)root.append(fr);
    const money=v=>Number.isFinite(v)?(v>=0?"+$":"-$")+Math.abs(v).toFixed(2):"—",rr=v=>Number.isFinite(v)?(v>=0?"+":"")+v.toFixed(2)+"R":"—";
    const tot=x=>x&&x.trades?x.trades+(x.trades===1?" trade · ":" trades · ")+x.wins+(x.wins===1?" win · ":" wins · ")+rr(x.netR)+" · "+money(x.netUsd):"None yet";
    const STATE={EVALUATED:["Running","green"],OUT_OF_WINDOW:["Waiting for its window","grey"],WARMING_UP:["Warming up","amber"]};
    root.append(card("About these tests",el("div",null,
      note("Paper tests from your MTF Scalper research: four gold (XAUUSD) tests and two US30 tests, run online by Quorum on its own candles. Gold: entry at the signal candle's close, stop checked before target, $0.25 cost per trade, 0.01 lot ($1 per $1 move). No orders are ever placed.","muted"),
      note("Live only: a trade is opened only when its signal candle has just closed (within 15 minutes for M5, 20 for M15). Signals found later, after an outage or a late feed, are never filled in afterwards.","muted"),
      note("Judge each test only after 15 to 30 closed trades, and compare it with its backtest line. Do not change the rules while a test is running.","muted")),"span2","live"));
    const warns=(x)=>{const w=[];if(x.integrity)w.push(note("Integrity warning: "+clean(x.integrity.kind||"UNKNOWN")+". This test's evidence is unreliable and is excluded from any promotion. The recorded trades are not rewritten.","warn"));
      if(x.evaluationError)w.push(note("Evaluation problem: "+clean(x.evaluationError.kind||"EVALUATION_FAILED")+" (it retries automatically; shown until the next success).","warn"));
      if(x.openCount>1)w.push(note(x.openCount+" paper trades are open for this test; the newest is shown.","muted"));return w;};
    for(const x of M.tests){
      const st=x.status&&STATE[x.status.status]||["Not evaluated yet","grey"],o=x.open;
      if(x.kind==="points"){const p=v=>(v>=0?"+":"")+v.toFixed(1)+" pts",a=x.all||{};
        root.append(card(x.label+" · M5",el("div",null,
          note(x.rule==="us30_stretch_fade"?"At each day's close (22:00 UTC futures day): if US30 is 2 standard deviations above its 20-day average, sell; if 2 below, buy. Exit at the next day's close. No stop and no target, as tested. Results are in index points after a 3-point cost.":"Buy US30 at the 16:00 New York close and sell at the next weekday's 09:30 New York open. No stop and no target, as tested. Results are in index points after a 3-point cost.","muted"),
          kv([["Status",badge(st[0],st[1])],["Last candle checked",x.status?when(x.status.last):"—"],["Last entry",x.status&&x.status.lastSignal?when(x.status.lastSignal):"None yet"],
            [x.rule==="us30_stretch_fade"?"All trades":"All nights",a.trades?a.trades+(x.rule==="us30_stretch_fade"?(a.trades===1?" trade · ":" trades · ")+a.wins+" won · ":(a.trades===1?" night · ":" nights · ")+a.wins+" up · ")+p(a.netPoints)+" · "+(a.netPct>=0?"+":"")+a.netPct.toFixed(2)+"%":"None yet"],
            ["Open paper trade",o?(o.side<0?"SELL ":"BUY ")+o.entry.toFixed(1)+" · since "+when(o.entry_epoch):"None"]]),
          (x.recent||[]).length?table(["Entry","Exit","Result"],x.recent.map(t=>[when(t.entry_epoch),when(t.exit_epoch),p(t.r)])):note("No closed paper trade yet."),
          ...warns(x),note("Backtest: "+x.backtest,"muted"),note("Exploratory paper test: it can never become a demo-eligibility candidate.","muted")),"","live"));continue;}
      root.append(card(x.label+" · M"+x.timeframe/60,el("div",null,
        kv([["Status",badge(st[0],st[1])],["Last candle checked",x.status?when(x.status.last):"—"],["Last signal",x.status&&x.status.lastSignal?when(x.status.lastSignal):"None yet"],
          ["Within your $9 risk cap",tot(x.withinCap)],["All trades",tot(x.all)],
          ["Open paper trade",o?(o.side>0?"BUY ":"SELL ")+o.entry.toFixed(2)+" · SL "+o.stop.toFixed(2)+" · TP "+o.target.toFixed(2)+" · risk $"+o.risk_usd.toFixed(2)+" · since "+when(o.entry_epoch):"None"]]),
        (x.recent||[]).length?table(["Entry","Side","Exit","Result"],x.recent.map(t=>[when(t.entry_epoch),t.side>0?"Buy":"Sell",clean(t.status)+" · "+when(t.exit_epoch),rr(t.r)+" · "+money(t.pnl_usd)+(t.fits_cap?"":" (over cap)")])):note("No closed paper trade yet."),
        ...warns(x),note("Backtest: "+x.backtest,"muted"),note("Exploratory paper test: it can never become a demo-eligibility candidate.","muted")),"","live"));
    }
  }
  async function renderReports(root){
    root.append(loading());
    await Promise.all([get("sum","/api/app/summary"),get("lab","/api/lab/overview"),get("daily","/api/lab/report/daily"),get("files","/api/lab/files")]);
    root.replaceChildren();
    const fr=freshness(["sum","lab","daily"]);if(fr)root.append(fr);
    const D=S.daily;
    root.append(card("Daily research report",D?el("div",null,kv([["Generated",when(D.asOf)],["Orders","Disabled"]]),table(["Stage","Strategies"],Object.entries(D.strategiesByStage||{}).map(([k,v])=>[(STAGES[k]||[clean(k)])[0]+" ("+clean(k)+")",String(v)])),(D.topRejections||[]).length?el("ul",{class:"plain"},D.topRejections.map(r=>el("li",null,el("strong",{text:num(r.n)+"× "}),reasonText(r.reason)))):null,note(D.note,"muted")):unavailable("Daily report")));
    const em=S.lab&&S.lab.email;
    root.append(card("Notification and email delivery",em?el("div",null,kv([["Configured",em.configured===null?"Not reported yet":em.configured?"Yes":"No"],["Settings last checked",em.checkedAt?when(em.checkedAt)+(em.stale?" (stale)":""):"—"],["Last delivered",em.lastDelivered?when(em.lastDelivered.deliveredAt):"Nothing delivered yet"],["Last test",em.lastTest?when(em.lastTest.createdAt)+" · "+clean(em.lastTest.status):"No test sent"]]),note(em.configuredNote,em.configured?"good":"warn"),
      (em.recent||[]).length?table(["Queued","Kind","Status","Attempts","Error"],em.recent.map(r=>[when(r.createdAt),clean(r.kind),badge(clean(r.status),r.status==="DELIVERED"?"green":"amber"),String(r.attempts),r.error?clean(r.error):"—"])):null,
      el("button",{class:"btn secondary",text:"Send a test notification",onclick:async()=>{await fetch("/api/lab/outbox/test",{method:"POST",headers:{"Content-Type":"application/json"},body:"{}"});S.at.lab=0;route();}}),note("A test counts as delivered only once you actually receive it.","muted")):unavailable("Delivery status")));
    const rounds=(S.sum&&S.sum.rounds)||[];
    root.append(card("Discovery results and research history",rounds.length?table(["When","Kind","Dataset","Outcome","Explanation"],rounds.map(r=>{const [l,t]=roundLabel(r);return [when(r.at),r.kind==="DISCOVERY_ROUND"?"Discovery":"Research",clean(r.symbol||"—")+" · "+prov(r.provider),badge(l,t),reasonText(r.reason||r.status)];})):note("No rounds recorded.")));
    const q=(S.lab&&S.lab.quality)||[];
    root.append(card("Dataset quality reports",q.length?table(["Dataset","Stored","Qualified","Verdict","Reason"],q.map(x=>[x.key.replace(/:/g," · "),num(x.report.bars),num(x.report.qualified_bars)+" / "+num(x.report.min_qualified_bars),badge(clean(x.report.verdict),x.report.verdict==="QUALIFIED"?"green":x.report.verdict==="QUALIFIED_TAIL_ONLY"?"amber":"red"),reasonText(x.report.reason)])):note("No quality reports yet.")));
    const ds=(S.lab&&S.lab.datasets)||[];
    root.append(card("Imported datasets",ds.length?table(["Dataset","Provider","Candles","Imported","Identity"],ds.map(d=>[clean(d.symbol)+" M"+d.timeframe_seconds/60,prov(d.provider),num(d.bars),when(d.imported_at),el("code",{text:d.dataset_id.slice(0,12)})])):note("No imported datasets.")));
    root.append(card("Operational acceptance report",note("The operational acceptance ledger is maintained in the repository (docs/COMPLETION_LEDGER.md). It is not served by this app, so nothing is shown here rather than a summary that could drift from it.","muted")));
  }

  async function renderSystem(root,sub){
    root.append(loading());
    await Promise.all([get("sum","/api/app/summary"),get("lab","/api/lab/overview"),get("ct","/api/ctrader/status")]);
    root.replaceChildren();
    if(!S.sum){root.append(unavailable("System data"));return;}
    const fr=freshness(["sum","lab"]);if(fr)root.append(fr);
    const now=Date.now()/1000,sec=(id,title,body,open)=>{const d=el("details",{class:"sec",id:"sys-"+id,open:(sub===id||open)||null},el("summary",{text:title,onclick:()=>{d.dataset.u="1";}}),el("div",{class:"dbody"},body));d.addEventListener("toggle",()=>{if(d.open&&d.dataset.u&&sub!==id)setRoute("system",id,true);});return d;};
    root.append(sec("legacy","Previous dashboards",el("div",null,el("p",{class:"note",text:"The earlier pages are kept as fallbacks. They read the same data and nothing here depends on them."}),el("ul",{class:"plain"},[["/dashboard/home","Previous home dashboard"],["/dashboard/classic","Classic dashboard: all operational detail, collector and runner health, cTrader connection"],["/advisory","Advisory: questions and plain-language explanations"],["/lab","Strategy lab: uploads, evidence and exports"]].map(x=>el("li",null,el("a",{class:"link",href:x[0],text:x[0]})," ",el("span",{class:"muted",text:x[1]}))))),false));
    // broker connections
    root.append(sec("broker","Broker connections",el("div",null,kv([["Deriv cTrader demo (native)",S.sum.ctrader?badge(S.sum.ctrader.status==="VIEW_ONLY_DEMO_VERIFIED"?"Connected · view-only demo":clean(S.sum.ctrader.status),S.sum.ctrader.status==="VIEW_ONLY_DEMO_VERIFIED"?"green":"amber"):badge("Not connected","grey")],["Deriv public feed","Read-only market data"],["Biquote aggregated feed","Read-only market data"],["Exness","No connection; specifications pending verification"],["Trading","Disabled"]]))));
    // cTrader
    const ctStatus=S.ct&&S.ct.status;const row=(S.sum.streams||[]).find(s=>s.provider==="DERIV_CTRADER_DEMO");
    const msg=el("p",{class:"note",id:"ct-msg",role:"status"});
    const CT_OK="https://id.ctrader.com/my/settings/openapi/grantingaccess/";
    const btn=el("button",{class:"btn",text:"Connect cTrader",disabled:!["AWAITING_OWNER_CONSENT","REAUTHORIZATION_REQUIRED"].includes(ctStatus),onclick:async()=>{btn.disabled=true;try{const r=await fetch("/api/ctrader/start",{method:"POST",cache:"no-store",redirect:"error",headers:{"X-Quorum-CT-Start":"1"}});const j=r.ok?await r.json():null;if(!j||typeof j.consent_url!=="string"||!j.consent_url.startsWith(CT_OK))throw new Error("cTrader authorization could not be started.");window.location.assign(j.consent_url);}catch(e){msg.textContent=e.message||"cTrader authorization could not be started.";btn.disabled=false;}}});
    root.append(sec("ctrader","cTrader Open API",el("div",null,kv([["Status",ctStatus?clean(ctStatus):S.err.ct?"Unavailable":"—"],["Scope","View only · demo only"],["Collection",row?(row.status?"Enabled · "+clean(row.status):"Enabled · no run yet"):"Not enabled"],["Trading","Disabled"],["Last collected candle",row&&row.last_candle_epoch?utc(row.last_candle_epoch):"—"]]),el("div",{class:"actions"},btn),msg,note("Opens Spotware's consent page for view-only access to one Deriv demo account. No trading permission and no live account. Tokens and account identifiers are never shown here.","muted"))));
    // collectors
    root.append(sec("collectors","Data collectors",el("div",null,table(["Market","Provider","TF","Status","Last success","Failures"],(S.sum.streams||[]).map(s=>{const [t,tone]=collectorTone(s,now);return [clean(s.symbol),el("span",null,prov(s.provider)," ",isNative(s.provider)?badge("native","blue"):null),"M"+s.tf/60,badge(t,tone),when(s.last_success_at),String(s.failure_count||0)];})),
      note("Provider gateways"),table(["Provider","State","Reason","Failures","Next attempt"],(S.sum.gateway||[]).map(g=>[prov(g.provider),badge(g.status==="CLOSED"?"Healthy":clean(g.status),g.status==="CLOSED"?"green":"amber"),clean(g.reason),String(g.failures),g.next_probe_at>now?when(g.next_probe_at):"Due"]))),true));
    // runner
    const R=S.lab&&S.lab.runner,J=(S.lab&&S.lab.jobs)||{};
    root.append(sec("runner","Research runner",R?el("div",null,kv([["Runner state",R.healthy===null?badge(R.label||"Unavailable","amber"):R.healthy?badge(R.label||"Healthy","green"):badge(R.label||"Not healthy","red")],R.detail&&R.detail.intervalSeconds?["Schedule","every "+Math.round(R.detail.intervalSeconds/3600*10)/10+" h · last started "+when(R.detail.lastStartedAt)+" · next expected "+when(R.detail.nextExpectedAt)]:null,R.detail&&R.detail.intervalSeconds?["Last run",clean(R.detail.lastStop||"running")+" · "+(R.detail.lastDurationSeconds??"—")+" s · ~"+(R.detail.billedMinutesEstimate??"—")+" billed min"]:null,R.detail&&R.detail.intervalSeconds?["Backlog",R.detail.backlogJobs+" pending · oldest "+ago(R.detail.oldestPendingAgeSeconds)]:null,["Last heartbeat",R.heartbeatAt?when(R.heartbeatAt)+" · "+ago(R.ageSeconds):"Never"],["Research",S.lab.paused?"Paused":"Running"],["Jobs by state",(S.lab&&S.lab.jobs===null)?badge("Unavailable","amber"):(Object.entries(J).map(([k,v])=>clean(k)+": "+v).join(" · ")||"None")]]),deadBlock()):unavailable("Runner status")));
    // db
    const B=S.sum.budget||(S.lab&&S.lab.budget);
    root.append(sec("db","Database and resource usage",B?kv([["Read budget level",clean(B.level)],["Reads today",B.reads!=null?num(B.reads):"—"],["Soft daily budget",B.softBudget!=null?num(B.softBudget):"—"],["Day",B.day!=null?String(B.day):"—"]]):unavailable("Resource usage")));
    // scheduled
    root.append(sec("jobs","Scheduled jobs",kv([["Next daily research round","from "+utc(S.sum.next.dailyResearchRoundAt)],["Runner check interval","About every 10 minutes"],["Collector cadence","Every 5 minutes (native collector spaces attempts by 5 minutes)"],["Note",S.sum.next.note]])));
    // notifications
    const em=S.lab&&S.lab.email;
    root.append(sec("notify","Notification delivery",em?kv([["Email",em.configured===null?"Not reported":em.configured?"Configured":"Not configured"],["Queue",(S.lab&&S.lab.outbox===null)?badge("Unavailable","amber"):(Object.entries((S.lab&&S.lab.outbox)||{}).map(([k,v])=>clean(k)+": "+v).join(" · ")||"Empty")],["Last error",em.lastError?clean(em.lastError.error):"None"]]):unavailable("Notification status")));
    // governance
    const GV=S.sum.governance&&S.sum.governance.mode;
    root.append(sec("governance","Research governance",el("div",null,kv([["Shared hypothesis registry",GV==="ENFORCING"?badge("Enforcing","green"):GV==="NOT_INITIALISED"?badge("Not initialised","red"):badge("Unavailable","red")],["Qualification policy","qp-3 · autocorrelation-adjusted test, Bonferroni over every holdout look on the market"],["While not enforcing","Promotion and protected-data access are refused. Market-data collection continues."]]),GV==="NOT_INITIALISED"?note("Owner action: the additive governance migration has not been applied.","warn"):null),GV!=="ENFORCING"));
    // security
    root.append(sec("security","Security and permissions",kv([["Access","Cloudflare Access sign-in required for this page and every API it calls"],["Orders and trading","Disabled everywhere"],["Research mode","Advisory only"],["Secrets","Credentials, tokens, OAuth codes and account identifiers are never displayed"],["Page policy","No external scripts, frames or forms"]])));
    // acceptance
    root.append(sec("acceptance","Operational acceptance",el("div",null,note("Tracked in the completion ledger (not live measurements).","muted"),el("ul",{class:"plain"},TRACKED.map(t=>el("li",null,el("strong",{text:t[0]+": "}),t[1]))))));
    root.append(sec("shadow","Shadow accounts and independent virtual risk",evidencePanel(shadowSections)));
    root.append(sec("rules","Real-rule observations",evidencePanel(rulesSections)));
    // diagnostics
    const diag=el("div",null,el("button",{class:"btn secondary",text:"Load technical diagnostics",onclick:async()=>{diag.replaceChildren(loading());const r=await get("research","/api/research?symbol=STEP_INDEX&provider=DERIV_PUBLIC&tf=300",true);
      if(!r){diag.replaceChildren(unavailable("Diagnostics"));return;}
      diag.replaceChildren(note("Loaded "+when(S.at.research)+". These are the raw collector events and heartbeats.","muted"),table(["When","Severity","Event","Component"],(r.events||[]).map(e=>[when(e.created_at),badge(e.severity,e.severity==="ERROR"?"red":e.severity==="WARNING"?"amber":"grey"),clean(e.event_type),e.component])),table(["Worker","Status","Heartbeat"],(r.workers||[]).map(w=>[w.worker_id,clean(w.status),ago(now-w.heartbeat_at)])));}}),note("Loaded only when requested, to avoid extra database reads.","muted"));
    const ev=S.sum.events||[];
    root.append(sec("diagnostics","Technical diagnostics",el("div",null,ev.length?table(["Event (last 24 h)","Severity","Count","Latest"],ev.map(e=>[clean(e.event_type),e.severity,String(e.n),when(e.last_at)])):note("No events in the last 24 hours."),diag)));
  }

  // ---- router: #/tab/sub, deep links, back/forward, refresh persistence --------------------------------------------------------
  function parseHash(){const p=location.hash.replace(/^#\/?/,"").split("/").filter(Boolean);const t=TABS.some(x=>x[0]===p[0])?p[0]:"overview";return [t,p[1]?decodeURIComponent(p[1]):null];}
  function setRoute(tab,sub,silent){const h="#/"+tab+(sub?"/"+encodeURIComponent(sub):"");if(location.hash!==h){if(silent)history.replaceState(null,"",h);else location.hash=h;}}
  const RENDER={overview:renderOverview,markets:renderMarkets,discovery:renderDiscovery,lab:renderLab,mtf:renderMtf,reports:renderReports,system:renderSystem};
  let seq=0,lastTab=null;
  async function route(){
    const [tab,sub]=parseHash();const switched=lastTab!==null&&lastTab!==tab,keepY=!switched&&lastTab!==null?window.scrollY:null;lastTab=tab;S.tab=tab;S.sub=sub;const my=++seq;
    TABS.forEach(([id])=>{const a=$("tab-"+id);if(a){if(id===tab)a.setAttribute("aria-current","page");else a.removeAttribute("aria-current");}});
    const root=el("div",{class:"view",id:"view","aria-live":"polite"});
    $("main").replaceChildren(root);document.title="Quorum AI · "+TABS.find(x=>x[0]===tab)[1];
    if(switched)window.scrollTo(0,0);
    await RENDER[tab](root,sub);
    if(my!==seq)return;
    if(keepY!==null)window.scrollTo(0,keepY);
    const act=$("tab-"+tab);if(act&&act.scrollIntoView)act.scrollIntoView({block:"nearest",inline:"center"});
    $("updated").textContent=S.sum?"Data as of "+when(S.sum.asOf):"";
    const ov=S.sum?overall():null;const pill=$("pill");pill.textContent=ov?ov.label:"Loading";pill.className="pill "+(ov?ov.level:"grey");
    if(sub){const t=$("sys-"+sub)||document.getElementById("sys-"+sub);if(t&&t.scrollIntoView)t.scrollIntoView({block:"start"});}
  }
  function init(){
    const nav=$("nav");TABS.forEach(([id,label])=>nav.append(el("a",{id:"tab-"+id,href:"#/"+id,text:label})));
    let theme=null;try{theme=localStorage.getItem("quorum-theme");}catch(e){}
    const set=t=>{document.documentElement.setAttribute("data-theme",t);try{localStorage.setItem("quorum-theme",t);}catch(e){}$("theme").textContent=t==="dark"?"Light":"Dark";$("theme").setAttribute("aria-label",t==="dark"?"Switch to light theme":"Switch to dark theme");};
    set(theme||(window.matchMedia&&window.matchMedia("(prefers-color-scheme: light)").matches?"light":"dark"));
    $("theme").addEventListener("click",()=>set(document.documentElement.getAttribute("data-theme")==="dark"?"light":"dark"));
    $("refresh").addEventListener("click",()=>{["sum","lab","files","daily","home","ct"].forEach(k=>{S.at[k]=0;});route();});
    window.addEventListener("hashchange",route);
    // background refresh only while visible; nothing polls while the page is hidden
    setInterval(()=>{if(!document.hidden&&Date.now()/1000-(S.at.sum||0)>=120){S.at.sum=0;S.at.lab=0;route();}},60000);
    document.addEventListener("visibilitychange",()=>{if(!document.hidden&&(stale("sum")||stale("lab")))route();});
    route();
  }
  init();
}

const CSS=":root{color-scheme:dark;--bg:#0b1220;--bg2:#0f1a2e;--card:#121c30;--line:#24324b;--text:#e8eef9;--muted:#9fb0c9;--blue:#5b8def;--blueSoft:#1b2c4d;--green:#34c38f;--greenSoft:#11332a;--amber:#e3a93b;--amberSoft:#3a2d12;--red:#ef6b6b;--redSoft:#3b1a1c;--greySoft:#1b263a;--focus:#8fb4ff}"
+":root[data-theme=light]{color-scheme:light;--bg:#f4f6fa;--bg2:#ffffff;--card:#ffffff;--line:#d6dde9;--text:#14213a;--muted:#55657f;--blue:#2c5fd0;--blueSoft:#e4ecfc;--green:#14825c;--greenSoft:#dff3ea;--amber:#9a6a0a;--amberSoft:#fbf0d8;--red:#b3312f;--redSoft:#fbe3e2;--greySoft:#e8edf5;--focus:#1b4fd6}"
+"*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:14px/1.5 Inter,ui-sans-serif,system-ui,-apple-system,'Segoe UI',Roboto,sans-serif}"
+"a{color:var(--blue)}a:focus-visible,button:focus-visible,summary:focus-visible,input:focus-visible,select:focus-visible,textarea:focus-visible,.tablewrap:focus-visible{outline:2px solid var(--focus);outline-offset:2px}"
+".skip{position:absolute;left:-999px}.skip:focus{left:8px;top:8px;background:var(--card);padding:8px;z-index:9}"
+"header.shell{position:sticky;top:0;z-index:5;background:var(--bg2);border-bottom:1px solid var(--line)}.bar{max-width:1280px;margin:0 auto;padding:10px 16px;display:flex;gap:12px;align-items:center;flex-wrap:wrap}"
+".brand{font-weight:650;font-size:16px;letter-spacing:.2px}.brand span{color:var(--blue)}.spacer{flex:1}.muted{color:var(--muted)}small.muted{display:block}"
+"nav.tabs{display:flex;gap:2px;overflow-x:auto;max-width:1280px;margin:0 auto;padding:0 12px}nav.tabs a{padding:10px 14px;color:var(--muted);text-decoration:none;border-bottom:2px solid transparent;white-space:nowrap;font-weight:500}nav.tabs a:hover{color:var(--text)}nav.tabs a[aria-current=page]{color:var(--text);border-bottom-color:var(--blue)}"
+"main{max-width:1280px;margin:0 auto;padding:18px 16px 60px}h2{font-size:20px;margin:2px 0 8px;font-weight:600}h3{font-size:14px;margin:0 0 10px;font-weight:600}"
+".pill{padding:3px 10px;border-radius:999px;font-size:12px;font-weight:600;border:1px solid var(--line)}.pill.green{background:var(--greenSoft);color:var(--green)}.pill.amber{background:var(--amberSoft);color:var(--amber)}.pill.red{background:var(--redSoft);color:var(--red)}.pill.grey{background:var(--greySoft);color:var(--muted)}"
+".btn,button.link{font:inherit;cursor:pointer}.btn{background:var(--blue);color:#fff;border:0;border-radius:6px;padding:7px 12px;font-weight:550;text-decoration:none;display:inline-block}.btn.secondary{background:var(--greySoft);color:var(--text);border:1px solid var(--line)}.btn:disabled{opacity:.5;cursor:not-allowed}button.link{background:none;border:0;color:var(--blue);padding:0;text-decoration:underline}"
+".grid{display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(330px,1fr))}.grid.wide{grid-template-columns:repeat(auto-fit,minmax(420px,1fr))}.grid{align-items:start}@media(min-width:1000px){.card.span2{grid-column:span 2}}"
+".card,details.market,details.sec{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px;margin:0 0 14px}.grid .card,.grid details.market{margin:0}"
+".hero{border:1px solid var(--line);border-left-width:5px;border-radius:10px;padding:16px;margin-bottom:14px;display:flex;gap:20px;flex-wrap:wrap;justify-content:space-between;background:var(--card)}.hero.green{border-left-color:var(--green)}.hero.amber{border-left-color:var(--amber)}.hero.red{border-left-color:var(--red)}.hero.grey{border-left-color:var(--muted)}"
+".eyebrow{text-transform:uppercase;letter-spacing:.8px;font-size:11px;color:var(--muted)}ul.plain{margin:6px 0 0;padding-left:18px}ul.plain li{margin:3px 0}ol.steps{padding-left:20px}"
+"dl.kv{display:grid;grid-template-columns:minmax(120px,38%) 1fr;gap:5px 12px;margin:0}dl.kv dt{color:var(--muted)}dl.kv dd{margin:0;overflow-wrap:anywhere}"
+".tablewrap{overflow-x:auto;margin:6px 0}table{border-collapse:collapse;width:100%;font-size:13px}th,td{padding:7px 9px;text-align:left;border-bottom:1px solid var(--line);vertical-align:top}th{color:var(--muted);font-weight:550;white-space:nowrap}"
+".badge{display:inline-block;padding:1px 8px;border-radius:999px;font-size:12px;font-weight:550}.badge.green{background:var(--greenSoft);color:var(--green)}.badge.amber{background:var(--amberSoft);color:var(--amber)}.badge.red{background:var(--redSoft);color:var(--red)}.badge.blue{background:var(--blueSoft);color:var(--blue)}.badge.grey{background:var(--greySoft);color:var(--muted)}"
+".note{margin:8px 0;color:var(--muted)}.note.warn{color:var(--amber)}.note.good{color:var(--green)}.banner{padding:9px 12px;border-radius:8px;margin-bottom:12px;border:1px solid var(--line)}.banner.warn{background:var(--amberSoft);color:var(--amber)}"
+"details>summary{cursor:pointer;font-weight:550;display:flex;gap:10px;align-items:center;flex-wrap:wrap}.dbody{margin-top:10px}details details{margin-top:8px}details details>summary{font-weight:500;color:var(--muted)}"
+".stream{border:1px solid var(--line);border-radius:8px;padding:12px;margin:10px 0}.stream.native{border-left:4px solid var(--blue)}.streamhead{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:8px}"
+".progress{height:8px;background:var(--greySoft);border-radius:999px;overflow:hidden;margin:8px 0 3px}.progress span{display:block;height:100%;background:var(--blue)}"
+".form{display:grid;gap:10px;max-width:640px}.form label{display:grid;gap:4px;color:var(--muted)}input,select,textarea{font:inherit;background:var(--bg);color:var(--text);border:1px solid var(--line);border-radius:6px;padding:7px 9px}textarea{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12px}"
+"pre.raw{background:var(--bg);border:1px solid var(--line);border-radius:6px;padding:8px;overflow:auto;max-height:260px;font-size:12px}code{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12px}.actions{display:flex;gap:12px;flex-wrap:wrap;align-items:center}"
+"@media(max-width:640px){main{padding:12px 10px 50px}.grid,.grid.wide{grid-template-columns:1fr}dl.kv{grid-template-columns:1fr}dl.kv dt{margin-top:6px}.bar{padding:8px 10px}h2{font-size:18px}}"
+".tag{margin-left:6px;font-size:10px;letter-spacing:.04em;vertical-align:middle}abbr.term{text-decoration:underline dotted;cursor:help}abbr.term:focus{outline:2px solid var(--blue);outline-offset:2px}"
+".chart svg{width:100%;height:auto;display:block;touch-action:pan-y}.chart .ax{stroke:var(--line);stroke-width:1}.chart .axt{fill:var(--muted);font-size:11px}.chart .cu{stroke:var(--green)}.chart .cd{stroke:var(--red)}.chart .cu.f{fill:var(--green)}.chart .cd.f{fill:var(--red)}.chart .gapline{stroke:var(--amber);stroke-dasharray:3 3;opacity:.8}.chart .cross{stroke:var(--muted);stroke-dasharray:2 3}.actions input[type=range]{padding:0}"
+"progress{accent-color:var(--blue);width:220px}ul.plain{margin:6px 0;padding-left:18px}"
+".grid>*,.card{min-width:0}main{overflow-x:clip}h4{margin:14px 0 4px;font-size:14px}"
+"nav.tabs a[aria-current=page]{color:var(--text);border-bottom-color:var(--blue);font-weight:650}nav.tabs{scrollbar-width:thin}"
+"@media(max-width:640px){.bar{gap:8px;padding:8px 10px}#updated{display:none}.bar .btn{padding:7px 10px}.brand{font-size:15px}.btn,button.link,input,select,textarea{min-height:44px}nav.tabs a{padding:13px 14px;min-height:44px}summary{min-height:44px;padding:6px 0}.chart svg{touch-action:pan-y}"
+"}"
+"@media(max-width:900px){.cardwrap{overflow:visible}.cardwrap table,.cardwrap tbody,.cardwrap tr,.cardwrap td{display:block;width:100%}.cardwrap thead{position:absolute;left:-9999px}"
+".cardwrap tr{border:1px solid var(--line);border-radius:8px;padding:8px 10px;margin:0 0 10px;background:var(--bg)}.cardwrap td{border:0;padding:3px 0;display:grid;grid-template-columns:38% 1fr;gap:8px}"
+".cardwrap td::before{content:attr(data-label);color:var(--muted);font-size:12px}.cardwrap td:empty{display:none}}"
+":root:not([data-theme=light]) .btn:not(.secondary){color:#0b1220}:root:not([data-theme=light]) .badge.blue{color:#9dbcff}:root[data-theme=light] .badge.green,:root[data-theme=light] .pill.green{color:#0d6a49}:root[data-theme=light] .badge.amber,:root[data-theme=light] .pill.amber{color:#6f4a00}"
+"@media(prefers-reduced-motion:reduce){*{scroll-behavior:auto!important}}";

const APP_PAGE='<!doctype html><html lang="en" data-theme="dark"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex"><link rel="icon" href="data:,"><title>Quorum AI</title><style>'+CSS+'</style></head><body>'
+'<a class="skip" href="#main">Skip to content</a><header class="shell"><div class="bar"><div class="brand">Quorum <span>AI</span></div><span id="pill" class="pill grey">Loading</span><span id="updated" class="muted"></span><span class="spacer"></span>'
+'<button id="refresh" class="btn secondary" type="button">Refresh</button><button id="theme" class="btn secondary" type="button">Light</button></div><nav class="tabs" id="nav" aria-label="Sections"></nav></header>'
+'<main id="main" tabindex="-1"></main><script>('+appMain.toString()+')()</script></body></html>';

return {appRoute,APP_PAGE};
})();
const {appRoute,APP_PAGE}=AppCore;
// ---- inlined from vta.mjs and vta-runner.mjs ----
const VtaCore=(()=>{
// VTA academy paper tests for the cloud worker (XAUUSD): Asia-range breakout with a stop limit, momentum stall, HYP3RSHOT.
// Line-by-line port of the MTF Scalper research code (backtest/families.py: asia_break_signals, momentum_stall_signals,
// hypershot_signals, h1_trend) and of its paper simulator (one trade at a time, stop before target, time exit first).
// Parity with the Python study is enforced by vta.test.mjs on fixtures written from the Exness XAUUSDm history.
// Advisory paper research only. Nothing here places an order.

const VTA_TESTS = Object.freeze({
  vta_asia_breakout:{label:"Asia breakout",tf:900,targetR:1.5,stopCapPrice:9,flatHourUtc:16,
    backtest:"Exness XAUUSDm M15 2023-2026, H1 EMA 50/200 trend filter, stop limit $9 at 0.01 lot: +19.4R over 333 trades (PF 1.10, max drawdown 21R; 2023-24 +1.6R, 2025-26 +17.8R); ~1-2 a week"},
  vta_momentum_stall:{label:"Momentum stall",tf:300,targetR:3,maxBars:96,
    backtest:"Exness XAUUSDm M5 2023-2026, H1 filter, 3R, close after 8 h: +42.7R over 139 trades (PF 1.46, max drawdown 9.8R; 2023-24 +21.7R, 2025-26 +20.9R); ~0.7 a week"},
  vta_hypershot:{label:"HYP3RSHOT",tf:300,targetR:3,maxBars:48,
    backtest:"Exness XAUUSDm M5 2023-2026, EMA 5x20 + EMA 200 + H1 filter + key level + break of structure, 3R, close after 4 h: +28.4R over 345 trades (PF 1.13, max drawdown 22R); ~1.7 a week; borderline"},
  vta_fvg_choch:{label:"H1 FVG + M5 CHoCH engulfing",tf:300,targetR:2,maxBars:96,lossStop:false,
    backtest:"Owner's manual SMC method (docs/CANDLESTICK_SMC_PLAYBOOK.md). Tested locally on the owner's gold data 2024-2026: profitable in each year on one feed, but not proven (a random-direction placebo did nearly as well, a second gold feed was flat). About 2 a week. Judge it on live trades only."},
});
const VTA_COST = 0.25;          // gold round-trip cost in price units (the study's spread floor); shorts trigger on bid + cost
const VTA_RISK_CAP_USD = 9;     // 1.5% of $600: what the owner's account can take at 0.01 lot
const VTA_USD_PER_PRICE = 1;    // XAUUSD at 0.01 lot: $1 per $1 move
const VTA_DAILY_LOSS_STOP = 2;  // no new trade for a test after 2 losses in a UTC day (the study's rule)

// ---------------------------------------------------------------- indicators (same seeds as backtest/candidates.py)
function ema(x,n){const out=new Array(x.length);const k=2/(n+1);if(!x.length)return out;out[0]=x[0];for(let i=1;i<x.length;i++)out[i]=out[i-1]+k*(x[i]-out[i-1]);return out;}
function rma(x,n){const out=new Array(x.length).fill(NaN);if(x.length<n)return out;let s=0,m=0;for(let i=0;i<n;i++)if(x[i]===x[i]){s+=x[i];m++;}out[n-1]=m?s/m:NaN;const a=1/n;for(let i=n;i<x.length;i++)out[i]=out[i-1]+a*(x[i]-out[i-1]);return out;}
function trueRange(h,l,c){const tr=new Array(c.length);for(let i=0;i<c.length;i++){if(i===0){tr[0]=h[0]-l[0];continue;}const pc=c[i-1];tr[i]=Math.max(h[i]-l[i],Math.abs(h[i]-pc),Math.abs(l[i]-pc));}return tr;}
const cols=c=>({t:c.map(x=>x.ts),o:c.map(x=>x.open),h:c.map(x=>x.high),l:c.map(x=>x.low),c:c.map(x=>x.close)});
const nan=x=>x!==x;

// ---------------------------------------------------------------- H1 trend (EMA 50 vs 200 of closed H1 bars)
// H1 bars from lower-timeframe candles (UTC hours). Only hours known to be finished are returned: a later candle exists.
function h1Bars(candles){
  const out=[];let cur=null;
  for(const x of candles){const hOpen=Math.floor(x.ts/3600)*3600;
    if(!cur||cur.ts!==hOpen){if(cur)out.push(cur);cur={ts:hOpen,close:x.close};}else cur.close=x.close;}
  return out; // the hour still in progress (cur) is left out
}
// Returns {close:[close time], dir:[+1/-1/0]}: 0 for the first 200 bars, as in h1_trend.
function h1Trend(h1,fast=50,slow=200){
  const c=h1.map(x=>x.close),ef=ema(c,fast),es=ema(c,slow);
  return {close:h1.map(x=>x.ts+3600),dir:c.map((_,i)=>i<slow?0:Math.sign(ef[i]-es[i]))};
}
// Incremental version for the worker: state {n, ef, es, lastOpen, recent:[[closeTime,dir],...]} updated with new closed H1 bars.
function h1TrendStep(state,bar,fast=50,slow=200,keep=96){
  const s=state&&state.n>0?{...state,recent:state.recent.slice()}:{n:0,ef:NaN,es:NaN,lastOpen:null,recent:[]};
  if(s.lastOpen!=null&&bar.ts<=s.lastOpen)return s;
  if(s.n===0){s.ef=bar.close;s.es=bar.close;}
  else{s.ef+=2/(fast+1)*(bar.close-s.ef);s.es+=2/(slow+1)*(bar.close-s.es);}
  const dir=s.n<slow?0:Math.sign(s.ef-s.es);
  s.n++;s.lastOpen=bar.ts;s.recent.push([bar.ts+3600,dir]);if(s.recent.length>keep)s.recent.splice(0,s.recent.length-keep);
  return s;
}
// Direction of the last H1 bar closed at or before time t (searchsorted right - 1). 0 when unknown.
function trendAt(trend,t){
  const cl=trend.close??trend.recent.map(r=>r[0]),dir=trend.dir??trend.recent.map(r=>r[1]);
  let lo=0,hi=cl.length;while(lo<hi){const m=(lo+hi)>>1;if(cl[m]<=t)lo=m+1;else hi=m;}
  return lo-1>=0?dir[lo-1]:0;
}

// ---------------------------------------------------------------- setups
// Asia range = 00:00-07:00 UTC high/low; the FIRST close outside it between 07:00 and 11:00 UTC decides the day.
// Traded only in the direction of the last H1 bar closed by the signal bar's close. Stop at the range middle, but never
// further than stopCapPrice from the entry. Returns [{i, side, stop, risk, capped}].
function asiaSignals(candles,trend,{tf=900,stopCapPrice=VTA_TESTS.vta_asia_breakout.stopCapPrice}={}){
  const {t,h,l,c}=cols(candles),out=[];let cur=null,hi=-Infinity,lo=Infinity,traded=false;
  for(let i=0;i<c.length;i++){
    const day=Math.floor(t[i]/86400),hour=Math.floor((t[i]%86400)/3600);
    if(day!==cur){cur=day;hi=-Infinity;lo=Infinity;traded=false;}
    if(hour<7){hi=Math.max(hi,h[i]);lo=Math.min(lo,l[i]);continue;}
    if(traded||!(hour>=7&&hour<11)||!Number.isFinite(hi))continue;
    const mid=(hi+lo)/2,side=c[i]>hi?1:c[i]<lo?-1:0;
    if(!side)continue;
    traded=true;
    if(trend&&trendAt(trend,t[i]+tf)!==side)continue;
    const full=side>0?c[i]-mid:mid-c[i];
    const risk=stopCapPrice>0?Math.min(full,stopCapPrice):full;
    out.push({i,side,stop:c[i]-side*risk,risk,capped:risk<full,fullRisk:full});
  }
  return out;
}

// VTA momentum strategy: 3 strong candles (body >= 0.6 ATR), 1-3 small ones (body < 0.3 ATR), then a candle the other way
// closing beyond the small ones: trade against the stalled leg, stop 0.1 ATR beyond the leg. H1 trend at the bar's open.
// Skips 07:00-07:30 and 14:30-15:00 UTC.
function stallSignals(candles,trend){
  const {t,o,h,l,c}=cols(candles),n=c.length,atr=rma(trueRange(h,l,c),14),out=[];
  const body=c.map((x,i)=>Math.abs(x-o[i]));
  const su=i=>c[i]>o[i]&&body[i]>=0.6*atr[i],sd=i=>c[i]<o[i]&&body[i]>=0.6*atr[i],small=i=>body[i]<0.3*atr[i];
  const inOpen=i=>{const m=Math.floor((t[i]%86400)/60);return (m>=420&&m<450)||(m>=870&&m<900);};
  let leg=0,stall=0,hi=NaN,lo=NaN,ext=NaN;
  for(let i=2;i<n;i++){
    if(nan(atr[i]))continue;
    if(su(i)&&su(i-1)&&su(i-2)){leg=1;stall=0;hi=NaN;lo=NaN;ext=Math.max(h[i],h[i-1],h[i-2]);}
    else if(sd(i)&&sd(i-1)&&sd(i-2)){leg=-1;stall=0;hi=NaN;lo=NaN;ext=Math.min(l[i],l[i-1],l[i-2]);}
    else if(leg!==0){
      if(small(i)){stall++;hi=nan(hi)?h[i]:Math.max(hi,h[i]);lo=nan(lo)?l[i]:Math.min(lo,l[i]);ext=leg===1?Math.max(ext,h[i]):Math.min(ext,l[i]);if(stall>3)leg=0;}
      else if(stall>=1&&leg===1&&c[i]<o[i]&&c[i]<lo){const stop=ext+0.1*atr[i];if(!inOpen(i)&&(!trend||trendAt(trend,t[i])===-1)&&stop-c[i]>0)out.push({i,side:-1,stop,risk:stop-c[i]});leg=0;}
      else if(stall>=1&&leg===-1&&c[i]>o[i]&&c[i]>hi){const stop=ext-0.1*atr[i];if(!inOpen(i)&&(!trend||trendAt(trend,t[i])===1)&&c[i]-stop>0)out.push({i,side:1,stop,risk:c[i]-stop});leg=0;}
      else if(stall===0&&((leg===1&&su(i))||(leg===-1&&sd(i))))ext=leg===1?Math.max(ext,h[i]):Math.min(ext,l[i]);
      else leg=0;
    }
  }
  return out;
}

// HYP3RSHOT (VTA Beginner Module 3): EMA 5 crosses EMA 20 with price and EMA 20 on the same side of EMA 200, only
// 07:00-10:00 and 12:00-16:00 UTC; at a key level (previous-day high/low, today's Asia high/low after 07:00, last 5 swing
// highs/lows 10/10) and closing beyond the previous 5 candles. Stop beyond the last 10 candles +0.1 ATR (0.5-3 ATR, else 1.5 ATR).
function hypershotSignals(candles,trend,{fast=5,slow=20}={}){
  const {t,h,l,c}=cols(candles),n=c.length,atr=rma(trueRange(h,l,c),14),ef=ema(c,fast),es=ema(c,slow),e200=ema(c,200),out=[];
  const mins=t.map(x=>Math.floor((x%86400)/60)),day=t.map(x=>Math.floor(x/86400));
  const inWin=i=>(mins[i]>=420&&mins[i]<600)||(mins[i]>=720&&mins[i]<960);
  const roll=(x,k,fn,i)=>i>=k-1?fn(...x.slice(i-k+1,i+1)):NaN;
  const pdh=new Array(n).fill(NaN),pdl=new Array(n).fill(NaN),ash=new Array(n).fill(NaN),asl=new Array(n).fill(NaN);
  let cur=null,dh=-Infinity,dl=Infinity,ph=NaN,pl=NaN,ah=-Infinity,al=Infinity;
  for(let i=0;i<n;i++){
    if(day[i]!==cur){if(cur!==null){ph=dh;pl=dl;}cur=day[i];dh=-Infinity;dl=Infinity;ah=-Infinity;al=Infinity;}
    pdh[i]=ph;pdl[i]=pl;
    if(mins[i]>=420&&Number.isFinite(ah)){ash[i]=ah;asl[i]=al;}
    dh=Math.max(dh,h[i]);dl=Math.min(dl,l[i]);
    if(mins[i]<420){ah=Math.max(ah,h[i]);al=Math.min(al,l[i]);}
  }
  const sr=10;let swH=[],swL=[];const shAt=new Array(n),slAt=new Array(n);
  for(let i=0;i<n;i++){
    if(i>=2*sr){const j=i-sr;let mx=-Infinity,mn=Infinity;for(let k=j-sr;k<=i;k++){if(h[k]>mx)mx=h[k];if(l[k]<mn)mn=l[k];}
      if(h[j]===mx)swH=swH.concat([h[j]]).slice(-5);if(l[j]===mn)swL=swL.concat([l[j]]).slice(-5);}
    shAt[i]=swH;slAt[i]=swL;
  }
  const atLevel=(i,d)=>{const a=atr[i];for(const lv of [pdh[i],pdl[i],ash[i],asl[i],...shAt[i],...slAt[i]]){if(nan(lv))continue;
    if(d===1&&lv<=c[i]&&lv-0.5*a<=l[i]&&l[i]<=lv+0.5*a)return true;if(d===-1&&lv>=c[i]&&lv-0.5*a<=h[i]&&h[i]<=lv+0.5*a)return true;}return false;};
  for(let i=201;i<n;i++){
    if(!inWin(i)||nan(atr[i]))continue;
    const up=ef[i]>es[i]&&ef[i-1]<=es[i-1]&&c[i]>e200[i]&&es[i]>e200[i];
    const dn=ef[i]<es[i]&&ef[i-1]>=es[i-1]&&c[i]<e200[i]&&es[i]<e200[i];
    if(!(up||dn))continue;
    const d=up?1:-1;
    if(trend&&trendAt(trend,t[i])!==d)continue;
    const prevHi=i>=5?roll(h,5,Math.max,i-1):NaN,prevLo=i>=5?roll(l,5,Math.min,i-1):NaN;
    if(!(d===1?c[i]>prevHi:c[i]<prevLo))continue;
    if(!atLevel(i,d))continue;
    const stop=d===1?roll(l,10,Math.min,i)-0.1*atr[i]:roll(h,10,Math.max,i)+0.1*atr[i];
    let dd=Math.abs(c[i]-stop);if(!(0.5*atr[i]<=dd&&dd<=3*atr[i]))dd=1.5*atr[i];
    out.push({i,side:d,stop:c[i]-d*dd,risk:dd});
  }
  return out;
}

// ---------------------------------------------------------------- paper trades
// A trade opened at the signal candle's close. step() walks later candles: time exit first (at that candle's open), then the
// stop, then the target (stop first when both are inside one candle). Shorts trigger on bid + cost; longs pay the cost at exit.
function openTrade(rule,candle,sig,{cost=VTA_COST}={}){
  const cfg=VTA_TESTS[rule];
  return {rule,entry_epoch:candle.ts,side:sig.side,entry:candle.close,stop:sig.stop,target:candle.close+sig.side*cfg.targetR*sig.risk,
    risk:sig.risk,cost,bars:0,risk_usd:sig.risk*VTA_USD_PER_PRICE,fits_cap:sig.risk*VTA_USD_PER_PRICE<=VTA_RISK_CAP_USD+1e-9,
    capped_from:sig.capped?sig.fullRisk:null,status:"OPEN"};
}
function timeExitDue(rule,trade,candle){
  const cfg=VTA_TESTS[rule];
  if(cfg.maxBars)return trade.bars>=cfg.maxBars;
  const d0=Math.floor(trade.entry_epoch/86400),d1=Math.floor(candle.ts/86400),hr=Math.floor((candle.ts%86400)/3600);
  return d1!==d0||hr>=cfg.flatHourUtc;
}
function stepTrade(trade,candle){
  if(trade.status!=="OPEN"||candle.ts<=trade.entry_epoch)return trade;
  const t={...trade,bars:trade.bars+1},d=t.side,adj=d===-1?t.cost:0;
  const flat=timeExitDue(t.rule,t,candle);
  const hitSL=d===1?candle.low<=t.stop:candle.high+adj>=t.stop;
  const hitTP=d===1?candle.high>=t.target:candle.low+adj<=t.target;
  const why=flat?"TIME":hitSL?"SL":hitTP?"TP":"";
  if(!why)return t;
  const px=why==="TIME"?candle.open+adj:why==="SL"?t.stop:t.target;
  const r=d*(px-t.entry)/t.risk-(adj?0:t.cost)/t.risk;
  return {...t,status:why,exit_epoch:candle.ts,exit_price:px,r,pnl_usd:r*t.risk_usd};
}

// Replays a whole candle series for one test exactly like the study's simulator: one trade at a time, a trade is managed from
// the candle after its signal, a new signal is taken only when flat, not after VTA_DAILY_LOSS_STOP losses that UTC day (M5 tests)
// and not on Saturday/Sunday. Returns the closed trades (and the open one, if any).
function runPaper(rule,candles,signals,{cost=VTA_COST}={}){
  const cfg=VTA_TESTS[rule],bySig=new Map(signals.map(s=>[s.i,s])),trades=[];
  let pos=null,day=null,losses=0;
  for(let i=0;i<candles.length;i++){
    const c=candles[i],d=Math.floor(c.ts/86400);
    if(d!==day){day=d;losses=0;}
    if(pos){pos=stepTrade(pos,c);if(pos.status!=="OPEN"){trades.push(pos);if(pos.r<0)losses++;pos=null;}}
    const s=bySig.get(i);
    if(!s||pos)continue;
    const wd=new Date(c.ts*1000).getUTCDay();
    if(wd===0||wd===6)continue;
    if(cfg.maxBars&&losses>=VTA_DAILY_LOSS_STOP)continue;
    if(!(s.risk>0))continue;
    pos=openTrade(rule,c,s,{cost});
  }
  return {trades,open:pos};
}

// ---- H1 FVG pullback -> M5 CHoCH + engulfing (owner's manual method, 2026-12-28) ----
// Long (short mirrored): an H1 bullish FVG (low of hour k above the high of hour k-2, hour k-1 an up candle) is usable from the
// first M5 candle after hour k closes until hour k opened + 49 h, and dies once a later closed hour closes below it. An M5 wick
// into the zone starts the count; within 24 M5 candles, while no M5 close is below the zone, an M5 bullish engulfing candle that
// closes above the highest high of the previous 6 M5 candles (CHoCH) is the signal. Stop: lowest low since the touch, never above
// the zone bottom. 2R target, 8 h time exit, one signal per FVG. Same rules as the owner's local study and the Pine script.
// Stateful so each run reads only the M5 candles it already has: hours, zones and the last 7 candles live in the state.
const FVG_RULES=Object.freeze({life:49*3600,window:24,lookback:6,maxZones:30});
const hourOf=t=>Math.floor(t/3600)*3600;
function fvgStep(state,candles,{requireFullHours=false}={}){
  const st=state?{...state,zones:state.zones.map(z=>({...z})),hours:[...state.hours],recent:[...state.recent]}:{last:0,cur:null,hours:[],zones:[],recent:[]};
  const signals=[];
  for(const c of candles){
    if(c.ts<=st.last)continue;
    const h=hourOf(c.ts);
    if(st.cur&&h>st.cur.ts){               // the previous hour has closed
      const done=st.cur;
      if(requireFullHours&&done.n<12){st.hours=[];st.cur=null;}   // opt-in (default off, active rules unchanged): an hour with missing M5 candles is not a closed H1 bar
      else{st.hours.push(done);if(st.hours.length>4)st.hours.shift();
      for(const z of st.zones)if(!z.done&&done.ts>z.hour&&(z.dir===1?done.c<z.bot:done.c>z.top))z.done=true;
      if(st.hours.length>=3){const [a,b,k]=st.hours.slice(-3);
        if(k.l>a.h&&b.c>b.o)st.zones.push({dir:1,bot:a.h,top:k.l,hour:k.ts,touched:false,n:0,ext:null,done:false});
        if(k.h<a.l&&b.c<b.o)st.zones.push({dir:-1,bot:k.h,top:a.l,hour:k.ts,touched:false,n:0,ext:null,done:false});}}
      st.cur=null;
    }
    st.cur=st.cur?{...st.cur,h:Math.max(st.cur.h,c.high),l:Math.min(st.cur.l,c.low),c:c.close,n:(st.cur.n||0)+1}:{ts:h,o:c.open,h:c.high,l:c.low,c:c.close,n:1};
    const R=st.recent,p=R[R.length-1];let fired=false;
    for(const z of st.zones){
      if(z.done)continue;
      if(c.ts>=z.hour+FVG_RULES.life){z.done=true;continue;}
      if(!z.touched){if(z.dir===1?c.low<=z.top:c.high>=z.bot){z.touched=true;z.n=0;z.ext=z.dir===1?c.low:c.high;}else continue;}
      else{z.n++;z.ext=z.dir===1?Math.min(z.ext,c.low):Math.max(z.ext,c.high);}
      if(z.n>FVG_RULES.window||(z.dir===1?c.close<z.bot:c.close>z.top)){z.done=true;continue;}
      if(R.length<FVG_RULES.lookback||!p)continue;
      const prev=R.slice(-FVG_RULES.lookback);
      const eng=z.dir===1?(p.close<p.open&&c.close>c.open&&c.close>=p.open&&c.open<=p.close):(p.close>p.open&&c.close<c.open&&c.close<=p.open&&c.open>=p.close);
      const ch=z.dir===1?c.close>Math.max(...prev.map(x=>x.high)):c.close<Math.min(...prev.map(x=>x.low));
      if(eng&&ch){
        const stop=z.dir===1?Math.min(z.ext,z.bot):Math.max(z.ext,z.top),risk=(c.close-stop)*z.dir;
        z.done=true;
        if(risk>0&&!fired){signals.push({ts:c.ts,side:z.dir,stop,risk,zone:[z.bot,z.top]});fired=true;}
      }
    }
    st.zones=st.zones.filter(z=>!z.done).slice(-FVG_RULES.maxZones);
    R.push({ts:c.ts,open:c.open,high:c.high,low:c.low,close:c.close});if(R.length>FVG_RULES.lookback+1)R.shift();
    st.last=c.ts;
  }
  return {state:st,signals};
}

// Runs the VTA paper tests (vta.mjs) on the XAUUSD candles the worker has already stored. Reads candles; writes only its own
// tables: quorum_vta_signals, quorum_vta_trades and quorum_vta_state (kept apart from the observational rule-signal tables).
// Read-budget design: the H1 trend is kept as EMA state and advanced only with new M15 candles; the two M5 tests share one
// window read per new M5 candle (300 rows, 1,000 while HYP3RSHOT's sessions are open: both proven identical to the full
// history on 2023-2026 Exness data); the Asia test reads only today's M15 candles, and only in its window or while a trade is open.
// Advisory paper research only. Nothing here places an order.

const VTA_SYMBOL="XAUUSD",VTA_PROVIDER="BIQUOTE_AGGREGATE";
const M5=300,M15=900,PENDING=600;
// Live-only: a signal counts only if its candle closed at most LIVE seconds before this run. Candles found later (first run,
// an outage, a late feed) are never back-filled into trades; an already-open trade is still managed on every stored candle.
const LIVE={[M5]:15*60,[M15]:20*60};
// age >= 0: a candle that has not closed yet (or lies in the future) is never a live signal candle.
const isLive=(c,tf,now)=>{const age=now-(c.ts+tf);return age>=0&&age<=LIVE[tf];};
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
function closedHours(m15,{requireComplete=false}={}){
  const groups=new Map();for(const c of m15){const h=Math.floor(c.ts/3600)*3600;const g=groups.get(h)||{ts:h,close:c.close,last:c.ts,n:0};g.n++;if(c.ts>=g.last){g.close=c.close;g.last=c.ts;}groups.set(h,g);}
  const hours=[...groups.values()].sort((a,b)=>a.ts-b.ts);
  return hours.filter((g,k)=>(g.last>=g.ts+2700||k<hours.length-1)&&(!requireComplete||g.n>=4)).map(g=>({ts:g.ts,close:g.close}));
}

async function updateTrend(db,now){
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

async function evaluateM5(db,now,trend){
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

async function evaluateAsia(db,now,trend){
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
const OVERNIGHT={rule:"us30_overnight",label:"US30 overnight hold",tf:M5,cost:3,symbol:"US30",
  backtest:"Exness US30m 2024-2026, long 16:00 -> 09:30 New York, 3-point cost, no stop: +7,783 points over 760 nights (53% up; 2024 +2,038, 2025 -1,061, 2026 +6,806). Weak evidence (t=1.1): one losing year."};
const usDst=t=>{const d=new Date(t*1000),y=d.getUTCFullYear(),day=Date.UTC(y,d.getUTCMonth(),d.getUTCDate());
  const mar=Date.UTC(y,2,1),s=mar+(((7-new Date(mar).getUTCDay())%7)+7)*86400000,nov=Date.UTC(y,10,1),e=nov+((7-new Date(nov).getUTCDay())%7)*86400000;
  return day>=s&&day<e;};
// epoch of hh:mm New York on the UTC calendar day of t (New York trading hours never cross UTC midnight here)
const nyAt=(t,hh,mm)=>{const day=Math.floor(t/86400)*86400;return day+(hh+(usDst(day)?4:5))*3600+mm*60;};
const nextWeekday=t=>{let d=Math.floor(t/86400)*86400+86400;while([0,6].includes(new Date(d*1000).getUTCDay()))d+=86400;return d;};
const usCandle=(db,sql,...a)=>db.prepare(`SELECT epoch,open,high,low,close FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=? ${sql}`).bind(OVERNIGHT.symbol,VTA_PROVIDER,M5,...a).first();

async function evaluateOvernight(db,now){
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
const STRETCH={rule:"us30_stretch_fade",label:"US30 stretch fade (20-day, 2 sigma)",tf:M5,cost:3,symbol:"US30",window:20,z:2,live:1200,
  backtest:"Exness US30m 2024-2026, fade a daily close 2 standard deviations from its 20-day average, hold to the next close, 3-point cost, no stop: +5,558 points over 139 trades (51% winners; 2024 +1,052, 2025 +728, 2026 +3,778; worst day -2,130). All 15 tested lookback/threshold settings were profitable, but each alone is weak (t about 0.8-2)."};
const DAYK=t=>Math.floor((t+7200)/86400); // futures-day key, same boundary as the study
const dayEnd=k=>(k+1)*86400-7200;
const isWeekdayKey=k=>{const w=new Date(k*86400000).getUTCDay();return w>=1&&w<=5;};
function stretchSignal(closes,cfg=STRETCH){ // closes: oldest -> newest weekday closes, last one is the signal day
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
const STRETCH_GRACE=300; // wait 5 minutes after a day ends so its last candle is stored before the close is read
async function evaluateStretch(db,now){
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
async function evaluateVta(db,now){
  const done=[];let trend=null;
  try{trend=await updateTrend(db,now);done.push(["trend",trend?.n??0]);}catch(e){done.push(["trend","ERROR"]);console.warn("Quorum VTA trend failed: "+String(e?.message??e).slice(0,200));}
  for(const [name,fn] of [["m5",evaluateM5],["asia",evaluateAsia],["us30_overnight",(d,n)=>evaluateOvernight(d,n)],["us30_stretch_fade",(d,n)=>evaluateStretch(d,n)]]){
    try{done.push([name,await fn(db,now,trend)]);await setEvalError(db,name,null,now);}catch(e){done.push([name,"ERROR"]);console.warn("Quorum VTA "+name+" failed: "+String(e?.message??e).slice(0,200));await setEvalError(db,name,e,now);}
  }
  await setEvalError(db,"trend",done.find(d=>d[0]==="trend")?.[1]==="ERROR"?new Error("trend update failed"):null,now);
  return done;
}

// Dashboard summary: per test, closed trades split by whether the $9 cap could take them, the open trade and the study's figures.
async function vtaSummary(db){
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
function vtaSpecs(){return Object.entries(VTA_TESTS).map(([k,v])=>({engine:"vta",spec:{test:k,params:Object.fromEntries(Object.entries(v).filter(([n,x])=>typeof x==="number"))},symbol:k.startsWith("us30")?"US30":"XAUUSD",provider:"BIQUOTE_AGGREGATE",timeframe:v.tf||300}));}

return {evaluateVta,vtaSummary,vtaSpecs};
})();
const {evaluateVta,vtaSummary,vtaSpecs}=VtaCore;
// ---- inlined from governance.mjs ----
const GovCore=(()=>{
// Shared research governance for the Worker-side engines (V8, V12, rule runner, MTF paper tests). It uses the SAME tables as the Python research ledger
// (rl_identity, rl_states, rl_holdouts), so a hypothesis registered by any engine is visible to every other one.
//
// Enforcement, not recordkeeping: promotionGate() is consulted before an engine starts a shadow/paper account for a candidate. Registration is
// best-effort and can never stop market-data collection. Until the additive schema exists (a production migration that needs owner approval) the module
// reports mode "UNMIGRATED": registration is skipped, promotion is REFUSED (fail closed) and data collection is untouched. A read failure also fails closed.
//
// A fingerprint match means "same normalized specification", never proven behavioural equivalence. Specs must be plain data (no labels or names),
// ASCII, and must avoid floats with an integral value (JSON would print 1 for 1.0, unlike the Python side).
const SPEC_VERSION="spec-1";
const canon=v=>{if(v===null||typeof v!=="object")return JSON.stringify(v);if(Array.isArray(v))return "["+v.map(canon).join(",")+"]";
  return "{"+Object.keys(v).sort().map(k=>JSON.stringify(k)+":"+canon(v[k])).join(",")+"}";};
const sha=async s=>[...new Uint8Array(await crypto.subtle.digest("SHA-256",new TextEncoder().encode(s)))].map(b=>b.toString(16).padStart(2,"0")).join("");
const specFingerprint=(spec,{symbol,provider,timeframe,settings={}})=>sha(canon({v:SPEC_VERSION,spec,m:[symbol,provider,Number(timeframe)],s:settings}));
const HEX64=/^[0-9a-f]{64}$/,RELATIONS=new Set(["NEW","SEMANTIC_MATCH","EXACT_ONLY"]);
const missing=e=>/no such table|does not exist/i.test(String(e?.message??e));

async function mode(db){
  try{await db.prepare("SELECT 1 FROM rl_identity LIMIT 1").first();return "ENFORCING";}
  catch(e){return missing(e)?"UNMIGRATED":"UNAVAILABLE";}
}
// Atomic link: one statement decides the lineage, so concurrent registrations of the same fingerprint cannot create two lineages.
async function registerHypothesis(db,{engine,artifactId,spec,symbol,provider,timeframe,settings={},now}){
  try{
    const m=await mode(db);if(m!=="ENFORCING")return {ok:false,mode:m};
    const fp=await specFingerprint(spec,{symbol,provider,timeframe,settings}),srcSha=await sha(canon(spec));
    await db.prepare("INSERT OR IGNORE INTO rl_identity(artifact_id,engine,fp_version,semantic_fp,source_sha256,lineage_root,relation,linked_to,at) "+
      "SELECT ?,?,?,?,?,COALESCE((SELECT lineage_root FROM rl_identity WHERE fp_version=? AND semantic_fp=? ORDER BY seq LIMIT 1),?),"+
      "CASE WHEN EXISTS(SELECT 1 FROM rl_identity WHERE fp_version=? AND semantic_fp=?) THEN 'SEMANTIC_MATCH' ELSE 'NEW' END,"+
      "(SELECT artifact_id FROM rl_identity WHERE fp_version=? AND semantic_fp=? ORDER BY seq LIMIT 1),?")
      .bind(artifactId,engine,SPEC_VERSION,fp,srcSha,SPEC_VERSION,fp,artifactId,SPEC_VERSION,fp,SPEC_VERSION,fp,now).run();
    return {ok:true,mode:m,...(await db.prepare("SELECT engine,lineage_root,relation,linked_to FROM rl_identity WHERE artifact_id=?").bind(artifactId).first())};
  }catch(e){return {ok:false,mode:"UNAVAILABLE",error:String(e?.message??e).slice(0,120)};}   // never throws: collection must continue
}
// Promotion = starting a shadow/paper account for a candidate. Denied when the registered identity is invalid, when the lineage has a REJECTED member
// recorded by any engine (a relocated or renamed rejected hypothesis needs owner review), or when governance cannot be read while migrated.
async function promotionGate(db,{artifactId}){
  const m=await mode(db);
  if(m==="UNMIGRATED")return {allowed:false,code:"GOVERNANCE_NOT_INITIALISED",note:"governance tables are not applied; promotion is refused (release blocker until the additive migration is applied)"};
  if(m!=="ENFORCING")return {allowed:false,code:"GOVERNANCE_UNAVAILABLE"};
  try{
    const r=await db.prepare("SELECT lineage_root,relation,fp_version,source_sha256,semantic_fp FROM rl_identity WHERE artifact_id=?").bind(artifactId).first();
    if(!r)return {allowed:false,code:"NOT_REGISTERED",note:"register the hypothesis before promoting it"};
    if(!(r.lineage_root&&RELATIONS.has(r.relation)&&r.fp_version&&r.source_sha256&&(r.semantic_fp===null||HEX64.test(r.semantic_fp))))return {allowed:false,code:"REGISTRY_CORRUPT"};
    const rej=await db.prepare("SELECT 1 AS x FROM rl_identity i JOIN rl_states s ON s.artifact_id=i.artifact_id WHERE i.lineage_root=? AND s.state='REJECTED' LIMIT 1").bind(r.lineage_root).first().catch(e=>missing(e)?null:Promise.reject(e));
    if(rej)return {allowed:false,code:"LINEAGE_HAS_REJECTION",note:"owner review required"};
    return {allowed:true,code:"OK",lineage_root:r.lineage_root};
  }catch(e){return {allowed:false,code:"GOVERNANCE_UNAVAILABLE"};}
}

// Registers the engines' own hypotheses once per UTC day (one cheap read per run once registered). The VTA/MTF paper tests are registered for lineage
// visibility only: they stay exploratory and isolated, they never reach a promotion path. Best effort; never throws; no-op until migrated.
async function registerStatic(db,{specs,now}){
  try{
    if((await mode(db))!=="ENFORCING")return {ok:false};
    const day=Math.floor(now/86400),sentinel=await sha("static|"+day);
    if(await db.prepare("SELECT 1 AS x FROM rl_identity WHERE artifact_id=?").bind(sentinel).first())return {ok:true,already:true};
    for(const sp of specs)await registerHypothesis(db,{...sp,artifactId:await sha("static|"+sp.engine+"|"+sp.symbol+"|"+sp.provider+"|"+sp.timeframe+"|"+canon(sp.spec)),now});
    await db.prepare("INSERT OR IGNORE INTO rl_identity(artifact_id,engine,fp_version,semantic_fp,source_sha256,lineage_root,relation,linked_to,at) VALUES (?,?,?,NULL,?,?,?,NULL,?)")
      .bind(sentinel,"registry",SPEC_VERSION,sentinel,sentinel,"EXACT_ONLY",now).run();
    return {ok:true,registered:specs.length};
  }catch(e){return {ok:false};}
}

return {registerHypothesis,promotionGate,registerStatic};
})();
const {registerHypothesis,promotionGate,registerStatic}=GovCore;

// Quorum cloud V5: bounded research, frozen forward trials, private dashboard.
const PAIRS = Object.freeze({
  BTCUSD: "BTC/USD", ETHUSD: "ETH/USD",
  LTCUSD: "LTC/USD", XRPUSD: "XRP/USD"
});
const DERIV = Object.freeze({STEP_INDEX:"stpRNG", US30:"OTC_DJI", XAUUSD:"frxXAUUSD"});
const TF = 300; // retained for inactive Kraken M5 parser
export const FOCUS = Object.freeze({
  STEP_INDEX:Object.freeze([300]), US30:Object.freeze([300]), XAUUSD:Object.freeze([300,900]), BTCUSD:Object.freeze([300])
});
export function allowedFocus(symbol,tf){return FOCUS[symbol]?.includes(tf)===true;}
const LIMIT = 48;
// 288 candles = 24h of 5-minute bars, so an outage of up to a day heals on the next good request.
const DERIV_LIMIT = 288;

export function parseKraken(payload, pair, now, last = null) {
  if (!Array.isArray(payload?.error) || payload.error.length ||
      !Array.isArray(payload?.result?.[pair])) {
    throw new Error("PROVIDER_RESPONSE_INVALID");
  }
  const rows = payload.result[pair];
  if (rows.length < 1 || rows.length > 720) throw new Error("PROVIDER_ROW_COUNT");
  const closed = [];
  let previous = 0;
  // Kraken's last returned candle is always uncommitted.
  for (const r of rows.slice(0, -1)) {
    if (!Array.isArray(r) || r.length !== 8 ||
        [0,1,2,3,4,6].some(i => r[i] === null || r[i] === "" ||
          !["string","number"].includes(typeof r[i]))) throw new Error("INVALID_CANDLE");
    const [t,o,h,l,c,v] = [0,1,2,3,4,6].map(i => Number(r[i]));
    if (!Number.isSafeInteger(t) || t <= previous || t <= 0 || t % TF ||
        ![o,h,l,c,v].every(Number.isFinite) || l <= 0 || v < 0 ||
        h < Math.max(o,c) || l > Math.min(o,c) || h < l)
      throw new Error("INVALID_CANDLE");
    previous = t;
    if (t + TF <= now && (last === null || t > last)) closed.push([t,o,h,l,c,v]);
  }
  if (last !== null && closed.length && closed[0][0] !== last + TF)
    throw new Error("HISTORY_GAP");
  const selected = last === null ? closed.slice(-LIMIT) : closed.slice(0,LIMIT);
  for (let i=1;i<selected.length;i++) {
    if (selected[i][0] !== selected[i-1][0] + TF) throw new Error("HISTORY_GAP");
  }
  return selected;
}

// Public Deriv Options history only; no authentication or trading operations.
export async function derivRequest(symbol,tf,Socket=globalThis.WebSocket,timeoutMs=12000,end="latest",calendarDate=null) {
  if(end!=="latest"&&(!Number.isSafeInteger(end)||end<=0))throw Error("INVALID_HISTORY_BOUNDARY");
  return await new Promise((resolve,reject)=>{
    let ws,done=false,opened=false,timer;
    function finish(error,value) {
      if(done)return;
      done=true;clearTimeout(timer);
      try{ws?.close(1000,"complete");}catch{}
      if(error)reject(error);else resolve(value);
    }
    try{
      ws=new Socket("wss://api.derivws.com/trading/v1/options/ws/public");
      timer=setTimeout(()=>finish(new Error(opened?"DERIV_RESPONSE_TIMEOUT":"DERIV_CONNECT_TIMEOUT")),timeoutMs);
      ws.addEventListener("open",()=>{
        opened=true;
        try{ws.send(JSON.stringify(calendarDate?{trading_times:calendarDate,req_id:1}:{ticks_history:symbol,style:"candles",end,
          granularity:tf,count:DERIV_LIMIT+2,req_id:1}));}
        catch{finish(new Error("DERIV_SEND_FAILED"));}
      });
      ws.addEventListener("message",event=>{
        if(typeof event.data!=="string" || event.data.length>200000){
          finish(new Error("DERIV_FRAME_INVALID"));return;
        }
        let payload;
        try{payload=JSON.parse(event.data);}catch{finish(new Error("DERIV_JSON_INVALID"));return;}
        if(payload?.error){
          const code=payload.error.code;
          finish(new Error(typeof code==="string" && /^[A-Za-z0-9_]{1,48}$/.test(code)?"DERIV_API_"+code:"DERIV_API_ERROR"));
          return;
        }
        finish(null,payload);
      });
      ws.addEventListener("error",()=>finish(new Error(opened?"DERIV_SOCKET_ERROR":"DERIV_CONNECT_ERROR")));
      ws.addEventListener("close",()=>finish(new Error(opened?"DERIV_SOCKET_CLOSED":"DERIV_CONNECT_CLOSED")));
    }catch{finish(new Error("DERIV_SOCKET_INIT_FAILED"));}
  });
}

// A single bounded outbound connection; ping and market request share the socket.
// No alternate IPs, accounts, endpoint rotation, or immediate retries.
export async function gatewayRequest(symbol,tf,end="latest",calendarDate=null,fetcher=(url,init)=>globalThis.fetch(url,init),timeoutMs=12000){
  if(end!=="latest"&&(!Number.isSafeInteger(end)||end<=0))throw Error("INVALID_HISTORY_BOUNDARY");
  const abort=new AbortController(),timer=setTimeout(()=>abort.abort(),timeoutMs);
  let response;
  try{
    response=await fetcher("https://api.derivws.com/trading/v1/options/ws/public",{headers:{Upgrade:"websocket"},redirect:"manual",signal:abort.signal});
  }catch{throw Error("DERIV_UPGRADE_NETWORK_ERROR");}
  finally{clearTimeout(timer);}
  if(response.status!==101||!response.webSocket){
    const status=Number.isInteger(response.status)&&response.status>=100&&response.status<=599?response.status:0;
    const raw=response.headers?.get("Retry-After");
    const delay=raw&&/^\d{1,8}$/.test(raw)?Number(raw):raw?Math.max(0,Math.ceil((Date.parse(raw)-Date.now())/1000)):0;
    const error=Error("DERIV_UPGRADE_HTTP_"+status);error.retryAfter=Number.isFinite(delay)?delay:0;
    try{await response.body?.cancel();}catch{}
    throw error;
  }
  const ws=response.webSocket;
  return new Promise((resolve,reject)=>{
    let done=false,phase="PING";
    const deadline=setTimeout(()=>finish(Error("DERIV_"+phase+"_TIMEOUT")),timeoutMs);
    function finish(error,value){if(done)return;done=true;clearTimeout(deadline);try{ws.close(1000,"complete")}catch{}if(error)reject(error);else resolve(value);}
    ws.addEventListener("message",ev=>{
      if(typeof ev.data!=="string"||ev.data.length>200000)return finish(Error("DERIV_FRAME_INVALID"));
      let p;try{p=JSON.parse(ev.data)}catch{return finish(Error("DERIV_JSON_INVALID"))}
      if(p?.error){const code=p.error.code;return finish(Error(typeof code==="string"&&/^[A-Za-z0-9_]{1,48}$/.test(code)?"DERIV_API_"+code:"DERIV_API_ERROR"));}
      if(phase==="PING"){
        if(p.req_id!==2||p.msg_type!=="ping"||p.ping!=="pong")return finish(Error("DERIV_PING_INVALID"));
        phase="RESPONSE";
        try{ws.send(JSON.stringify(calendarDate?{trading_times:calendarDate,req_id:1}:{ticks_history:symbol,style:"candles",end,granularity:tf,count:DERIV_LIMIT+2,req_id:1}));}catch{return finish(Error("DERIV_SEND_FAILED"))}
      }else{
        if(p.req_id!==1)return finish(Error("DERIV_RESPONSE_ID_MISMATCH"));
        finish(null,p);
      }
    });
    ws.addEventListener("error",()=>finish(Error("DERIV_SOCKET_ERROR")));
    ws.addEventListener("close",()=>finish(Error("DERIV_SOCKET_CLOSED")));
    try{ws.accept();ws.send(JSON.stringify({ping:1,req_id:2}));}catch{finish(Error("DERIV_SOCKET_INIT_FAILED"))}
  });
}
export function isProviderFailure(status){
  return /^DERIV_(?:CONNECT|UPGRADE|SOCKET|PING|RESPONSE|SEND|FRAME|JSON|GATEWAY|API_RateLimit|API_ERROR)/.test(status);
}
export function circuitDecision(previous,status,now,retryAfter=0){
  if(!isProviderFailure(status))return {failures:0,nextProbe:now,status:"CLOSED",reason:status};
  const failures=Math.min(12,(previous?.failures||0)+1);
  const rate=status==="DERIV_API_RateLimit"||status==="DERIV_UPGRADE_HTTP_429";
  const denied=status==="DERIV_UPGRADE_HTTP_403"||status==="DERIV_UPGRADE_HTTP_401";
  // Rate limits and network errors pause for at most 30 minutes: the fetch window covers a day, so a short pause
  // loses nothing, while the old 6-hour cap left multi-hour holes. Only access denied backs off for hours.
  const base=denied?3600:300;
  const delay=Math.max(Math.min(denied?21600:1800,base*2**Math.min(5,failures-1)),Number.isFinite(retryAfter)?retryAfter:0);
  return {failures,nextProbe:now+delay,status:"OPEN",reason:status};
}
async function acquireGateway(db,now){
  const r=await db.prepare("UPDATE quorum_provider_gateway SET lease_until=? WHERE provider='DERIV_PUBLIC' AND next_probe_at<=? AND lease_until<=?").bind(now+90,now,now).run();
  return r.meta?.changes===1;
}
async function settleGateway(db,now,status,retryAfter=0){
  const old=await db.prepare("SELECT failures,status FROM quorum_provider_gateway WHERE provider='DERIV_PUBLIC'").first();
  const n=circuitDecision(old,status,now,retryAfter);
  await db.prepare("UPDATE quorum_provider_gateway SET failures=?,next_probe_at=?,status=?,reason=?,lease_until=0,updated_at=? WHERE provider='DERIV_PUBLIC'").bind(n.failures,n.nextProbe,n.status,n.reason,now).run();
  return n;
}
export function parseDeriv(payload,symbol,now,last=null,continuous=false,tf=300) {
  if(tf!==300&&tf!==900)throw new Error("TIMEFRAME_INVALID");
  if(payload?.error || payload?.msg_type!=="candles" || payload.req_id!==1 ||
      payload.echo_req?.ticks_history!==symbol || Number(payload.echo_req?.granularity)!==tf ||
      !Array.isArray(payload.candles) || !payload.candles.length || payload.candles.length>DERIV_LIMIT+2)
    throw new Error("PROVIDER_RESPONSE_INVALID");
  let previous=0, excludedLeadingEpoch=null;
  const rows=[];
  for(const [index,r] of payload.candles.entries()){
    const raw=[r?.epoch,r?.open,r?.high,r?.low,r?.close];
    if(raw.some(v=>v===null||v===""||!["string","number"].includes(typeof v)))
      throw new Error("INVALID_CANDLE");
    const [t,o,h,l,c]=raw.map(Number);
    if(!Number.isSafeInteger(t)||t<=previous||t<=0||
        ![o,h,l,c].every(Number.isFinite)||l<=0||h<Math.max(o,c)||l>Math.min(o,c)||h<l)
      throw new Error("INVALID_CANDLE");
    previous=t;
    if(t%tf){
      // Live probe 46383719347: a session-market history response can begin
      // with an off-grid fragment. Never round it or use it in research.
      // Only the first row may be omitted, and only for noncontinuous markets.
      if(index!==0||continuous||payload.candles.length<2)
        throw new Error("INVALID_CANDLE");
      excludedLeadingEpoch=t;
      continue;
    }
    if(t+tf<=now&&(last===null||t>last))rows.push([t,o,h,l,c,null]);
  }
  const selected=last===null?rows.slice(-DERIV_LIMIT):rows.slice(0,DERIV_LIMIT);
  let prior=last,gap=false;
  for(const row of selected){
    if(prior!==null&&row[0]!==prior+tf)gap=true;
    prior=row[0];
  }
  if(gap&&continuous)throw new Error("HISTORY_GAP");
  // Session-market gaps are flagged, not assumed to be legitimate exchange closures.
  return excludedLeadingEpoch===null?{candles:selected,gap}:{candles:selected,gap,excludedLeadingEpoch};
}

// Back off failed streams rather than hammering a rate-limited provider.
export function retryDelay(failures,status){
  const n=Math.max(0,Math.min(5,Number(failures)||0));
  if(!n)return 0;
  return Math.min(900,(status==="DERIV_API_RateLimit"?120:60)*2**(n-1));
}

const ALT="BIQUOTE_AGGREGATE",CT="DERIV_CTRADER_DEMO";
export function allowedProvider(symbol,tf,provider){return allowedFocus(symbol,tf)&&(provider==="DERIV_PUBLIC"||provider===ALT&&symbol!=="STEP_INDEX"||provider===CT&&symbol==="STEP_INDEX"&&tf===300);}
export function parseBiquote(p,symbol,tf,now){
 const interval=tf===300?"5m":tf===900?"15m":null;
 if(!interval||!allowedProvider(symbol,tf,ALT)||p?.symbol!==symbol||p.interval!==interval||!Array.isArray(p.bars)||p.bars.length>201||!p.bars.length)throw Error("BIQUOTE_RESPONSE_INVALID");
 const rows=[];
 for(const b of p.bars){
  if(typeof b?.isOpen!=="boolean")throw Error("BIQUOTE_CANDLE_STATE_INVALID");
  if(b.isOpen)continue;
  const t=typeof b.openTime==="string"&&/Z$/.test(b.openTime)?Date.parse(b.openTime)/1000:NaN;
  const {open:o,high:h,low:l,close:c}=b;
  if(!Number.isSafeInteger(t)||t<=0||t%tf||t+tf>now||![o,h,l,c].every(v=>typeof v==="number"&&Number.isFinite(v)&&v>0)||h<Math.max(o,c)||l>Math.min(o,c))throw Error("BIQUOTE_CANDLE_INVALID");
  rows.push([t,o,h,l,c,null]);
 }
 rows.sort((a,b)=>a[0]-b[0]);
 if(!rows.length||rows.some((b,i)=>i&&rows[i-1][0]>=b[0]))throw Error("BIQUOTE_EMPTY_OR_DUPLICATE");
 return rows;
}
// Store bounded error categories only; never raw exception details or headers.
export function networkClass(error,aborted=false){
  if(aborted||error?.name==="AbortError"||error?.name==="TimeoutError")return "TIMEOUT";
  const msg=String(error?.message??"").slice(0,512);
  if(/\b(?:dns|ENOTFOUND|EAI_AGAIN|resolve hostname)\b/i.test(msg))return "DNS";
  if(/\b(?:TLS|SSL|certificate|CERT_|handshake)\b/i.test(msg))return "TLS";
  if(/\b(?:ECONNRESET|connection reset|network connection lost)\b/i.test(msg))return "RESET";
  if(/\b(?:ECONNREFUSED|connection refused)\b/i.test(msg))return "REFUSED";
  if(/\b(?:timeout|timed out|ETIMEDOUT)\b/i.test(msg))return "TIMEOUT";
  return error?.name==="TypeError"?"TYPE_ERROR":"ERROR";
}
// A fixed, public neutral control endpoint. One probe per hour only when both
// provider circuits are open; it is never a market-data relay or a retry.
export async function controlProbe(fetcher=(url,init)=>globalThis.fetch(url,init)){
 const abort=new AbortController(),start=Date.now(),timer=setTimeout(()=>abort.abort(),6000);
 try{
  const r=await fetcher("https://example.com/",{method:"HEAD",redirect:"manual",signal:abort.signal});
  const code=Number.isInteger(r.status)&&r.status>=100&&r.status<=599?r.status:0;
  try{await r.body?.cancel()}catch{}
  return {status:code===200?"CONTROL_HTTPS_OK":"CONTROL_HTTP_"+code,elapsedMs:Math.max(0,Date.now()-start)};
 }catch(error){return {status:"CONTROL_NETWORK_"+networkClass(error,abort.signal.aborted),elapsedMs:Math.max(0,Date.now()-start)}}
 finally{clearTimeout(timer)}
}
async function maybeControlProbe(db,now){
 const gates=(await db.prepare("SELECT provider,status,next_probe_at FROM quorum_provider_gateway WHERE provider IN ('DERIV_PUBLIC','BIQUOTE_AGGREGATE')").all()).results;
 if(gates.length!==2||!gates.every(g=>g.status==="OPEN"&&g.next_probe_at>now))return null;
 const last=await db.prepare("SELECT heartbeat_at FROM quorum_workers WHERE worker_id='cloud-egress-control'").first();
 if(last&&now-last.heartbeat_at<3600)return null;
 // Atomic lease via heartbeat: concurrent invocations cannot duplicate the probe.
 const claim=await db.prepare("INSERT INTO quorum_workers(worker_id,worker_type,status,heartbeat_at) VALUES ('cloud-egress-control','NETWORK_DIAGNOSTIC','RUNNING',?) ON CONFLICT(worker_id) DO UPDATE SET status='RUNNING',heartbeat_at=excluded.heartbeat_at WHERE quorum_workers.heartbeat_at<=?").bind(now,now-3600).run();
 if(claim.meta?.changes!==1)return null;
 const result=await controlProbe();
 await db.batch([db.prepare("UPDATE quorum_workers SET status=?,heartbeat_at=? WHERE worker_id='cloud-egress-control'").bind(result.status,now),db.prepare("INSERT INTO quorum_system_events(event_type,component,severity,message) VALUES ('EGRESS_CONTROL','cloud-egress-control',?,?)").bind(result.status==="CONTROL_HTTPS_OK"?"INFO":"WARNING",result.status+" | elapsed_ms="+result.elapsedMs)]);
 return result.status;
}
export async function biquoteRequest(symbol,tf,fetcher=(url,init)=>globalThis.fetch(url,init)){
 if(!allowedProvider(symbol,tf,ALT))throw Error("BIQUOTE_MAPPING_INVALID");
 const abort=new AbortController(),timer=setTimeout(()=>abort.abort(),12000);
 let r;try{r=await fetcher("https://biquote.io/api/"+symbol+"/ohlc?interval="+(tf===300?"5m":"15m")+"&limit=200",{redirect:"manual",signal:abort.signal,headers:{Accept:"application/json"}})}catch(error){throw Error("BIQUOTE_NETWORK_"+networkClass(error,abort.signal.aborted))}finally{clearTimeout(timer)}
 if(!r.ok){const error=Error("BIQUOTE_HTTP_"+r.status);const raw=r.headers?.get("Retry-After");const secs=raw&&/^\d+$/.test(raw)?Number(raw):raw?Math.max(0,Math.ceil((Date.parse(raw)-Date.now())/1000)):0;error.retryAfter=Number.isFinite(secs)?secs:0;try{await r.body?.cancel()}catch{}throw error;}
 const raw=await r.text();if(raw.length>250000)throw Error("BIQUOTE_RESPONSE_OVERSIZE");
 try{return JSON.parse(raw)}catch{throw Error("BIQUOTE_JSON_INVALID")}
}
export function alternativeCooldown(failures,status,retryAfter=0){const base=status==="BIQUOTE_HTTP_429"?900:status==="BIQUOTE_HTTP_401"||status==="BIQUOTE_HTTP_403"?3600:180;return failures?Math.max(Math.min(21600,base*2**Math.min(6,failures-1)),Number.isFinite(retryAfter)?retryAfter:0):0;}
async function collectAlternative(env,now){
 const db=env.RESEARCH_DB,gate=await db.prepare("SELECT * FROM quorum_provider_gateway WHERE provider=?").bind(ALT).first();
 if(!gate||gate.next_probe_at>now||gate.lease_until>now)return "ALTERNATIVE_COOLDOWN";
 const m=await db.prepare("SELECT m.symbol,m.provider_symbol,m.timeframe_seconds,c.last_attempt_at,c.last_candle_epoch FROM quorum_markets m LEFT JOIN quorum_collectors c ON c.symbol=m.symbol AND c.provider=m.provider AND c.timeframe_seconds=m.timeframe_seconds WHERE m.provider=? AND m.enabled=1 ORDER BY COALESCE(c.last_attempt_at,0),m.symbol,m.timeframe_seconds LIMIT 1").bind(ALT).first();
 if(!m||now-(m.last_attempt_at??0)<180)return "ALTERNATIVE_NOT_DUE";
 const tf=m.timeframe_seconds,symbol=m.symbol,key=[symbol,ALT,tf];
 const lease=await db.prepare("UPDATE quorum_provider_gateway SET lease_until=? WHERE provider=? AND next_probe_at<=? AND lease_until<=?").bind(now+90,ALT,now,now).run();
 if(lease.meta?.changes!==1)return "ALTERNATIVE_COOLDOWN";
 const settle=(status,failures,next)=>db.prepare("UPDATE quorum_provider_gateway SET status=?,reason=?,failures=?,next_probe_at=?,lease_until=0,updated_at=? WHERE provider=?").bind(failures?"OPEN":"CLOSED",status,failures,next,now,ALT);
 try{
  if(symbol!==m.provider_symbol||!allowedProvider(symbol,tf,ALT))throw Error("BIQUOTE_MAPPING_INVALID");
  await db.prepare("INSERT INTO quorum_collectors(symbol,provider,timeframe_seconds,last_attempt_at,status) VALUES (?,?,?,?,'COLLECTING') ON CONFLICT(symbol,provider,timeframe_seconds) DO UPDATE SET last_attempt_at=excluded.last_attempt_at,status='COLLECTING'").bind(...key,now).run();
  const rows=parseBiquote(await biquoteRequest(symbol,tf),symbol,tf,Math.floor(Date.now()/1000));
  const known=(await db.prepare("SELECT epoch,open,high,low,close FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=? AND epoch>=? AND epoch<=?").bind(...key,rows[0][0],rows.at(-1)[0]).all()).results;
  const repair=missingClosedBars(rows,known,m.last_candle_epoch??null,tf,calendarForEpoch(symbol,ALT,Math.floor(Date.now()/1000))),writes=[];
  for(let i=0;i<repair.missing.length;i+=8){const chunk=repair.missing.slice(i,i+8);writes.push(db.prepare("INSERT OR IGNORE INTO quorum_candles(symbol,provider,timeframe_seconds,epoch,open,high,low,close,volume) VALUES "+chunk.map(()=>"(?,?,?,?,?,?,?,?,?)").join(",")).bind(...chunk.flatMap(r=>[...key,...r])));}
  const latest=Math.max(m.last_candle_epoch??0,rows.at(-1)[0]),fresh=now-latest-tf<=Math.max(900,3*tf),status=repair.conflicts?"DATA_REVISION_CONFLICT":fresh?"ONLINE":"STALE_OR_MARKET_CLOSED_UNVERIFIED";
  writes.push(db.prepare("UPDATE quorum_collectors SET last_candle_epoch=?,last_success_at=?,status=?,failure_count=0 WHERE symbol=? AND provider=? AND timeframe_seconds=?").bind(latest,now,status,...key),settle(status,0,now));
  if(repair.conflicts)writes.push(db.prepare("INSERT INTO quorum_system_events(event_type,component,severity,message) VALUES ('CANDLE_REVISION_CONFLICT',?,'WARNING',?)").bind(key.join(":"),repair.conflicts+" conflicting aggregate observations; original preserved"));
  await db.batch(writes);return {status,key,researchReady:fresh&&!repair.conflicts};
 }catch(error){
  const msg=String(error?.message??""),status=/^BIQUOTE_[A-Z0-9_]{1,64}$/.test(msg)?msg:"BIQUOTE_COLLECTION_FAILED",failures=Math.min(12,(gate.failures||0)+1);
  await db.batch([db.prepare("UPDATE quorum_collectors SET status=?,failure_count=failure_count+1 WHERE symbol=? AND provider=? AND timeframe_seconds=?").bind(status,...key),settle(status,failures,now+alternativeCooldown(failures,status,error?.retryAfter)),db.prepare("INSERT INTO quorum_system_events(event_type,component,severity,message) VALUES ('COLLECTION_ERROR',?,'WARNING',?)").bind(key.join(":"),status)]);
  return {status,key};
 }
}
// Independent source, no reuse of public Options trials or risk slots.
// Collection remains off until account authorization, explicit enable switch,
// approved symbol binding, and live transport/credential-log acceptance.
const CT_CONSENT_PREFIX="https://id.ctrader.com/my/settings/openapi/grantingaccess/";
export function ctRewrite(request,res){
  if(!res||res.status!==303)return res;
  const path=new URL(request.url).pathname,loc=res.headers.get("Location")??"";
  if(path==="/api/ctrader/start"&&request.method==="POST"&&request.headers.get("X-Quorum-CT-Start")==="1"){
    if(!loc.startsWith(CT_CONSENT_PREFIX)||!res.headers.get("Set-Cookie"))return Response.json({status:"CT_AUTHORIZATION_NOT_COMPLETED",trading_enabled:false},{status:503,headers:{"Cache-Control":"no-store"}});
    return Response.json({status:"CT_CONSENT_READY",consent_url:loc,trading_enabled:false},{headers:{"Cache-Control":"no-store","Referrer-Policy":"no-referrer","X-Content-Type-Options":"nosniff","Set-Cookie":res.headers.get("Set-Cookie")}});
  }
  if(path==="/api/ctrader/callback"&&loc==="/dashboard#health"){const h=new Headers(res.headers);h.set("Location","/dashboard/classic#health");return new Response(null,{status:303,headers:h});}
  return res;
}
// Owner-only, read-only acceptance probe. Reads the vault only to report masked identity/expiry and, on request,
// one bounded closed-bar window. It stores nothing, never enables collection and never returns a token.
const CT_PROBE_HEADERS={"Cache-Control":"no-store","Referrer-Policy":"no-referrer","X-Content-Type-Options":"nosniff"};
const ctProbeReply=(status,code,extra={})=>Response.json({status:code,trading_enabled:false,...extra},{status,headers:CT_PROBE_HEADERS});
export async function ctProbe(request,env,ctx,authorize,vault=withVault,session=demoSession,now=Math.floor(Date.now()/1000)){
  const u=new URL(request.url);
  if(!await authorize(request,env,ctx))return ctProbeReply(403,"OWNER_AUTH_REQUIRED");
  if(!["same-origin",null].includes(request.headers.get("Sec-Fetch-Site")))return ctProbeReply(403,"CT_ORIGIN_REQUIRED");
  if(request.method!=="GET"&&request.method!=="POST")return ctProbeReply(405,"METHOD_NOT_ALLOWED");
  if(!ctConfigured(env))return ctProbeReply(503,"CT_DISABLED");
  try{
    if(request.method==="GET")return ctProbeReply(200,"CT_PROBE_IDENTITY",await vault(env,async t=>({account_suffix:String(t.account).slice(-4),symbol_id:t.symbol,token_expires_in_s:t.expiresAt-now,refresh_token_present:typeof t.refreshToken==="string"&&t.refreshToken.length>0,provider:"DERIV_CTRADER_DEMO"}),now));
    const body=await request.json().catch(()=>null),from=body?.from,to=body?.to;
    if(body?.identity===true){const i=await vault(env,t=>session(env,t,{kind:"identity"}),now);return ctProbeReply(200,"CT_PROBE_LIVE_IDENTITY",{provider:"DERIV_CTRADER_DEMO",account_suffix:String(i.account).slice(-4),login_suffix:i.login==null?null:String(i.login).slice(-4),symbol_id:i.symbol});}
    if(!Number.isSafeInteger(from)||!Number.isSafeInteger(to)||from<=0||from%300||to%300||to<=from||to-from>500*300||to>Math.floor(now/300)*300)return ctProbeReply(400,"CT_PROBE_RANGE_INVALID");
    if(body?.shape===true){const r=await vault(env,t=>session(env,t,{kind:"history",shape:true,from,to,account:t.account,symbol:t.symbol,now}),now);return ctProbeReply(200,"CT_PROBE_SHAPE",{from,to,...r});}
    const bars=await vault(env,t=>session(env,t,{kind:"history",from,to,account:t.account,symbol:t.symbol,now}),now);
    return ctProbeReply(200,"CT_PROBE_OK",{provider:"DERIV_CTRADER_DEMO",from,to,count:bars.length,bars});
  }catch(error){const msg=String(error?.message??"");return ctProbeReply(503,/^CT_[A-Z0-9_]{1,64}$/.test(msg)?msg:"CT_PROBE_FAILED");}
}
export function ctCollectionAllowed(env){return ctConfigured(env)&&env.QUORUM_CT_COLLECTION_ENABLED==="yes";}
export function ctWindow(now,last,oldest,history=false){
 const end=Math.floor(now/300)*300;
 if(history&&Number.isSafeInteger(oldest)&&oldest>now-7*86400)return {from:oldest-144*300,to:oldest};
 return {from:end-(last?96:144)*300,to:end};
}
export async function collectCT(env,now,deps={}){
 if(!ctCollectionAllowed(env))return "CT_NOT_DUE";
 const db=env.RESEARCH_DB,key=["STEP_INDEX",CT,300];
 const gate=await db.prepare("SELECT status,next_probe_at,lease_until,failures FROM quorum_provider_gateway WHERE provider=?").bind(CT).first();
 if(!gate||gate.next_probe_at>now||gate.lease_until>now)return "CT_NOT_DUE";
 const m=await db.prepare("SELECT m.enabled,c.last_attempt_at,c.last_candle_epoch FROM quorum_markets m LEFT JOIN quorum_collectors c ON c.symbol=m.symbol AND c.provider=m.provider AND c.timeframe_seconds=m.timeframe_seconds WHERE m.symbol=? AND m.provider=? AND m.timeframe_seconds=?").bind(...key).first();
 if(m?.enabled!==1||now-(m.last_attempt_at??0)<300)return "CT_NOT_DUE";
 const vault=await db.prepare("SELECT status FROM quorum_ct_vault WHERE id=1").first();
 if(vault?.status!=="VIEW_ONLY_DEMO_VERIFIED")return "CT_NOT_DUE";
 const claim=await db.prepare("UPDATE quorum_provider_gateway SET lease_until=? WHERE provider=? AND next_probe_at<=? AND lease_until<=?").bind(now+120,CT,now,now).run();if(claim.meta?.changes!==1)return "CT_NOT_DUE";
 const settle=(status,fail,next)=>db.prepare("UPDATE quorum_provider_gateway SET status=?,reason=?,failures=?,next_probe_at=?,lease_until=0,updated_at=? WHERE provider=?").bind(fail?"OPEN":"CLOSED",status,fail,next,now,CT);
 try{
  await db.prepare("INSERT INTO quorum_collectors(symbol,provider,timeframe_seconds,last_attempt_at,status) VALUES (?,?,?,?,'COLLECTING') ON CONFLICT(symbol,provider,timeframe_seconds) DO UPDATE SET last_attempt_at=excluded.last_attempt_at,status='COLLECTING'").bind(...key,now).run();
  const oldest=(await db.prepare("SELECT MIN(epoch) AS oldest FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=?").bind(...key).first())?.oldest;
  const backfill=!!m.last_candle_epoch&&now-(m.last_candle_epoch+300)<=600&&Math.floor(now/300)%6===0&&oldest>now-7*86400;
  const range=ctWindow(now,m.last_candle_epoch,oldest,backfill);
  const rows=await (deps.vault??withVault)(env,t=>(deps.session??demoSession)(env,t,{kind:"history",...range,account:t.account,symbol:t.symbol,now}));
  // Genuine provider gaps (observed live: the native feed omits whole runs of slots) are never filled or interpolated and never wedge collection:
  // the real bars are stored, the window is labelled HISTORY_GAP_UNVERIFIED and a CANDLE_GAP event is recorded; qualification still requires contiguous bars.
  const innerGap=rows.some((r,i)=>i&&r[0]!==rows[i-1][0]+300);
  const known=(await db.prepare("SELECT epoch,open,high,low,close FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=? AND epoch>=? AND epoch<=?").bind(...key,rows[0][0],rows.at(-1)[0]).all()).results;
  const repair=missingClosedBars(rows,known,m.last_candle_epoch??null,300);
  if(repair.conflicts)throw Error("CT_DATA_REVISION_CONFLICT");
  const writes=[];for(let i=0;i<repair.missing.length;i+=8){const chunk=repair.missing.slice(i,i+8);writes.push(db.prepare("INSERT OR IGNORE INTO quorum_candles(symbol,provider,timeframe_seconds,epoch,open,high,low,close,volume) VALUES "+chunk.map(()=>"(?,?,?,?,?,?,?,?,?)").join(",")).bind(...chunk.flatMap(r=>[...key,...r])));}
  const latest=Math.max(m.last_candle_epoch??0,rows.at(-1)[0]),gapSeen=innerGap||repair.gap,fresh=now-latest-300<=900&&!gapSeen,status=backfill?"CT_HISTORY_PAGE_STORED":gapSeen?"HISTORY_GAP_UNVERIFIED":fresh?"ONLINE":"STALE_OR_MARKET_CLOSED_UNVERIFIED";
  if(gapSeen)writes.push(db.prepare("INSERT INTO quorum_system_events(event_type,component,severity,message) VALUES ('CANDLE_GAP',?,'WARNING',?)").bind("STEP_INDEX:300:"+CT,"Provider returned a window with missing slots in a 24/7 market; genuine bars stored, nothing filled"));
  writes.push(db.prepare("UPDATE quorum_collectors SET last_candle_epoch=?,last_success_at=?,status=?,failure_count=0 WHERE symbol=? AND provider=? AND timeframe_seconds=?").bind(latest,now,status,...key),settle(status,0,now+300));
  await db.batch(writes);return {status,key,researchReady:fresh};
 }catch(error){const msg=String(error?.message??""),status=/^CT_[A-Z0-9_]{1,64}$/.test(msg)?msg:"CT_COLLECTION_FAILED",fail=Math.min(10,(gate.failures||0)+1);
  await db.batch([db.prepare("UPDATE quorum_collectors SET status=?,failure_count=failure_count+1 WHERE symbol=? AND provider=? AND timeframe_seconds=?").bind(status,...key),settle(status,fail,now+Math.min(21600,300*2**Math.min(6,fail-1)))]);
  return {status,key};
 }
}

const V12_KEYS=[["XAUUSD","BIQUOTE_AGGREGATE",300],["XAUUSD","BIQUOTE_AGGREGATE",900],["US30","BIQUOTE_AGGREGATE",300],["BTCUSD","BIQUOTE_AGGREGATE",300],["STEP_INDEX","DERIV_PUBLIC",300],["STEP_INDEX","DERIV_CTRADER_DEMO",300]];
function v12Compact(r){return {closed:r.closed,netR:r.netR,equity:r.equity,drawdown:r.drawdown,halt:r.halt};}
export function v12ScoreStep(rows,v,tf,phase){
 const start=V12.WARM,end=start+V12.TRAIN;
 if(phase>=0&&phase<3){const a=start+phase*32;return v12Compact(V12.simulate(rows,a,a+32,v,tf));}
 if(phase===3)return v12Compact(V12.simulate(rows,start,end,v,tf,true));
 if(phase===4||phase===5)return v12Compact(V12.simulate(rows,start,end,{...v,stop:v.stop*(phase===4?.8:1.2)},tf,true));
 throw Error("V12_SCORE_PHASE_INVALID");
}
export function v12TrainingDecision(v,parts){
 if(parts.length!==6)throw Error("V12_INCOMPLETE_TRAINING");
 const splits=parts.slice(0,3),stress=parts[3],neighbors=parts.slice(4);
 return {variant:v,splits,stress,neighbors,eligible:splits.every(x=>x.closed>=3&&x.netR>0&&!x.halt)&&stress.netR>0&&!stress.halt&&neighbors.every(x=>x.netR>0&&!x.halt),score:splits.reduce((n,x)=>n+x.netR,0)};
}
// Bar arithmetic for windows. With a session calendar, "n bars from e" skips closures; without one it is the original e+n*tf.
const barAdd=(cal,e,n,tf)=>cal?cal.add(e,n,tf):e+n*tf;
const firstBarAtOrAfter=(cal,x,tf)=>cal?cal.next(x-tf,tf):x;
const streamCal=(key,epoch)=>calendarForEpoch(key[0],key[1],epoch);
export async function v12JobStep(db,key,now){
 const tf=key[2],job=await db.prepare("SELECT * FROM quorum_v12_jobs WHERE symbol=? AND provider=? AND timeframe_seconds=? AND state IN ('RUNNING','FROZEN') ORDER BY cutoff LIMIT 1").bind(...key).first();
 if(job?.state==="FROZEN"){
  const cal=streamCal(key,job.forward_start),end=barAdd(cal,job.forward_start,V12.FORWARD-1,tf),from=barAdd(cal,job.forward_start,-V12.WARM,tf);
  if(now<end+tf)return "V12_AWAITING_FORWARD";
  const rows=await v8Rows(db,key,from,end,V12.WARM+V12.FORWARD);
  if(rows.length!==V12.WARM+V12.FORWARD||rows[0]?.epoch!==from||!V12.validSample(rows,tf,cal)){
   // A closed market or network failure is not fabricated forward evidence.
   if(now<end+tf+86400)return "V12_AWAITING_REPAIR";
   await db.prepare("UPDATE quorum_v12_jobs SET state='GAP_REJECTED',updated_at=? WHERE id=? AND state='FROZEN'").bind(now,job.id).run();return "V12_GAP_REJECTED";
  }
  const d=JSON.parse(job.decision_json),v=d.variant;
  if(!d.forwardBase){
   const r=V12.simulate(rows,V12.WARM,rows.length,v,tf);
   d.forwardBase=v12Compact(r);d.equityCurve=r.trades.map(t=>({epoch:t.epoch,equity:t.equity}));d.bootstrap=V12.blockBootstrap(r.trades);d.forwardSnapshot=JSON.stringify(rows);
   await db.prepare("UPDATE quorum_v12_jobs SET decision_json=?,updated_at=? WHERE id=? AND decision_json=? AND state='FROZEN'").bind(JSON.stringify(d),now,job.id,job.decision_json).run();return "V12_FORWARD_BASE_RECORDED";
  }
  if(d.forwardSnapshot!==JSON.stringify(rows)){await db.prepare("UPDATE quorum_v12_jobs SET state='DATA_REJECTED',updated_at=? WHERE id=? AND state='FROZEN'").bind(now,job.id).run();return "V12_FORWARD_SNAPSHOT_CHANGED";}
  d.forwardStress=v12Compact(V12.simulate(rows,V12.WARM,rows.length,v,tf,true));delete d.forwardSnapshot;
  d.positive=d.forwardBase.closed>=5&&d.forwardStress.closed>=5&&d.forwardBase.netR>0&&d.forwardStress.netR>0&&!d.forwardBase.halt&&!d.forwardStress.halt;
  d.status=d.positive?"POSITIVE_EXPLORATORY_WINDOW":"NEGATIVE_OR_INSUFFICIENT";d.notCertified=true;
  await db.batch([db.prepare("UPDATE quorum_v12_jobs SET state='COMPLETED',decision_json=?,updated_at=? WHERE id=? AND state='FROZEN' AND decision_json=?").bind(JSON.stringify(d),now,job.id,job.decision_json),discoveryEvent(db,job.id+":forward",key,"V12_FORWARD_COMPLETED",d.status+" | "+v.id+" | no profitability claim",now)]);
  return "V12_FORWARD_COMPLETED";
 }
 if(job){
  const cal=streamCal(key,job.cutoff),rows=JSON.parse(job.snapshot_json),variants=JSON.parse(job.hypotheses_json),scores=JSON.parse(job.scores_json);
  if(!V12.validSample(rows,tf,cal)||rows.length!==V12.SPAN||rows.at(-1).epoch!==job.cutoff){await db.prepare("UPDATE quorum_v12_jobs SET state='DATA_REJECTED',updated_at=? WHERE id=? AND state='RUNNING'").bind(now,job.id).run();return "V12_SNAPSHOT_INVALID";}
  // Snapshot is immutable. Recheck stored bars before freezing a prospective plan.
  const phase=scores.parts.length;
  if(scores.done.length<variants.length){
   scores.parts.push(v12ScoreStep(rows,variants[scores.done.length],tf,phase));
   if(scores.parts.length===6){scores.done.push(v12TrainingDecision(variants[scores.done.length],scores.parts));scores.parts=[];}
   await db.prepare("UPDATE quorum_v12_jobs SET scores_json=?,updated_at=? WHERE id=? AND scores_json=? AND state='RUNNING'").bind(JSON.stringify(scores),now,job.id,job.scores_json).run();return "V12_VARIANT_"+scores.done.length+"_OF_"+variants.length+"_PHASE_"+scores.parts.length;
  }
  const chosen=scores.done.filter(x=>x.eligible).sort((a,b)=>b.score-a.score||a.variant.id.localeCompare(b.variant.id))[0];
  const d=job.decision_json?JSON.parse(job.decision_json):{policy:V12.V12_POLICY,variant:chosen?.variant??null,tested:variants.length,training:chosen??null,notCertified:true};
  if(chosen&&!d.holdBase){
   d.holdBase=v12Compact(V12.simulate(rows,V12.WARM+V12.TRAIN,V12.SPAN,chosen.variant,tf));
   await db.prepare("UPDATE quorum_v12_jobs SET decision_json=?,updated_at=? WHERE id=? AND state='RUNNING' AND decision_json IS NULL").bind(JSON.stringify(d),now,job.id).run();return "V12_HOLDOUT_BASE_RECORDED";
  }
  if(chosen){
   d.holdStress=v12Compact(V12.simulate(rows,V12.WARM+V12.TRAIN,V12.SPAN,chosen.variant,tf,true));
   d.qualified=d.holdBase.closed>=5&&d.holdStress.closed>=5&&d.holdBase.netR>0&&d.holdStress.netR>0&&!d.holdBase.halt&&!d.holdStress.halt;
  }else d.qualified=false;
  const reread=await v8Rows(db,key,barAdd(cal,job.cutoff,-(V12.SPAN-1),tf),job.cutoff,V12.SPAN);
  if(JSON.stringify(reread)!==job.snapshot_json){await db.prepare("UPDATE quorum_v12_jobs SET state='DATA_REJECTED',updated_at=? WHERE id=? AND state='RUNNING'").bind(now,job.id).run();return "V12_SNAPSHOT_CHANGED";}
  const state=d.qualified?"FROZEN":"HISTORICAL_REJECTED",forward=d.qualified?Math.max(barAdd(cal,job.cutoff,1,tf),firstBarAtOrAfter(cal,Math.ceil(now/tf)*tf,tf)):null;
  d.status=state;
  const writes=[db.prepare("UPDATE quorum_v12_jobs SET state=?,decision_json=?,forward_start=?,updated_at=? WHERE id=? AND state='RUNNING'").bind(state,JSON.stringify(d),forward,now,job.id),discoveryEvent(db,job.id+":decision",key,"V12_"+state,"V12 chronological training, stress and parameter neighbors; "+state,now)];
  if(d.qualified){
   const prior=await db.prepare("SELECT account_json FROM quorum_shadow_accounts WHERE symbol=? AND timeframe_seconds=? AND state='COMPLETED' ORDER BY updated_at DESC,id DESC LIMIT 1").bind(key[0],tf).first();
   const equity=prior?JSON.parse(prior.account_json).equity:25;
   const govOk=(await promotionGate(db,{artifactId:await govSha("v12|"+key.join("|")+"|"+d.variant.id)})).allowed;     // shared governance: shadow start needs a clean, registered lineage
   if(equity>0&&govOk)writes.push(db.prepare("INSERT OR IGNORE INTO quorum_shadow_accounts(id,symbol,provider,timeframe_seconds,strategy_json,forward_start,next_epoch,state,account_json,created_at,updated_at) SELECT ?,?,?,?,?,?,?,'ACTIVE',?,?,? WHERE NOT EXISTS (SELECT 1 FROM quorum_shadow_accounts WHERE symbol=? AND timeframe_seconds=? AND state IN ('ACTIVE','GAP_SUSPENDED'))").bind(job.id,...key,JSON.stringify({...d.variant,policy:V12.V12_POLICY}),forward,forward,JSON.stringify(Accept.initialBook(equity)),now,now,key[0],tf));
  }
  await db.batch(writes);
  return "V12_"+state;
 }
 const prior=await db.prepare("SELECT cutoff,forward_start,state FROM quorum_v12_jobs WHERE symbol=? AND provider=? AND timeframe_seconds=? ORDER BY cutoff DESC LIMIT 1").bind(...key).first();
 const rows=(await db.prepare("SELECT epoch,open,high,low,close FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=? AND epoch<=? ORDER BY epoch DESC LIMIT ?").bind(...key,now-tf,V12.SPAN).all()).results.reverse();
 const cal=streamCal(key,now-tf);
 if(rows.length!==V12.SPAN||!V12.validSample(rows,tf,cal))return "V12_AWAITING_CONTIGUOUS_HISTORY";
 const cutoff=rows.at(-1).epoch;
 if(v12Stale(cal,cutoff,now,tf))return "V12_STALE_HISTORY";
 if(prior&&cutoff<Math.max(barAdd(cal,prior.cutoff,V12.FORWARD,tf),prior.forward_start==null?(prior.forward_start??0)+(V12.FORWARD-1)*tf:barAdd(cal,prior.forward_start,V12.FORWARD-1,tf)))return "V12_AWAITING_NEW_WINDOW";
 // Prevent repeated attempts of same immutable hypothesis/cutoff; all variants
 // evaluated even when prior failures alter ordering. No holdout-based tuning.
 const past=(await db.prepare("SELECT decision_json FROM quorum_v12_jobs WHERE symbol=? AND provider=? AND timeframe_seconds=? AND state='COMPLETED' AND updated_at<? ORDER BY cutoff DESC LIMIT 30").bind(...key,rows[V12.WARM].epoch).all()).results;
 const variants=Accept.evolve(key[0],tf,past.flatMap(x=>{try{return [JSON.parse(x.decision_json)]}catch{return[]}}));
 for(const v of variants)await registerHypothesis(db,{engine:"v12",artifactId:await govSha("v12|"+key.join("|")+"|"+v.id),spec:{definition:v},symbol:key[0],provider:key[1],timeframe:tf,now});
 await db.prepare("INSERT OR IGNORE INTO quorum_v12_jobs(id,symbol,provider,timeframe_seconds,cutoff,state,snapshot_json,hypotheses_json,scores_json,created_at,updated_at) VALUES (?,?,?,?,?,'RUNNING',?,?,?,?,?)").bind([...key,V12.V12_POLICY,cutoff].join(":"),...key,cutoff,JSON.stringify(rows),JSON.stringify(variants),JSON.stringify({done:[],parts:[]}),now,now).run();
 return "V12_JOB_STARTED";
}
async function v12Supervisor(db,now){
 const slot=Math.floor(now/60);
 if(slot%5!==4)return null;
 // Do not delay an eligible recovery probe, or healthy recent collection.
 const gate=await db.prepare("SELECT status,next_probe_at FROM quorum_provider_gateway WHERE provider='DERIV_PUBLIC'").first();
 if(gate?.status==="OPEN"&&gate.next_probe_at<=now)return null;
 const markets=(await db.prepare("SELECT m.symbol,m.provider,m.timeframe_seconds,c.status,c.last_success_at,EXISTS(SELECT 1 FROM quorum_candles b WHERE b.symbol=m.symbol AND b.provider=m.provider AND b.timeframe_seconds=m.timeframe_seconds) hasData FROM quorum_markets m LEFT JOIN quorum_collectors c ON c.symbol=m.symbol AND c.provider=m.provider AND c.timeframe_seconds=m.timeframe_seconds WHERE m.enabled=1 AND m.provider IN ('BIQUOTE_AGGREGATE','DERIV_PUBLIC','DERIV_CTRADER_DEMO')").all()).results;
 const altGate=await db.prepare("SELECT status,next_probe_at FROM quorum_provider_gateway WHERE provider=?").bind(ALT).first();
 // Never defer a due recovery or a healthy stream that is behind its poll target.
 if(altGate?.status==="OPEN"&&altGate.next_probe_at<=now)return null;
 if(markets.some(m=>m.status==="ONLINE"&&now-(m.last_success_at??0)>420))return null;
 const eligible=markets.filter(m=>allowedProvider(m.symbol,m.timeframe_seconds,m.provider)).map(m=>({...m,key:[m.symbol,m.provider,m.timeframe_seconds]}));
 const workers=(await db.prepare("SELECT worker_id,heartbeat_at FROM quorum_workers WHERE worker_type='V12_SUPERVISOR'").all()).results;
 const chosen=Accept.chooseWork(eligible,workers,now);if(!chosen)return null;
 const key=chosen.key;
 const worker="v12:"+key.join(":");
 const claim=await db.prepare("INSERT INTO quorum_workers(worker_id,worker_type,status,heartbeat_at) VALUES (?,'V12_SUPERVISOR','RUNNING',?) ON CONFLICT(worker_id) DO UPDATE SET status='RUNNING',heartbeat_at=excluded.heartbeat_at WHERE quorum_workers.heartbeat_at<?").bind(worker,now,now-30).run();
 if(claim.meta?.changes!==1)return "V12_SLOT_ALREADY_CLAIMED";
 let status="V12_RESEARCH_DEFERRED";
 try{status=await v12JobStep(db,key,now)}catch{console.warn("Quorum V12 bounded research step deferred")}
 await db.prepare("UPDATE quorum_workers SET status=?,heartbeat_at=? WHERE worker_id=?").bind(status,now,worker).run();return status;
}

export function archiveRange(now,oldest,checkpoint,tf){
 if(![300,900].includes(tf)||!Number.isSafeInteger(oldest)||oldest<=0)throw Error("HISTORY_BOUNDARY");
 const end=checkpoint?.next_end??oldest;
 const target=Math.floor((now-30*86400)/tf)*tf;
 return end<=target?null:{from:Math.max(target,end-200*tf),end};
}
export function archivePage(p,symbol,tf,range,now){
 const interval=tf===300?"5m":tf===900?"15m":null;
 if(!interval||p?.symbol!==symbol||p.interval!==interval||!Array.isArray(p.bars)||p.bars.length>201)throw Error("BIQUOTE_HISTORY_IDENTITY");
 const closed=p.bars.filter(b=>b?.isOpen===false);
 if(p.bars.some(b=>typeof b?.isOpen!=="boolean"))throw Error("BIQUOTE_HISTORY_CANDLE_STATE");
 if(!closed.length)return [];
 const rows=parseBiquote({...p,bars:closed},symbol,tf,now);
 if(rows.some(r=>r[0]<range.from||r[0]>=range.end||r[0]+tf>range.end))throw Error("BIQUOTE_HISTORY_RANGE");
 return rows;
}
export async function collectArchive(env,now){
 if(Math.floor(now/60)%15!==7)return null;
 const db=env.RESEARCH_DB,gate=await db.prepare("SELECT * FROM quorum_provider_gateway WHERE provider=?").bind(ALT).first();
 if(!gate||gate.status!=="CLOSED"||gate.next_probe_at>now||gate.lease_until>now)return null;
 // Rotation is derived from persistent state, never from a stream count or the clock: the due stream whose last history activity
// (archive page, repair attempt or "nothing to repair" marker) is oldest goes next, so enabling, disabling, restarts and a
// failing provider cannot starve a stream. Boundary streams are due at most once per six hours (one marker row each).
 const states=(await db.prepare("SELECT m.symbol,m.timeframe_seconds,c.last_success_at,c.status,h.status hs,h.updated_at hu,(SELECT MAX(r.attempted_at) FROM quorum_v12_repairs r WHERE r.symbol=m.symbol AND r.provider=m.provider AND r.timeframe_seconds=m.timeframe_seconds) ra,(SELECT MAX(r.attempted_at) FROM quorum_v12_repairs r WHERE r.symbol=m.symbol AND r.provider=m.provider AND r.timeframe_seconds=m.timeframe_seconds AND r.from_epoch=0) scan FROM quorum_markets m LEFT JOIN quorum_collectors c ON c.symbol=m.symbol AND c.provider=m.provider AND c.timeframe_seconds=m.timeframe_seconds LEFT JOIN quorum_v12_history h ON h.symbol=m.symbol AND h.provider=m.provider AND h.timeframe_seconds=m.timeframe_seconds WHERE m.enabled=1 AND m.provider=?").bind(ALT).all()).results;
 // History must never replace live collection: it only runs while every enabled stream has a fresh successful poll.
 // STALE_OR_MARKET_CLOSED_UNVERIFIED is a successful poll that returned no newer bar (every weekend and daily break): there is no live bar to protect then.
 const POLLED_OK=["ONLINE","STALE_OR_MARKET_CLOSED_UNVERIFIED"];
 if(!states.length||states.some(m=>!POLLED_OK.includes(m.status)||now-(m.last_success_at??0)>240))return null;
 const BOUNDARY=["ARCHIVE_BOUNDARY_UNVERIFIED","TARGET_SEARCH_LIMIT_REACHED","HISTORY_REVIEW_REQUIRED"];
 const due=states.map(m=>({...m,boundary:BOUNDARY.includes(m.hs),last:Math.max(m.hu??0,m.ra??0)})).filter(m=>!m.boundary||now-(m.scan??0)>=6*3600)
  .sort((x,y)=>x.last-y.last||(x.symbol<y.symbol?-1:x.symbol>y.symbol?1:x.timeframe_seconds-y.timeframe_seconds));
 if(!due.length)return null;
 const m=due[0],key=[m.symbol,ALT,m.timeframe_seconds],tf=key[2];
 const checkpoint=m.hs?await db.prepare("SELECT * FROM quorum_v12_history WHERE symbol=? AND provider=? AND timeframe_seconds=?").bind(...key).first():null;
 const atBoundary=m.boundary;
 // A selected stream with nothing to do records that, so rotation moves on instead of re-selecting it every slot.
 const idle=async()=>{await db.prepare("INSERT INTO quorum_v12_repairs(symbol,provider,timeframe_seconds,from_epoch,end_epoch,attempted_at,status,inserted) VALUES (?,?,?,0,0,?,'GAP_SCAN_NO_ACTION',0) ON CONFLICT(symbol,provider,timeframe_seconds,from_epoch,end_epoch) DO UPDATE SET attempted_at=excluded.attempted_at").bind(...key,now).run();return null;};
 const oldest=(await db.prepare("SELECT MIN(epoch) oldest FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=?").bind(...key).first())?.oldest;
 if(!oldest)return idle();
 // A seven day scan is due for every stream once per six hours (and always for boundary streams); in between a progressing stream only checks two days.
 const deep=atBoundary||now-(m.scan??0)>=6*3600,lookback=deep?7*86400:2*86400;
 const recent=(await db.prepare("SELECT epoch FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=? AND epoch>=? ORDER BY epoch ASC LIMIT ?").bind(...key,now-lookback,deep?2200:600).all()).results;
 // Targeting uses the session calendar even before its 2026-12-07 research activation: it only avoids asking for bars that cannot exist.
 const holes=Accept.gapRanges(recent,tf,now,calendarFor(key[0],key[1]),lookback);
 // Bounded retry: a stored page is re-checked after six hours; an empty provider answer is re-asked at most once a day and at most
 // MAX_EMPTY_ASKS times in total, after which the gap is recorded as PROVIDER_HAS_NO_DATA and never requested again (an owner reset is a row delete).
 const MAX_EMPTY_ASKS=3,emptyAsks=st=>/^GAP_REPAIR_EMPTY_UNVERIFIED/.test(st)?Number(/:(\d+)$/.exec(st)?.[1]??1):0;
 const priorRepairs=new Map(),tried=new Set();
 if(holes.length)for(const r of (await db.prepare("SELECT from_epoch,status,attempted_at FROM quorum_v12_repairs WHERE symbol=? AND provider=? AND timeframe_seconds=? AND from_epoch>0").bind(...key).all()).results){
  priorRepairs.set(r.from_epoch,r);
  if(r.status==="PROVIDER_HAS_NO_DATA"||now-r.attempted_at<(emptyAsks(r.status)?86400:21600))tried.add(r.from_epoch);
 }
 const gap=holes.find(h=>!tried.has(h.from))??null;
 const repairing=!!gap;
 if(!repairing&&deep){const r=await idle();if(atBoundary)return r;}   // a clean deep scan is remembered for six hours; a progressing stream still archives below
 const range=repairing?gap:archiveRange(now,oldest,checkpoint,tf);
 if(!range)return idle();
 const claim=await db.prepare("UPDATE quorum_provider_gateway SET lease_until=? WHERE provider=? AND next_probe_at<=? AND lease_until<=?").bind(now+90,ALT,now,now).run();
 if(claim.meta?.changes!==1)return null;
 const save=(end,status,pages,empties)=>db.prepare("INSERT INTO quorum_v12_history(symbol,provider,timeframe_seconds,next_end,status,updated_at,pages,empty_pages) VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(symbol,provider,timeframe_seconds) DO UPDATE SET next_end=excluded.next_end,status=excluded.status,updated_at=excluded.updated_at,pages=excluded.pages,empty_pages=excluded.empty_pages").bind(...key,end,status,now,pages,empties);
 const settle=(status,failures,next)=>db.prepare("UPDATE quorum_provider_gateway SET status=?,reason=?,failures=?,next_probe_at=?,lease_until=0,updated_at=? WHERE provider=?").bind(failures?"OPEN":"CLOSED",status,failures,next,now,ALT);
 const pages=checkpoint?.pages??0,empty=checkpoint?.empty_pages??0;
 try{
  const q=new URLSearchParams({interval:tf===300?"5m":"15m",limit:"200",from:new Date(range.from*1000).toISOString(),to:new Date((range.end-1)*1000).toISOString()});
  const abort=new AbortController(),timer=setTimeout(()=>abort.abort(),12000);let r;try{r=await fetch("https://biquote.io/api/"+key[0]+"/ohlc?"+q,{redirect:"manual",signal:abort.signal,headers:{Accept:"application/json"}})}catch(error){throw Error("BIQUOTE_NETWORK_"+networkClass(error,abort.signal.aborted))}finally{clearTimeout(timer)}
  if(!r.ok){const error=Error("BIQUOTE_HTTP_"+r.status);const raw=r.headers.get("Retry-After");const secs=raw&&/^\d+$/.test(raw)?Number(raw):raw?Math.max(0,Math.ceil((Date.parse(raw)-Date.now())/1000)):0;error.retryAfter=Number.isFinite(secs)?secs:0;try{await r.body?.cancel()}catch{}throw error;}
  const raw=await r.text();if(raw.length>250000)throw Error("BIQUOTE_HISTORY_OVERSIZE");
  const rows=archivePage(JSON.parse(raw),key[0],tf,range,now);
  // An empty or partial page does not imply session closure or continuous coverage.
  // Page range <=200 aligned epochs, strict boundary; preserve original stored OHLC.
  const known=(await db.prepare("SELECT epoch,open,high,low,close FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=? AND epoch>=? AND epoch<?").bind(...key,range.from,range.end).all()).results;
  const repair=missingClosedBars(rows,known,null,tf);
  if(repair.conflicts)throw Error("BIQUOTE_HISTORY_REVISION_CONFLICT");
  const writes=[];
  for(let j=0;j<repair.missing.length;j+=8){const c=repair.missing.slice(j,j+8);writes.push(db.prepare("INSERT OR IGNORE INTO quorum_candles(symbol,provider,timeframe_seconds,epoch,open,high,low,close,volume) VALUES "+c.map(()=>"(?,?,?,?,?,?,?,?,?)").join(",")).bind(...c.flatMap(b=>[...key,...b])));}
  const empties=rows.length?0:empty+1,status=empties>=3?"ARCHIVE_BOUNDARY_UNVERIFIED":range.from<=Math.floor((now-30*86400)/tf)*tf?"TARGET_SEARCH_LIMIT_REACHED":rows.length?"HISTORY_PAGE_STORED":"HISTORY_EMPTY_RANGE_UNVERIFIED";
  const asks=repairing&&!rows.length?emptyAsks(priorRepairs.get(range.from)?.status??"")+1:0;
  const outcome=repairing?(rows.length?"GAP_REPAIR_PAGE_STORED":asks>=MAX_EMPTY_ASKS?"PROVIDER_HAS_NO_DATA":"GAP_REPAIR_EMPTY_UNVERIFIED:"+asks):status;
  if(repairing)writes.push(db.prepare("INSERT INTO quorum_v12_repairs(symbol,provider,timeframe_seconds,from_epoch,end_epoch,attempted_at,status,inserted) VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(symbol,provider,timeframe_seconds,from_epoch,end_epoch) DO UPDATE SET attempted_at=excluded.attempted_at,status=excluded.status,inserted=excluded.inserted").bind(...key,range.from,range.end,now,outcome,repair.missing.length));else writes.push(save(range.from,status,pages+1,empties));
  writes.push(settle(outcome,0,now),db.prepare("INSERT INTO quorum_system_events(event_type,component,severity,message) VALUES ('HISTORY_BACKFILL',?,'INFO',?)").bind(key.join(":"),outcome+" | "+repair.missing.length+" immutable new candles"));
  await db.batch(writes);return outcome;
 }catch(error){const msg=String(error?.message??""),status=/^BIQUOTE_[A-Z0-9_]{1,64}$/.test(msg)?msg:"BIQUOTE_HISTORY_FAILED",fail=Math.min(12,(gate.failures??0)+1);
  const checkpointWrite=repairing?db.prepare("INSERT INTO quorum_v12_repairs(symbol,provider,timeframe_seconds,from_epoch,end_epoch,attempted_at,status,inserted) VALUES (?,?,?,?,?,?,?,0) ON CONFLICT(symbol,provider,timeframe_seconds,from_epoch,end_epoch) DO UPDATE SET attempted_at=excluded.attempted_at,status=excluded.status").bind(...key,range.from,range.end,now,status):save(range.end,status,pages,empty);await db.batch([checkpointWrite,settle(status,fail,now+alternativeCooldown(fail,status,error?.retryAfter))]);return status;
 }
}
async function collectScheduled(env,now){
 const db=env.RESEARCH_DB,d=await db.prepare("SELECT status,next_probe_at,lease_until FROM quorum_provider_gateway WHERE provider='DERIV_PUBLIC'").first();
 if(d?.status==="OPEN"&&d.next_probe_at<=now&&d.lease_until<=now)return collectOne(env);
 if(ctCollectionAllowed(env)){const ct=await collectCT(env,now);if(ct!=="CT_NOT_DUE")return ct;}
 const archive=await collectArchive(env,now);if(archive)return archive;
 if(d?.next_probe_at>now||Math.floor(now/60)%2===1){
  // Six Biquote streams share one lease: poll up to three due streams per visit so each stays fresh.
  let r=await collectAlternative(env,now);
  for(let extra=0;extra<2&&typeof r==="object"&&r&&!/^BIQUOTE_/.test(r.status??"BIQUOTE_");extra++){const next=await collectAlternative(env,now);if(next==="ALTERNATIVE_NOT_DUE"||next==="ALTERNATIVE_COOLDOWN")break;r=next;}
  if(r!=="ALTERNATIVE_NOT_DUE"&&r!=="ALTERNATIVE_COOLDOWN")return r;
  if(d?.next_probe_at>now)return "PROVIDER_CIRCUIT_OPEN";
 }
 return collectOne(env);
}
export function compareProviders(a,b,tf){
 const map=new Map(b.map(x=>[x.epoch,x]));let overlap=0,pairs=0,agree=0,abs=0;
 for(let i=0;i<a.length;i++){const x=a[i],y=map.get(x.epoch);if(!y)continue;overlap++;const prev=a[i-1],yp=map.get(x.epoch-tf);if(prev?.epoch!==x.epoch-tf||!yp||!(prev.close>0)||!(yp.close>0))continue;const ra=x.close/prev.close-1,rb=y.close/yp.close-1;pairs++;if(Math.sign(ra)===Math.sign(rb))agree++;abs+=Math.abs(ra-rb)*10000;}
 return {overlap,pairs,directionAgreement:pairs?agree/pairs:null,meanAbsoluteReturnDifferenceBps:pairs?abs/pairs:null,status:pairs>=30?"DESCRIPTIVE_AGGREGATE_COMPARISON":"INSUFFICIENT_OVERLAP"};
}

async function collectOne(env) {
  const db = env.RESEARCH_DB;
  const now = Math.floor(Date.now()/1000);
  const market = await db.prepare(`
    SELECT m.symbol, m.provider, m.provider_symbol, m.timeframe_seconds, c.last_candle_epoch, c.last_attempt_at, c.failure_count, c.status, c.last_success_at
    FROM quorum_markets m LEFT JOIN quorum_collectors c
      ON c.symbol=m.symbol AND c.provider=m.provider
      AND c.timeframe_seconds=m.timeframe_seconds
    WHERE m.enabled=1 AND m.provider='DERIV_PUBLIC'
      AND ((m.symbol IN ('STEP_INDEX','US30','BTCUSD') AND m.timeframe_seconds=300)
        OR (m.symbol='XAUUSD' AND m.timeframe_seconds IN (300,900)))
    ORDER BY COALESCE(c.last_attempt_at,0),m.symbol,m.timeframe_seconds LIMIT 4
  `).all();
  const candidates=market.results;
  if (!candidates.length) return "NO_ENABLED_STREAMS";
  const gateway=await db.prepare("SELECT status,next_probe_at,lease_until FROM quorum_provider_gateway WHERE provider='DERIV_PUBLIC'").first();
  if(!gateway)throw Error("GATEWAY_SCHEMA_MISSING");
  if(gateway.next_probe_at>now||gateway.lease_until>now)return "PROVIDER_CIRCUIT_OPEN";
  if(candidates.some(m=>m.status==="DERIV_API_RateLimit"&&now-(m.last_attempt_at??0)<120))return "PROVIDER_GLOBAL_COOLDOWN";
  const history=await db.prepare("SELECT status,heartbeat_at FROM quorum_workers WHERE worker_id='cloud-history-backfill'").first();
  if(history?.status==="DERIV_API_RateLimit"&&now-history.heartbeat_at<120)return "PROVIDER_GLOBAL_COOLDOWN";
  // One provider request per invocation. A historical page may replace a live
  // slot only when every configured stream has a recent successful poll.
  const calendar=await db.prepare("SELECT status,heartbeat_at FROM quorum_workers WHERE worker_id='cloud-session-calendar'").first();
  if(calendar?.status==="DERIV_API_RateLimit"&&now-calendar.heartbeat_at<120)return "PROVIDER_GLOBAL_COOLDOWN";
  const recovering=gateway.status==="OPEN";
  const calendarDue=!recovering&&Math.floor(now/60)%60===5&&now-(calendar?.heartbeat_at??0)>=3600&&candidates.every(m=>!m.failure_count&&now-(m.last_success_at??0)<=420);
  const backfill=recovering?null:chooseBackfill(candidates,now,history);
  // The GitHub Actions collector (cloud/collector) feeds Step Index from a different address; while its heartbeat is
  // fresh and healthy this poller stays quiet, and it resumes by itself as the fallback when that heartbeat goes stale.
  const gh=await db.prepare("SELECT status,heartbeat_at FROM quorum_workers WHERE worker_id='github-deriv-collector'").first();
  const ghFresh=githubCollectorFresh(gh,now);
  const due=m=>!(ghFresh&&m.symbol==="STEP_INDEX")&&now-(m.last_attempt_at??0)>=Math.max(retryDelay(m.failure_count,m.status),m.failure_count?0:pollInterval(m));
  // Step Index is the only Deriv-primary stream; gold is a duplicate of Biquote, so it polls less often and yields first.
  const eligible=recovering?(candidates.find(m=>m.symbol==="STEP_INDEX")??candidates[0]):(candidates.find(m=>m.symbol==="STEP_INDEX"&&due(m))??candidates.find(due));
  if(!calendarDue&&!backfill&&!eligible)return "PROVIDER_COOLDOWN";
  if(!await acquireGateway(db,now))return "PROVIDER_CIRCUIT_OPEN";
  let result;
  try{
    result=calendarDue?await collectCalendar(env,now):backfill?await collectHistory(env,backfill,now):await collectMarket(env,eligible,now);
    const status=typeof result==="string"?result:result.status;
    await settleGateway(db,Math.floor(Date.now()/1000),status,result?.retryAfter);
    return result;
  }catch(error){
    await settleGateway(db,Math.floor(Date.now()/1000),"DERIV_GATEWAY_INTERNAL_ERROR");
    throw error;
  }
}
export function githubCollectorFresh(row,now){return row?.status==="ONLINE"&&Number.isFinite(row.heartbeat_at)&&now-row.heartbeat_at<720;}
export function pollInterval(m){return m.symbol==="STEP_INDEX"?180:m.timeframe_seconds>=900?600:300;}
// Recent market polls take priority over optional historical collection.
export function chooseBackfill(markets,now,history){
  if(!markets.length||Math.floor(now/60)%15!==0||now-(history?.heartbeat_at??0)<900)return null;
  // A failing duplicate stream (gold also comes from Biquote) must not starve history for the others,
  // but the primary Deriv stream must be healthy: live polls always outrank history.
  const healthy=markets.filter(m=>!m.failure_count&&m.last_success_at&&now-m.last_success_at<=420&&m.last_candle_epoch);
  if(!healthy.length||markets.some(m=>m.symbol==="STEP_INDEX"&&!healthy.includes(m)))return null;
  const sorted=healthy.slice().sort((a,b)=>a.symbol.localeCompare(b.symbol)||a.timeframe_seconds-b.timeframe_seconds);
  return sorted[Math.floor(now/900)%sorted.length];
}
export function historicalPage(payload,pair,tf,end,continuous){
  if(!Number.isSafeInteger(end)||end<=0||Number(payload?.echo_req?.end)!==end)throw Error("HISTORY_BOUNDARY_MISMATCH");
  const parsed=parseDeriv(payload,pair,end+1,null,continuous,tf);
  if(!parsed.candles.length||parsed.candles.some(r=>r[0]+tf>end+1))throw Error("HISTORY_EMPTY_OR_OUTSIDE_BOUNDARY");
  return parsed.candles;
}
async function collectHistory(env,market,now){
  const db=env.RESEARCH_DB,key=[market.symbol,market.provider,market.timeframe_seconds],tf=key[2],pair=DERIV[key[0]];
  const worker="cloud-history-backfill";
  const save=(status)=>db.prepare("INSERT INTO quorum_workers(worker_id,worker_type,status,heartbeat_at) VALUES (?,'HISTORY_BACKFILL',?,?) ON CONFLICT(worker_id) DO UPDATE SET status=excluded.status,heartbeat_at=excluded.heartbeat_at").bind(worker,status,now);
  await save("RUNNING").run();
  try{
    if(!pair||pair!==market.provider_symbol||!allowedFocus(key[0],tf))throw Error("MARKET_MAPPING_INVALID");
    const earliest=(await db.prepare("SELECT MIN(epoch) AS oldest FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=?").bind(...key).first())?.oldest;
    if(!earliest||earliest<=now-7*86400){await save("HISTORY_TARGET_REACHED").run();return "HISTORY_TARGET_REACHED";}
    const end=earliest-1,payload=await gatewayRequest(pair,tf,end),rows=historicalPage(payload,pair,tf,end,key[0]==="STEP_INDEX");
    if(rows.at(-1)[0]>=earliest)throw Error("HISTORY_BOUNDARY_MISMATCH");
    const bounded=rows.filter(r=>r[0]>=now-7*86400);
    const writes=[];
    for(let i=0;i<bounded.length;i+=8){const chunk=bounded.slice(i,i+8);writes.push(db.prepare("INSERT OR IGNORE INTO quorum_candles(symbol,provider,timeframe_seconds,epoch,open,high,low,close,volume) VALUES "+chunk.map(()=>"(?,?,?,?,?,?,?,?,?)").join(",")).bind(...chunk.flatMap(r=>[...key,...r])));}
    writes.push(save("HISTORY_PAGE_STORED"),db.prepare("INSERT INTO quorum_system_events(event_type,component,severity,message) VALUES ('HISTORY_BACKFILL',?,'INFO',?)").bind(key[0]+":"+tf,bounded.length+" older closed bars offered for immutable insertion"));
    await db.batch(writes);return "HISTORY_PAGE_STORED";
  }catch(error){
    const msg=String(error?.message??"");
    const status=/^DERIV_[A-Za-z0-9_]{1,64}$/.test(msg)?msg:"HISTORY_PAGE_REJECTED";
    await save(status).run();
    return {status,retryAfter:error?.retryAfter};
  }
}
async function collectMarket(env,market,now){
  const db=env.RESEARCH_DB;
  const symbol=market.symbol, pair=DERIV[symbol];
  const tf=market.timeframe_seconds;
  const key=[symbol,market.provider,tf];
  await db.prepare(`
    INSERT INTO quorum_collectors
      (symbol,provider,timeframe_seconds,last_attempt_at,status)
    VALUES (?,?,?,?,'COLLECTING')
    ON CONFLICT(symbol,provider,timeframe_seconds)
    DO UPDATE SET last_attempt_at=excluded.last_attempt_at,status='COLLECTING'
  `).bind(...key,now).run();
  let stage="MAPPING";
  try {
    if (!pair || pair!==market.provider_symbol || !allowedFocus(symbol,tf)) throw new Error("MARKET_MAPPING_INVALID");
    const last=market.last_candle_epoch ?? null;
    stage="DERIV_REQUEST";
    const payload=await gatewayRequest(pair,tf);
    stage="CANDLE_VALIDATION";
    // Validate the returned history independently of the last stored timestamp.
    // Insert only missing closed bars; never mutate earlier observations.
    const parsed=parseDeriv(payload,pair,now,null,symbol==="STEP_INDEX",tf);
    const {excludedLeadingEpoch}=parsed;
    if(!parsed.candles.length&&last===null)throw new Error("NO_CLOSED_CANDLES");
    const known=parsed.candles.length?(await db.prepare("SELECT epoch,open,high,low,close FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=? AND epoch>=? AND epoch<=?").bind(...key,parsed.candles[0][0],parsed.candles.at(-1)[0]).all()).results:[];
    const repair=missingClosedBars(parsed.candles,known,last,tf);
    const candles=repair.missing,gap=parsed.gap||repair.gap;
    const latest=Math.max(last??0,parsed.candles.at(-1)?.[0]??0);
    if(!latest)throw new Error("NO_CLOSED_CANDLES");
    stage="D1_PREPARE";
    const statements=[];
    // 8 rows * 9 bound values = 72, below D1's 100-parameter statement limit.
    for (let i=0;i<candles.length;i+=8) {
      const chunk=candles.slice(i,i+8);
      statements.push(db.prepare(`
        INSERT OR IGNORE INTO quorum_candles
        (symbol,provider,timeframe_seconds,epoch,open,high,low,close,volume)
        VALUES ${chunk.map(()=>"(?,?,?,?,?,?,?,?,?)").join(",")}
      `).bind(...chunk.flatMap(row=>[...key,...row])));
    }
    const status=repair.conflicts?"DATA_REVISION_CONFLICT":now-(latest+tf)>Math.max(900,3*tf)?"STALE_OR_MARKET_CLOSED_UNVERIFIED":gap?"HISTORY_GAP_UNVERIFIED":"ONLINE";
    if(excludedLeadingEpoch!==undefined && (last===null||excludedLeadingEpoch>last)) statements.push(db.prepare(`
      INSERT INTO quorum_system_events(event_type,component,severity,message)
      VALUES ('LEADING_FRAGMENT_EXCLUDED',?,'INFO',?)
    `).bind(symbol+":"+tf,"Off-grid first history candle excluded; epoch="+excludedLeadingEpoch));
    if(repair.repaired>0) statements.push(db.prepare("INSERT INTO quorum_system_events(event_type,component,severity,message) VALUES ('CANDLE_RECOVERY',?,'INFO',?)").bind(symbol+":"+tf,repair.repaired+" missing closed bars recovered without rewriting history"));
    if(repair.conflicts>0) statements.push(db.prepare("INSERT INTO quorum_system_events(event_type,component,severity,message) VALUES ('CANDLE_REVISION_CONFLICT',?,'WARNING',?)").bind(symbol+":"+tf,repair.conflicts+" provider revisions differ from stored evidence; original values preserved"));
    if(gap) statements.push(db.prepare(`
      INSERT INTO quorum_system_events(event_type,component,severity,message)
      VALUES ('CANDLE_GAP',?,'WARNING',?)
    `).bind(symbol+":"+tf,symbol==="STEP_INDEX"?"Missing candles in a 24/7 market; no session closure explains this gap":"Session-market gap requires calendar validation"));
    statements.push(db.prepare(`
      UPDATE quorum_collectors
      SET last_candle_epoch=MAX(COALESCE(last_candle_epoch,0),?),
          last_success_at=?,status=?,failure_count=0
      WHERE symbol=? AND provider=? AND timeframe_seconds=?
    `).bind(latest,now,status,...key));
    stage="D1_BATCH";
    await db.batch(statements);
    return {status,key,researchReady:!repair.conflicts&&now-(latest+tf)<=Math.max(900,3*tf)};
  } catch (error) {
    const known=["PROVIDER_RESPONSE_INVALID","PROVIDER_ROW_COUNT","INVALID_CANDLE",
      "HISTORY_GAP","MARKET_MAPPING_INVALID","PROVIDER_HTTP_ERROR","NO_CLOSED_CANDLES",
      "DERIV_UPGRADE_FAILED","DERIV_TIMEOUT","DERIV_SOCKET_ERROR","DERIV_SOCKET_CLOSED"];
    const detail=String(error?.message??"");
    const status=known.includes(detail)||/^DERIV_[A-Za-z0-9_]{1,64}$/.test(detail)
      ?detail:stage+"_FAILED";
    // Do not persist arbitrary exception text or provider payloads. Preserve safe error class and stage.
    const errorType=typeof error?.name==="string"&&/^[A-Za-z0-9_]{1,40}$/.test(error.name)?error.name:"Error";
    await db.prepare(`
      UPDATE quorum_collectors SET status=?,failure_count=failure_count+1
      WHERE symbol=? AND provider=? AND timeframe_seconds=?
    `).bind(status,...key).run();
    console.warn("Quorum collector blocked",symbol,tf,status,stage,errorType);
    try {
      await db.prepare(`INSERT INTO quorum_system_events(event_type,component,severity,message)
        VALUES ('COLLECTION_ERROR',?,'WARNING',?)`)
        .bind(symbol+":"+tf,stage+" | "+status+" | "+errorType).run();
    }catch{console.warn("Quorum diagnostic event write failed",symbol,tf);}
    return {status,key,retryAfter:error?.retryAfter};
  }
}

async function offlineResearch(db,now){
  const market=await db.prepare("SELECT m.symbol,m.provider,m.timeframe_seconds FROM quorum_markets m LEFT JOIN quorum_workers w ON w.worker_id='research:'||m.symbol||':'||m.provider||':'||m.timeframe_seconds WHERE m.enabled=1 AND m.provider IN ('DERIV_PUBLIC','BIQUOTE_AGGREGATE','DERIV_CTRADER_DEMO') AND ((m.symbol IN ('STEP_INDEX','US30','BTCUSD') AND m.timeframe_seconds=300) OR (m.symbol='XAUUSD' AND m.timeframe_seconds IN (300,900))) AND EXISTS (SELECT 1 FROM quorum_candles b WHERE b.symbol=m.symbol AND b.provider=m.provider AND b.timeframe_seconds=m.timeframe_seconds) ORDER BY COALESCE(w.heartbeat_at,0),m.symbol,m.timeframe_seconds LIMIT 1").first();
  if(!market||!allowedProvider(market.symbol,market.timeframe_seconds,market.provider))return;
  const key=[market.symbol,market.provider,market.timeframe_seconds],tf=key[2];
  const pending=await db.prepare("SELECT policy,forward_start FROM quorum_cloud_trials WHERE symbol=? AND provider=? AND timeframe_seconds=? AND state='FROZEN' ORDER BY cutoff LIMIT 1").bind(...key).first();
  const shadow=await db.prepare("SELECT next_epoch FROM quorum_shadow_accounts WHERE symbol=? AND provider=? AND timeframe_seconds=? AND state IN ('ACTIVE','GAP_SUSPENDED') LIMIT 1").bind(...key).first();
  let status="OFFLINE_AWAITING_CLOSED_DATA";
  if(shadow&&shadow.next_epoch+tf<=now){
    status=await shadowCycle(db,key,now);
  }else if(pending){
    const warm=pending.policy==="research-v3"?40:pending.policy==="discovery-v2"?30:21;
    const count=pending.policy==="research-v3"?48:24;
    const from=pending.forward_start-warm*tf,end=pending.forward_start+(count-1)*tf;
    if(now>=end+tf){
      const bars=await v8Rows(db,key,from,end,warm+count);
      if(bars.length===warm+count&&bars[0].epoch===from&&validWindow(bars,tf))status=await nextResearchCycle(db,key,now);
    }
  }else{
    const job=await db.prepare("SELECT variants_json,scores_json FROM quorum_v8_jobs WHERE symbol=? AND provider=? AND timeframe_seconds=? AND state='RUNNING' LIMIT 1").bind(...key).first();
    if(job&&JSON.parse(job.scores_json).length<JSON.parse(job.variants_json).length)status=await nextResearchCycle(db,key,now);
    else{
      const dirty=await db.prepare("SELECT id FROM quorum_cloud_trials WHERE symbol=? AND provider=? AND timeframe_seconds=? AND policy=? AND state='COMPLETED' AND NOT EXISTS (SELECT 1 FROM quorum_lifecycle_checkpoints c WHERE c.trial_id=quorum_cloud_trials.id) ORDER BY cutoff LIMIT 1").bind(...key,V8).first();
      if(dirty)status=await persistLifecycle(db,key,dirty.id,now);
    }
  }
  await db.prepare("INSERT INTO quorum_workers(worker_id,worker_type,status,heartbeat_at) VALUES (?,'RESEARCH',?,?) ON CONFLICT(worker_id) DO UPDATE SET status=excluded.status,heartbeat_at=excluded.heartbeat_at").bind("research:"+key.join(":"),status,now).run();
}
// Feed watchdog: a stalled live feed becomes a visible FEED_STALE event instead of a silent gap. Checked every 5 minutes.
export const WATCHED=[["STEP_INDEX","DERIV_PUBLIC",300,"24/7"],["XAUUSD","BIQUOTE_AGGREGATE",300,"session"],["XAUUSD","BIQUOTE_AGGREGATE",900,"session"],["US30","BIQUOTE_AGGREGATE",300,"session"],["BTCUSD","BIQUOTE_AGGREGATE",300,"24/7"]];
export function marketClosed(kind,now){
  if(kind==="24/7")return false;
  const d=new Date(now*1000),dow=d.getUTCDay(),h=d.getUTCHours();
  const reopening=h===23&&d.getUTCMinutes()<20; // the break runs to 23:00 UTC in winter; the first bar after it is not complete yet
  return dow===6||(dow===5&&h>=21)||(dow===0&&h<22)||h===21||h===22||reopening; // weekend and the daily break (approximate, errs towards silence)
}
export async function feedWatchdog(db,now){
  if(now%300>=60)return 0;
  let raised=0;
  for(const [symbol,provider,tf,kind] of WATCHED){
    if(marketClosed(kind,now))continue;
    const row=await db.prepare("SELECT MAX(epoch) AS last FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=?").bind(symbol,provider,tf).first();
    const limit=tf===300?1800:3600;
    if(row?.last&&now-(row.last+tf)<=limit)continue;
    const component=`${symbol}:${provider}:${tf}`;
    const recent=await db.prepare("SELECT 1 AS x FROM quorum_system_events WHERE event_type='FEED_STALE' AND component=? AND created_at>?").bind(component,now-1800).first();
    if(recent)continue;
    const mins=row?.last?Math.round((now-(row.last+tf))/60):null;
    await db.prepare("INSERT INTO quorum_system_events(event_type,component,severity,message,created_at) VALUES ('FEED_STALE',?,'WARNING',?,?)").bind(component,mins===null?"No candles stored for this feed":`Latest closed candle is ${mins} minutes old`,now).run();
    raised++;
  }
  return raised;
}

// Stale means a bar SHOULD have arrived and did not. With an evidence-backed session calendar the next expected bar is the first one after the
// last bar that the calendar says is open, so a weekend or daily break is not staleness; without a calendar the strict rule is kept.
// Holidays and early closes are not modelled, so those still surface as stale (fail closed).
export function v12Stale(cal,cutoff,now,tf){
 const grace=Math.max(900,3*tf);
 const due=cal&&typeof cal.next==="function"?cal.next(cutoff,tf):cutoff+tf;
 return now-due>grace;
}
// Economic calendar fallback: one slot every 15 minutes, only while the GitHub Actions news collector has gone quiet.
export async function newsCycle(db,now,runner=runNews){
  if(now%900>=60)return "NOT_DUE";
  const gh=await db.prepare("SELECT status,heartbeat_at FROM quorum_workers WHERE worker_id='github-news-collector'").first();
  if(gh&&Number.isFinite(gh.heartbeat_at)&&now-gh.heartbeat_at<1200&&(gh.status==="ONLINE"||String(gh.status).startsWith("PARTIAL_")))return "GITHUB_NEWS_FRESH";
  // Rate-limit backoff: a 429 from the public calendar feed means "stop asking". Wait an hour before the fallback tries again.
  const own=await db.prepare("SELECT status,heartbeat_at FROM quorum_workers WHERE worker_id='worker-news-collector'").first();
  if(own&&Number.isFinite(own.heartbeat_at)&&String(own.status).includes("429")&&now-own.heartbeat_at<3600)return "RATE_LIMIT_BACKOFF";
  const query=async(sql,params=[])=>(await db.prepare(sql).bind(...params).all()).results??[];
  return (await runner({query,now,workerId:"worker-news-collector"})).status;
}
// ---- D1 read budget -------------------------------------------------------------------------------------------------
// D1 free tier: 5M rows read per UTC day, then every query fails until 00:00 UTC (the 2026-12-03 incident). The scheduled run counts
// the rows it reads (meta.rows_read), keeps a per-day total, and sheds non-essential work as the total climbs. Candle collection
// is never shed. Dashboard and API reads and the GitHub collectors are not counted here, so the soft budget is set below the cap.
export const READ_BUDGET={daily:4_000_000,constrained:0.7,critical:0.95};
const RAW=Symbol("raw"),SQL=Symbol("sql");
// Per-statement profile: rows read and call count by normalised SQL, accumulated in memory and flushed at most once per
// PROFILE_FLUSH_SECONDS so profiling itself costs about 12 writes per ten minutes.
export const PROFILE_FLUSH_SECONDS=600,PROFILE_TOP=12;
const PROFILE={sigs:new Map(),flushedAt:0};
export const sqlSignature=sql=>String(sql).replace(/\s+/g," ").trim().slice(0,160);
function noteStatement(sql,meta){
  if(!sql)return;const sig=sqlSignature(sql),e=PROFILE.sigs.get(sig)??{calls:0,rows:0};
  e.calls++;e.rows+=Number(meta?.rows_read)||0;PROFILE.sigs.set(sig,e);
  if(PROFILE.sigs.size>200){const keep=[...PROFILE.sigs].sort((a,b)=>b[1].rows-a[1].rows).slice(0,100);PROFILE.sigs=new Map(keep);}
}
// Read categories: operation:table:shape only (no parameters, no row contents). At most CATEGORY_MAX distinct keys are kept in memory and
// CATEGORY_TOP are written per flush, so the counters cost a few dozen writes an hour and never grow with data.
export const CATEGORY_MAX=60,CATEGORY_TOP=10;
const CATS={map:new Map(),flushedAt:0};
export function sqlCategory(sql){
  const q=String(sql).replace(/\s+/g," ").trim(),op=(q.match(/^\s*(\w+)/)?.[1]||"other").toLowerCase();
  const table=(q.match(/\b(?:FROM|INTO|UPDATE)\s+([A-Za-z_]\w*)/i)?.[1]||"unknown").toLowerCase();
  let shape="";
  if(table==="quorum_candles"&&op==="select"){
    shape=/MAX\(\s*epoch/i.test(q)?"latest_epoch":/COUNT\(/i.test(q)?"count":/ORDER BY epoch DESC LIMIT/i.test(q)?"newest_window":/epoch>=\?\s+AND epoch<=\?/i.test(q)?"range":/epoch>=\?/i.test(q)?"since":/epoch<=\?/i.test(q)?"before":"other";}
  return op+":"+table+(shape?":"+shape:"");
}
function noteCategory(sql,meta,source){
  if(!sql)return;const key=source+"|"+sqlCategory(sql),e=CATS.map.get(key)??{calls:0,rows:0};
  e.calls++;e.rows+=Number(meta?.rows_read)||0;CATS.map.set(key,e);
  if(CATS.map.size>CATEGORY_MAX)CATS.map=new Map([...CATS.map].sort((a,b)=>b[1].rows-a[1].rows).slice(0,Math.floor(CATEGORY_MAX/2)));
}
export async function flushReadCategories(rawDb,now,force=false){
  if(!force&&now-CATS.flushedAt<3600)return 0;
  CATS.flushedAt=now;
  const top=[...CATS.map].sort((a,b)=>b[1].rows-a[1].rows).slice(0,CATEGORY_TOP).filter(([,e])=>e.rows>0);
  CATS.map=new Map();
  if(!top.length)return 0;
  try{
    await rawDb.batch(top.map(([k,e])=>rawDb.prepare("INSERT INTO quorum_query_profile(day,sig,calls,rows_read,updated_at) VALUES (?,?,?,?,?) ON CONFLICT(day,sig) DO UPDATE SET calls=calls+excluded.calls,rows_read=rows_read+excluded.rows_read,updated_at=excluded.updated_at").bind(budgetDay(now),"CAT|"+k,e.calls,e.rows,now)));
    return top.length;
  }catch{return 0;}
}
export function meteredDb(db,tally,source="worker"){
  const add=(m,sql)=>{tally.reads+=Number(m?.rows_read)||0;tally.writes+=Number(m?.rows_written)||0;noteStatement(sql,m);noteCategory(sql,m,source);};
  const wrap=(real,sql)=>new Proxy({},{get(_,k){
    if(k===RAW)return real;
    if(k===SQL)return sql;
    if(k==="bind")return (...a)=>wrap(real.bind(...a),sql);
    if(k==="all")return async()=>{const r=await real.all();add(r?.meta,sql);return r;};
    if(k==="run")return async()=>{const r=await real.run();add(r?.meta,sql);return r;};
    if(k==="first")return async(col)=>{ // first() carries no meta, so read through all() to count it
      if(typeof real.all!=="function")return real.first(col);
      const r=await real.all();add(r?.meta,sql);const row=r?.results?.[0]??null;return col===undefined?row:(row?row[col]:null);};
    const v=real[k];return typeof v==="function"?v.bind(real):v;}});
  return {prepare:sql=>wrap(db.prepare(sql),sql),batch:async list=>{const out=await db.batch(list.map(x=>x?.[RAW]??x));out.forEach((r,i)=>add(r?.meta,list[i]?.[SQL]));return out;},
    exec:(...a)=>db.exec(...a),[Symbol.for("quorum.rawdb")]:db};   // the raw handle is a stable key for caches: each request gets a new metered wrapper
}
// Flushes the heaviest statements into quorum_query_profile (additive table in cloud/lab-schema.sql; a missing table is ignored).
export async function flushQueryProfile(rawDb,now,force=false){
  if(!force&&now-PROFILE.flushedAt<PROFILE_FLUSH_SECONDS)return 0;
  PROFILE.flushedAt=now;
  const top=[...PROFILE.sigs].sort((a,b)=>b[1].rows-a[1].rows).slice(0,PROFILE_TOP).filter(([,e])=>e.rows>0);
  PROFILE.sigs=new Map();
  if(!top.length)return 0;
  try{
    await rawDb.batch(top.map(([sig,e])=>rawDb.prepare("INSERT INTO quorum_query_profile(day,sig,calls,rows_read,updated_at) VALUES (?,?,?,?,?) ON CONFLICT(day,sig) DO UPDATE SET calls=calls+excluded.calls,rows_read=rows_read+excluded.rows_read,updated_at=excluded.updated_at").bind(budgetDay(now),sig,e.calls,e.rows,now)));
    return top.length;
  }catch{return 0;}
}
export const budgetDay=now=>new Date(now*1000).toISOString().slice(0,10);
export function budgetLevel(rowsRead,budget=READ_BUDGET){
  const used=rowsRead/budget.daily;
  return used>=budget.critical?"CRITICAL":used>=budget.constrained?"CONSTRAINED":"NORMAL";
}
export const BUDGET_COVERAGE="Counted: Worker scheduled runs, Worker HTTP requests (a lower bound: flushed at most once a minute per isolate) and the two GitHub collectors. Not counted: queries from the Cloudflare dashboard, MCP tools or wrangler. The Cloudflare D1 metrics page is the authoritative total.";
export async function readBudgetLevel(db,now,budget=READ_BUDGET){
  try{
    const rows=(await db.prepare("SELECT source,rows_read FROM quorum_read_budget WHERE day=?").bind(budgetDay(now)).all()).results??[];
    const rowsRead=rows.reduce((n,r)=>n+(Number(r.rows_read)||0),0);
    return {level:budgetLevel(rowsRead,budget),rowsRead,bySource:Object.fromEntries(rows.map(r=>[r.source,Number(r.rows_read)||0])),coverage:BUDGET_COVERAGE};
  }catch{return {level:"NORMAL",rowsRead:0,bySource:{},coverage:BUDGET_COVERAGE};} // table not migrated yet: no data, no shedding
}
export async function recordReads(db,now,tally,source="worker-scheduled"){
  if(!tally.reads&&!tally.writes)return;
  try{await db.prepare("INSERT INTO quorum_read_budget(day,source,rows_read,rows_written,updated_at) VALUES (?,?,?,?,?) ON CONFLICT(day,source) DO UPDATE SET rows_read=rows_read+excluded.rows_read,rows_written=rows_written+excluded.rows_written,updated_at=excluded.updated_at")
    .bind(budgetDay(now),source,tally.reads,tally.writes,now).run();}catch{}
}
// HTTP requests (dashboard polling, APIs) are metered too, but flushed in batches so metering never adds a write per request.
const HTTP_PENDING={reads:0,writes:0,flushedAt:0};
// Route and caller-category diagnostics (privacy-safe): the route is matched against a fixed allow-list (unknown paths collapse to "other",
// so scanners cannot create keys), and the caller is only a coarse class derived from header PRESENCE (never the identity, token, cookie or any
// parameter). The class is a hint, not an authentication result. Written into quorum_query_profile as ROUTE|route|caller, at most ROUTE_TOP rows
// per flush, so it needs no new table and no migration.
export const ROUTE_TOP=24,ROUTE_FLUSH_SECONDS=600,ROUTE_MAX=80;
const ROUTE_EXACT=new Set(["/","/app","/lab","/advisory","/dashboard","/dashboard/home","/dashboard/classic","/api/health","/api/home","/api/research","/api/advisory","/api/advisory/explain","/api/evolution/status","/api/app/summary","/api/app/mtf","/api/lab/overview","/api/lab/strategy","/api/lab/export","/api/lab/files","/api/lab/outbox/pending","/api/lab/outbox/ack","/api/lab/outbox/test","/api/lab/report/daily","/api/lab/upload","/api/lab/control"]);
const ROUTE_PREFIX=[["/api/lab/file/","/api/lab/file/*"],["/api/strategy/","/api/strategy/*"],["/api/ctrader/","/api/ctrader/*"],["/api/lab/","/api/lab/*"]];
export function routeClass(path){
  const p=String(path||"/").replace(/\/+$/,"")||"/";
  if(ROUTE_EXACT.has(p))return p;
  for(const [pre,label] of ROUTE_PREFIX)if(p.startsWith(pre))return label;
  return "other";
}
export function callerClass(headers){
  const h=n=>{try{return headers?.get?.(n)??null;}catch{return null;}};
  const auth=h("cf-access-client-id")?"service-token":(h("cf-access-jwt-assertion")?"access-jwt":"none");
  const ua=String(h("user-agent")||""),agent=/^Mozilla\//.test(ua)?"browser":(ua?"tool":"unknown");
  return auth+"/"+agent;
}
const ROUTES={map:new Map(),flushedAt:0};
export function noteRoute(request,reads){
  try{
    const key=routeClass(new URL(request.url).pathname)+"|"+callerClass(request.headers),e=ROUTES.map.get(key)??{calls:0,rows:0,max:0};
    if(!ROUTES.flushedAt)ROUTES.flushedAt=Math.floor(Date.now()/1000);   // first flush one interval after the isolate's first request, never on it
    e.calls++;e.rows+=Number(reads)||0;e.max=Math.max(e.max||0,Number(reads)||0);ROUTES.map.set(key,e);
    if(ROUTES.map.size>ROUTE_MAX)ROUTES.map=new Map([...ROUTES.map].sort((a,b)=>b[1].rows-a[1].rows).slice(0,Math.floor(ROUTE_MAX/2)));
  }catch{}
}
// Which entries are written. Ranking by call count alone systematically drops a rarely requested but expensive route, which is exactly what diagnostics must show.
// The budget (ROUTE_TOP rows) is split: a third by total rows read (sustained cost), a third by the costliest single request (rare heavy calls), the rest by call count
// (frequency); duplicates are skipped and any unused slots are back-filled by total cost. Output size, memory and write cost stay bounded exactly as before.
export function selectRouteEntries(entries,limit=ROUTE_TOP){
  const third=Math.floor(limit/3),chosen=new Map();
  const take=(sorted,n)=>{for(const e of sorted){if(n<=0)break;if(!chosen.has(e[0])){chosen.set(e[0],e);n--;}}};
  take([...entries].sort((a,b)=>b[1].rows-a[1].rows||a[0].localeCompare(b[0])),third);
  take([...entries].sort((a,b)=>(b[1].max||0)-(a[1].max||0)||a[0].localeCompare(b[0])),third);
  take([...entries].sort((a,b)=>b[1].calls-a[1].calls||a[0].localeCompare(b[0])),limit-chosen.size);
  take([...entries].sort((a,b)=>b[1].rows-a[1].rows||a[0].localeCompare(b[0])),limit-chosen.size);
  return [...chosen.values()];
}
export async function flushRouteProfile(rawDb,now,force=false){
  if(!force&&now-ROUTES.flushedAt<ROUTE_FLUSH_SECONDS)return 0;
  ROUTES.flushedAt=now;
  const top=selectRouteEntries([...ROUTES.map]);
  ROUTES.map=new Map();
  if(!top.length)return 0;
  try{
    await rawDb.batch(top.map(([k,e])=>rawDb.prepare("INSERT INTO quorum_query_profile(day,sig,calls,rows_read,updated_at) VALUES (?,?,?,?,?) ON CONFLICT(day,sig) DO UPDATE SET calls=calls+excluded.calls,rows_read=rows_read+excluded.rows_read,updated_at=excluded.updated_at").bind(budgetDay(now),"ROUTE|"+k,e.calls,e.rows,now)));
    return top.length;
  }catch{return 0;}
}
export async function noteHttpUsage(rawDb,t,now=Math.floor(Date.now()/1000)){
  HTTP_PENDING.reads+=t.reads;HTTP_PENDING.writes+=t.writes;
  if(HTTP_PENDING.reads>=300&&now-HTTP_PENDING.flushedAt>=60){
    const out={reads:HTTP_PENDING.reads,writes:HTTP_PENDING.writes};HTTP_PENDING.reads=0;HTTP_PENDING.writes=0;HTTP_PENDING.flushedAt=now;
    await recordReads(rawDb,now,out,"worker-http");
  }
  await flushRouteProfile(rawDb,now);
  await flushReadCategories(rawDb,now);   // hourly-throttled; an HTTP isolate keeps its own counters and would otherwise never write them
}
export function withHttpMeter(handler){
  return async (request,env,ctx)=>{
    const t={reads:0,writes:0},raw=env?.RESEARCH_DB;
    const metered=raw&&typeof raw.prepare==="function"?{...env,RESEARCH_DB:meteredDb(raw,t,"http")}:env;
    try{return await handler(request,metered,ctx);}finally{noteRoute(request,t.reads);if(raw&&typeof raw.prepare==="function")await noteHttpUsage(raw,t);}
  };
}

export default {
  fetch: withHttpMeter(async function(request, env, ctx) {
    const path = new URL(request.url).pathname;
    if(path.startsWith("/api/ctrader/")){
      if(path==="/api/ctrader/probe")return ctProbe(request,env,ctx,authorizeOwnerRequest);
      // The dashboard is served with form-action 'none': it starts authorization with a same-origin fetch and navigates itself.
      const wantsJson=request.method==="POST"&&path==="/api/ctrader/start"&&request.headers.get("X-Quorum-CT-Start")==="1";
      if(wantsJson&&!["same-origin",null].includes(request.headers.get("Sec-Fetch-Site")))return Response.json({status:"CT_ORIGIN_REQUIRED",trading_enabled:false},{status:403,headers:{"Cache-Control":"no-store"}});
      const ct=await ctraderRoute(request,env,ctx,authorizeOwnerRequest);return ctRewrite(request,ct)??new Response("Not found",{status:404});
    }
    if(path==="/lab"||path.startsWith("/api/lab/")){
      const lab=await labRoute(request,env,ctx,{authorizeOwner:authorizeOwnerRequest,authorizeAutomation:(rq,e)=>automationAuthorized(rq,e),
        budget:async()=>{const n=Math.floor(Date.now()/1000);return {...(await readBudgetLevel(env.RESEARCH_DB,n)),softBudget:READ_BUDGET.daily,day:budgetDay(n)};}});
      return lab??new Response("Not found",{status:404});
    }
    if(path==="/app"||path==="/app/"||path==="/api/app/summary"||path==="/api/app/mtf"){   // unified dashboard preview; /dashboard, /dashboard/classic, /advisory and /lab are unchanged
      const app=await appRoute(request,env,ctx,{authorizeOwner:authorizeOwnerRequest,budget:async()=>{const n=Math.floor(Date.now()/1000);return {...(await readBudgetLevel(env.RESEARCH_DB,n)),softBudget:READ_BUDGET.daily,day:budgetDay(n)};}});
      return app??new Response("Not found",{status:404});
    }
    if (request.method!=="GET") return new Response("Method not allowed",{status:405});
    if (path==="/api/evolution/status") {
      const headers={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"};
      if (!await authorizeOwnerRequest(request,env,ctx)) return Response.json({error:"OWNER_AUTH_REQUIRED"},{status:403,headers});
      try {
        const db=env.RESEARCH_DB;
        const artifacts=await db.prepare("SELECT COUNT(*) AS n FROM quorum_evolution_artifacts").first();
        const evidence=await db.prepare("SELECT stage, COUNT(*) AS n FROM quorum_evolution_evidence GROUP BY stage ORDER BY stage").all();
        return Response.json({artifacts:artifacts.n,evidence:evidence.results,executionEnabled:false,status:"RESEARCH_ONLY"},{headers});
      } catch {return Response.json({error:"EVOLUTION_SCHEMA_OR_QUERY_UNAVAILABLE",executionEnabled:false},{status:503,headers});}
    }
    if (path==="/api/research") {
      if (!await authorizeOwnerRequest(request,env,ctx)) return Response.json({error:"OWNER_AUTH_REQUIRED"},{status:403,headers:{"Cache-Control":"no-store"}});
      try { return Response.json(await dashboardData(env.RESEARCH_DB,new URL(request.url)),{headers:{"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"}}); }
      catch {return Response.json({error:"RESEARCH_SCHEMA_OR_QUERY_UNAVAILABLE"},{status:503,headers:{"Cache-Control":"no-store"}});}
    }
    if (path==="/api/advisory"||path==="/api/advisory/explain") {
      const headers={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"};
      if (!await authorizeOwnerRequest(request,env,ctx)) return Response.json({error:"OWNER_AUTH_REQUIRED"},{status:403,headers});
      try {
        const now=Math.floor(Date.now()/1000);
        if(path==="/api/advisory")return Response.json(await advisoryData(env.RESEARCH_DB,now),{headers});
        const u=new URL(request.url),ev=(await env.RESEARCH_DB.prepare("SELECT id,market,topic,title,verdict,summary,stats_json,caveats_json,source FROM quorum_advisory_evidence").all()).results??[];
        return Response.json(answerQuestion(u.searchParams.get("q"),u.searchParams.get("market"),ev),{headers});
      } catch {return Response.json({error:"ADVISORY_UNAVAILABLE"},{status:503,headers});}
    }
    if (path==="/advisory") return new Response(ADVISORY_PAGE,{headers:{
      "Content-Type":"text/html; charset=utf-8","Cache-Control":"no-store","X-Content-Type-Options":"nosniff",
      "Content-Security-Policy":"default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
    }});
    if (path==="/api/home"||path.startsWith("/api/strategy/")) {
      const headers={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"};
      if (!await authorizeOwnerRequest(request,env,ctx)) return Response.json({error:"OWNER_AUTH_REQUIRED"},{status:403,headers});
      if (path.startsWith("/api/strategy/")) {
        const id=path.slice("/api/strategy/".length).replace(/\.pine$/,""),pine=strategyPine(id);
        if(!pine)return new Response("Not found",{status:404,headers});
        return new Response(pine.text,{headers:{...headers,"Content-Type":"text/plain; charset=utf-8","Content-Disposition":"attachment; filename=\""+pine.file+"\""}});
      }
      try {
        const now=Math.floor(Date.now()/1000),adv=await advisoryData(env.RESEARCH_DB,now);
        return Response.json(await homeData(env.RESEARCH_DB,now,STRATEGIES,adv,{...(await readBudgetLevel(env.RESEARCH_DB,now)),softBudget:READ_BUDGET.daily,day:budgetDay(now)}),{headers});
      } catch {return Response.json({error:"HOME_UNAVAILABLE"},{status:503,headers});}
    }
    // Default landing page. The unified /app interface becomes the default only when QUORUM_DEFAULT_DASHBOARD=app is set (owner decision);
    // /dashboard/home always serves the previous home page and /dashboard/classic the classic dashboard as fallbacks.
    if (path==="/dashboard"||path==="/dashboard/home") return new Response(path==="/dashboard"&&env.QUORUM_DEFAULT_DASHBOARD==="app"?APP_PAGE:HOME_PAGE,{headers:{
      "Content-Type":"text/html; charset=utf-8","Cache-Control":"no-store","X-Content-Type-Options":"nosniff",
      "Content-Security-Policy":"default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
    }});
    if (path==="/dashboard/classic") return new Response(DASHBOARD,{headers:{
      "Content-Type":"text/html; charset=utf-8",
      "Cache-Control":"no-store",
      "X-Content-Type-Options":"nosniff",
      "Content-Security-Policy":"default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
    }});
    if (path!=="/" && path!=="/api/health") return new Response("Not found",{status:404});
    const headers={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"};
    try {
      const r=await env.RESEARCH_DB.prepare("SELECT 1 AS connected").first();
      if (r?.connected!==1) throw new Error("DB");
      return Response.json({application:"Quorum AI",environment:"CLOUD",worker_status:"ONLINE",
        database_status:"CONNECTED",collector:"DERIV_FOCUS_M5_M15_HANDLER_INSTALLED",
        version:"cloud-focus-v12.1",focus:FOCUS,dashboard:"/dashboard",
        research_engine:"INSTALLED_NOT_ACCEPTED",continuous_learning:"PROSPECTIVE_EVIDENCE_REQUIRED",trading_enabled:false},{headers});
    } catch {
      return Response.json({application:"Quorum AI",database_status:"CONNECTION_FAILED",
        trading_enabled:false},{status:503,headers});
    }
  }),
  async scheduled(controller,env) {
    const tally={reads:0,writes:0};
    const db=meteredDb(env.RESEARCH_DB,tally,"scheduled");
    const started=Math.floor(Date.now()/1000);
    const budget=await readBudgetLevel(env.RESEARCH_DB,started);
    try{
    // Shedding order: advisory refresh and background research first, then news and the watchdog. Rules and candle collection always run.
    if(budget.level!=="CRITICAL"){try{await newsCycle(db,started);}catch{console.warn("Quorum news collection deferred");}}
    if(budget.level!=="CRITICAL"){try{await feedWatchdog(db,started);}catch{console.warn("Quorum feed watchdog deferred");}}
    if(budget.level==="NORMAL"){try{await refreshLive(db,started);}catch{console.warn("Quorum live conditions deferred");}}
    try{await evaluateRules(db,started);}catch{console.warn("Quorum rule evaluation deferred: schema or data not ready");}
    try{await evaluateVta(db,started);}catch{console.warn("Quorum VTA paper tests deferred: schema or data not ready");}
    try{await registerStatic(db,{now:started,specs:[...ruleSpecs(),...vtaSpecs()]});}catch{}
    await db.prepare(`INSERT INTO quorum_workers(worker_id,worker_type,status,heartbeat_at)
      VALUES ('cloud-market-collector','MARKET_COLLECTOR','RUNNING',?)
      ON CONFLICT(worker_id) DO UPDATE SET status='RUNNING',heartbeat_at=excluded.heartbeat_at`).bind(started).run();
    try {
      const v12=await v12Supervisor(db,started);
      const result=v12??await collectScheduled(env,started);
      const status=typeof result==="string"?result:result.status;
      await db.prepare("UPDATE quorum_workers SET status=?,heartbeat_at=? WHERE worker_id='cloud-market-collector'")
        .bind(status,Math.floor(Date.now()/1000)).run();
      if(status==="PROVIDER_CIRCUIT_OPEN"||status==="PROVIDER_COOLDOWN"||status==="PROVIDER_GLOBAL_COOLDOWN"){
        try{
          const n=Math.floor(Date.now()/1000);
          const control=await maybeControlProbe(db,n);
          if(!control)await offlineResearch(db,n);
        }catch{console.warn("Quorum offline research or control diagnostic deferred");}
      }
      // Step Index candles arrive from the GitHub collector, so this Worker never polls it and its research used to starve
      // (it only ran the offline subset when the Deriv circuit was open). Every 5 minutes it gets one full research turn.
      try{
        if(started%300<60&&budget.level==="NORMAL"){ // paused market: first thing shed when reads run high
          const stale=true; // offlineResearch also refreshes this heartbeat without starting jobs, so the heartbeat cannot gate this turn
          if(stale){
            const key=["STEP_INDEX","DERIV_PUBLIC",300],n=Math.floor(Date.now()/1000);
            const last=await db.prepare("SELECT MAX(epoch) AS e FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=?").bind(...key).first();
            if(last?.e&&n-(last.e+300)<=900){
              const shadow=await db.prepare("SELECT next_epoch FROM quorum_shadow_accounts WHERE symbol=? AND provider=? AND timeframe_seconds=? AND state IN ('ACTIVE','GAP_SUSPENDED') LIMIT 1").bind(...key).first();
              let rs;
              if(shadow&&shadow.next_epoch+300<=n)rs=await shadowCycle(db,key,n);
              else{
                const dirty=await db.prepare("SELECT id FROM quorum_cloud_trials WHERE symbol=? AND provider=? AND timeframe_seconds=? AND policy=? AND state='COMPLETED' AND NOT EXISTS (SELECT 1 FROM quorum_lifecycle_checkpoints c WHERE c.trial_id=quorum_cloud_trials.id) ORDER BY cutoff LIMIT 1").bind(...key,V8).first();
                rs=dirty?await persistLifecycle(db,key,dirty.id,n):await nextResearchCycle(db,key,n);
              }
              await db.prepare("INSERT INTO quorum_workers(worker_id,worker_type,status,heartbeat_at) VALUES (?,'RESEARCH',?,?) ON CONFLICT(worker_id) DO UPDATE SET status=excluded.status,heartbeat_at=excluded.heartbeat_at").bind("research:"+key.join(":"),rs,Math.floor(Date.now()/1000)).run();
            }
          }
        }
      }catch{console.warn("Quorum Step Index research turn deferred");}
      if((status==="ONLINE"||result.researchReady===true) && result.key && budget.level!=="CRITICAL") {
        const workerId="research:"+result.key.join(":");
        let researchStatus="RESEARCH_FAILED";
        try {
          const n=Math.floor(Date.now()/1000);
          // Prioritize one bar of active shadow work, then finish the frozen research
          // cohort. Register the independent shadow experiment atomically with
          // the first discovery decision, before its future interval begins.
          const shadow=await db.prepare("SELECT next_epoch FROM quorum_shadow_accounts WHERE symbol=? AND provider=? AND timeframe_seconds=? AND state IN ('ACTIVE','GAP_SUSPENDED') LIMIT 1").bind(...result.key).first();
          if(shadow&&shadow.next_epoch+result.key[2]<=n)researchStatus=await shadowCycle(db,result.key,n);
          else {
            const dirty=await db.prepare("SELECT id FROM quorum_cloud_trials WHERE symbol=? AND provider=? AND timeframe_seconds=? AND policy=? AND state='COMPLETED' AND NOT EXISTS (SELECT 1 FROM quorum_lifecycle_checkpoints c WHERE c.trial_id=quorum_cloud_trials.id) ORDER BY cutoff LIMIT 1").bind(...result.key,V8).first();
            researchStatus=dirty?await persistLifecycle(db,result.key,dirty.id,n):await nextResearchCycle(db,result.key,n);
          }
        }
        catch { console.warn("Quorum research deferred: schema, resource or research error"); }
        await db.prepare(`INSERT INTO quorum_workers(worker_id,worker_type,status,heartbeat_at)
          VALUES (?,'RESEARCH',?,?) ON CONFLICT(worker_id) DO UPDATE SET status=excluded.status,heartbeat_at=excluded.heartbeat_at`)
          .bind(workerId,researchStatus,Math.floor(Date.now()/1000)).run();
      }
    } catch(error) {
      await db.prepare("UPDATE quorum_workers SET status='SCHEDULER_FAILED',heartbeat_at=? WHERE worker_id='cloud-market-collector'")
        .bind(Math.floor(Date.now()/1000)).run();
      throw error;
    }
    }finally{const fin=Math.floor(Date.now()/1000);await recordReads(env.RESEARCH_DB,fin,tally,"worker-scheduled");await flushQueryProfile(env.RESEARCH_DB,fin);await flushReadCategories(env.RESEARCH_DB,fin);}
  }
};


const POLICY="bounded-v1";
const FAMILIES=["trend","breakout","reversion"];
const COST_ATR=0.10; // hypothetical round-trip cost, NOT broker verified
const TRAIN=24,HOLDOUT=16,FORWARD=24,WARM=21;
function avg(v){return v.reduce((a,b)=>a+b,0)/v.length;}
function atrAt(rows,i){let total=0;for(let j=i-13;j<=i;j++){const b=rows[j],p=rows[j-1];total+=Math.max(b.high-b.low,Math.abs(b.high-p.close),Math.abs(b.low-p.close));}return total/14;}
export function validWindow(rows,tf,cal=null){
  return rows.length>0&&rows.every((r,i)=>Number.isSafeInteger(r.epoch)&&r.epoch%tf===0&&
    [r.open,r.high,r.low,r.close].every(Number.isFinite)&&r.low>0&&
    r.high>=Math.max(r.open,r.close)&&r.low<=Math.min(r.open,r.close)&&
    (!i||(cal?["CONTIGUOUS","CLOSURE"].includes(cal.classify(rows[i-1].epoch,r.epoch,tf)):r.epoch===rows[i-1].epoch+tf)));
}
export function signalAt(rows,i,family){
  if(i<20)return null;
  const recent=rows.slice(i-20,i+1),b=rows[i],atr=atrAt(rows,i);
  if(!Number.isFinite(atr)||atr<=0)return null;
  const fast=avg(recent.slice(-8).map(r=>r.close)),slow=avg(recent.map(r=>r.close));
  const prior=recent.slice(0,-1),hi=Math.max(...prior.map(r=>r.high)),lo=Math.min(...prior.map(r=>r.low));
  let side=0;
  if(family==="trend")side=fast>slow&&b.close>fast?1:fast<slow&&b.close<fast?-1:0;
  if(family==="breakout")side=b.close>hi?1:b.close<lo?-1:0;
  if(family==="reversion")side=b.close<slow-atr?1:b.close>slow+atr?-1:0;
  return side?{side,atr}:null;
}
// Frozen signal at prior closed candle; fill at next open; close within that bar.
// Conservative stop-first ordering if stop and target both touched. No overnight positions.
// Independent normalized accounts, not broker lots. Stop/target use previous ATR.
export function simulateWindow(rows,start,end,family){
  let equity=100,peak=100,drawdown=0,day=null,dayEquity=100,blocked=false,halt=false,streak=0;
  const trades=[];
  for(let i=start;i<end;i++){
    const b=rows[i],d=Math.floor(b.epoch/86400);
    if(d!==day){day=d;dayEquity=equity;blocked=false;}
    if(halt||blocked)continue;
    const spec=typeof family==="object"?family:null;
    const p=spec?variantSignal(rows,i-1,spec):signalAt(rows,i-1,family);if(!p)continue;
    const risk=p.atr*(spec?.stop??1),cost=COST_ATR*p.atr,stop=b.open-p.side*risk,target=b.open+p.side*(spec?.target??1.5)*risk;
    if(stop<=0||target<=0)continue;
    const stopHit=p.side===1?b.low<=stop:b.high>=stop;
    const targetHit=p.side===1?b.high>=target:b.low<=target;
    const exit=stopHit?stop:targetHit?target:b.close;
    const size=Math.min(.01*equity/(risk+cost),Math.max(0,equity-.97*dayEquity)/(risk+cost),equity/b.open);
    if(size<=0)continue;
    // Conservative adverse excursion before exit; not a tick-path reconstruction.
    const adverse=p.side===1?Math.max(stop,b.low):Math.min(stop,b.high);
    const marked=equity+size*(p.side*(adverse-b.open)-cost);
    const netR=(p.side*(exit-b.open)-cost)/risk,pnl=size*netR*risk;
    equity+=pnl;peak=Math.max(peak,equity);
    drawdown=Math.max(drawdown,1-Math.min(equity,marked)/peak);
    streak=pnl<0?streak+1:0;
    if(Math.min(marked,equity)<=.97*dayEquity)blocked=true;
    if(drawdown>=.10||streak>=4||equity<=0)halt=true;
    trades.push({epoch:b.epoch,side:p.side,entry:b.open,exit,netR,pnl,equity,reason:stopHit?"STOP":targetHit?"TARGET":"BAR_CLOSE"});
  }
  return {family:typeof family==="object"?family.family:family,closed:trades.length,netR:trades.reduce((n,t)=>n+t.netR,0),returnPct:equity-100,equity,drawdown,halt,trades};
}
function metrics(r){const {trades,...m}=r;return m;}
export function chooseCandidate(rows,observations=[],cycle=0){
  // Selection uses training bars only. Holdout cannot influence family selection.
  const start=rows.length-TRAIN-HOLDOUT,end=rows.length-HOLDOUT;
  if(start<WARM)return null;
  let families=FAMILIES;
  const prior=FAMILIES.map(f=>({f,score:observations.filter(x=>x.family===f).reduce((n,x)=>n+Math.max(-1,Math.min(1,x.score)),0)/(3+observations.filter(x=>x.family===f).length)}));
  if(observations.length>=3){prior.sort((a,b)=>b.score-a.score||a.f.localeCompare(b.f));families=[prior[0].f,prior[1+cycle%2].f];}
  const rank=FAMILIES.map(f=>simulateWindow(rows,start,end,f)).filter(r=>r.closed>=3&&!r.halt).sort((a,b)=>b.netR-a.netR||a.family.localeCompare(b.family));
  const adaptive=rank.find(r=>families.includes(r.family)),control=rank[0];
  const arm=r=>r?{family:r.family,training:metrics(r),holdout:metrics(simulateWindow(rows,end,rows.length,r.family))}:null;
  return {adaptive:arm(adaptive),control:arm(control),families,trainStart:rows[start].epoch,holdoutStart:rows[end].epoch};
}
function passes(arm){return !!arm&&arm.training.netR>0&&arm.holdout.closed>=3&&arm.holdout.netR>0&&!arm.holdout.halt;}
export async function researchCycle(db,key,now){
  const [symbol,provider,tf]=key;
  const q=await db.prepare(`SELECT epoch,open,high,low,close FROM quorum_candles
    WHERE symbol=? AND provider=? AND timeframe_seconds=? AND epoch<=?
    ORDER BY epoch DESC LIMIT 120`).bind(...key,now-tf).all();
  const all=q.results.reverse();
  if(!all.length)return "NO_DATA";
  const cutoff=all.at(-1).epoch;
  // Only contiguous suffixes enter research; session boundaries are not silently bridged.
  let k=all.length-1;while(k>0&&all[k].epoch-all[k-1].epoch===tf)k--;
  const rows=all.slice(k);
  const pending=await db.prepare(`SELECT * FROM quorum_cloud_trials WHERE symbol=? AND provider=? AND timeframe_seconds=?
      AND policy=? AND state='FROZEN' ORDER BY cutoff LIMIT 1`).bind(...key,POLICY).first();
  if(pending){
    const eligible=all.filter(r=>r.epoch>=pending.forward_start);
    if(eligible.length<FORWARD)return "AWAITING_FORWARD_BARS";
    const window=eligible.slice(0,FORWARD);
    const i=all.findIndex(r=>r.epoch===window[0].epoch);
    if(i<WARM||window[0].epoch!==pending.forward_start||!validWindow(all.slice(i-WARM,i+FORWARD),tf)){
      await db.prepare("UPDATE quorum_cloud_trials SET state='GAP_REJECTED',completed_at=? WHERE id=? AND state='FROZEN'").bind(now,pending.id).run();return "GAP_REJECTED";
    }
    const plan=JSON.parse(pending.plan_json);
    const a=passes(plan.adaptive)?simulateWindow(all,i,i+FORWARD,plan.adaptive.family):null;
    const b=passes(plan.control)?simulateWindow(all,i,i+FORWARD,plan.control.family):null;
    const enough=a&&b&&a.closed>=5&&b.closed>=5;
    const outcome=!enough?"INSUFFICIENT_EVIDENCE":a.netR>b.netR&&a.drawdown<=b.drawdown&&!a.halt?"ADAPTIVE_BETTER_WINDOW":"NO_ADAPTIVE_EDGE";
    const result={prospective:true,first:window[0].epoch,last:window.at(-1).epoch,adaptive:a?metrics(a):null,control:b?metrics(b):null,outcome,costModel:"HYPOTHETICAL_ATR_10_PERCENT",notBrokerCertified:true};
    const writes=[];
    for(const [arm,run] of [["adaptive",a],["control",b]])if(run){
      for(let j=0;j<run.trades.length;j+=8){const group=run.trades.slice(j,j+8);writes.push(db.prepare(`INSERT OR IGNORE INTO quorum_cloud_paper
          (trial_id,arm,epoch,evidence_json) VALUES ${group.map(()=>"(?,?,?,?)").join(",")}`).bind(...group.flatMap(t=>[pending.id,arm,t.epoch,JSON.stringify(t)])));}
    }
    writes.push(db.prepare("UPDATE quorum_cloud_trials SET state='COMPLETED',result_json=?,completed_at=? WHERE id=? AND state='FROZEN'").bind(JSON.stringify(result),now,pending.id));
    await db.batch(writes);
    return "FORWARD_WINDOW_COMPLETED";
  }
  if(rows.length<WARM+TRAIN+HOLDOUT||!validWindow(rows,tf))return "AWAITING_CONTIGUOUS_HISTORY";
  const prev=await db.prepare(`SELECT cutoff,completed_at FROM quorum_cloud_trials WHERE symbol=? AND provider=? AND timeframe_seconds=? AND policy=? ORDER BY cutoff DESC LIMIT 1`).bind(...key,POLICY).first();
  if(prev&&cutoff<prev.cutoff+FORWARD*tf)return "AWAITING_NEXT_WINDOW";
  const historical=await db.prepare(`SELECT plan_json,result_json,completed_at FROM quorum_cloud_trials WHERE symbol=? AND provider=? AND timeframe_seconds=? AND policy=? AND state='COMPLETED' AND completed_at<? ORDER BY cutoff DESC LIMIT 12`).bind(...key,POLICY,rows[rows.length-HOLDOUT].epoch).all();
  const observations=historical.results.flatMap(r=>{const p=JSON.parse(r.plan_json),v=JSON.parse(r.result_json);return v.adaptive&&v.adaptive.closed>=5?[{family:p.adaptive.family,score:v.adaptive.netR/v.adaptive.closed}]:[];});
  const plan=chooseCandidate(rows,observations,Math.floor(cutoff/tf));
  if(!plan)return "NO_PLAN";
  // Frozen prospectively: even already-closed candles after cutoff cannot enter future results.
  const forwardStart=Math.max(cutoff+tf,Math.ceil(now/tf)*tf);
  const id=[...key,POLICY,cutoff].join(":");
  await db.prepare(`INSERT OR IGNORE INTO quorum_cloud_trials
    (id,symbol,provider,timeframe_seconds,policy,cutoff,created_at,forward_start,state,plan_json)
    VALUES (?,?,?,?,?,?,?,?,?,?)`).bind(id,...key,POLICY,cutoff,now,forwardStart,"FROZEN",JSON.stringify(plan)).run();
  return "TRIAL_FROZEN";
}
// Private routes fail closed without an exact owner, audience, issuer and valid signature.
function decode64(s){return Uint8Array.from(atob(s.replace(/-/g,"+").replace(/_/g,"/").padEnd(Math.ceil(s.length/4)*4,"=")),c=>c.charCodeAt(0));}
export async function ownerAuthorized(request,env,fetchKeys=fetch,who="owner"){
  let stage="CONFIG";
  const deny=(reason)=>{console.warn("QUORUM_AUTH_DENIED",reason);return false;};
  try{
    const issuer=env.QUORUM_ACCESS_ISSUER,aud=env.QUORUM_ACCESS_AUD,email=env.QUORUM_OWNER_EMAIL;
    if(typeof issuer!=="string"||!/^https:\/\/[a-z0-9-]+\.cloudflareaccess\.com$/.test(issuer)||!aud||!email)return deny("CONFIG_INVALID");
    stage="TOKEN";
    const token=request.headers.get("Cf-Access-Jwt-Assertion");
    if(!token||token.length>12000)return deny("TOKEN_MISSING_OR_OVERSIZE");
    const parts=token.split(".");if(parts.length!==3)return deny("TOKEN_FORMAT");
    const dec=new TextDecoder(),h=JSON.parse(dec.decode(decode64(parts[0]))),p=JSON.parse(dec.decode(decode64(parts[1])));
    const now=Math.floor(Date.now()/1000);
    if(h.alg!=="RS256"||typeof h.kid!=="string")return deny("ALGORITHM_OR_KEY_ID");
    if(p.iss!==issuer)return deny("ISSUER_MISMATCH");
    if(!Array.isArray(p.aud)||!p.aud.includes(aud))return deny("AUDIENCE_MISMATCH");
    if(who==="automation"){
      // Access service token: identified by its client id (common_name), never by an email. Absent configuration = denied.
      const client=env.QUORUM_AUTOMATION_CLIENT_ID;
      if(typeof client!=="string"||!client||p.common_name!==client)return deny("AUTOMATION_MISMATCH");
    }else if(typeof p.email!=="string"||p.email.toLowerCase()!==email.toLowerCase())return deny("OWNER_MISMATCH");
    if(!Number.isFinite(p.exp)||p.exp<=now||(p.nbf!==undefined&&(!Number.isFinite(p.nbf)||p.nbf>now)))return deny("TOKEN_TIME");
    stage="JWKS_FETCH";
    // Use a standard AbortController for Workers runtime compatibility.
    const controller=new AbortController(),timer=setTimeout(()=>controller.abort(),5000);
    let keyset;
    try{
      const res=await fetchKeys(issuer+"/cdn-cgi/access/certs",{redirect:"error",signal:controller.signal});
      if(!res.ok)return deny("JWKS_HTTP");
      stage="JWKS_PARSE";
      keyset=await res.json();
    }finally{clearTimeout(timer);}
    const jwk=keyset.keys?.find(k=>k.kid===h.kid&&k.kty==="RSA");
    if(!jwk)return deny("JWKS_KEY_MISSING");
    stage="KEY_IMPORT";
    const key=await crypto.subtle.importKey("jwk",jwk,{name:"RSASSA-PKCS1-v1_5",hash:"SHA-256"},false,["verify"]);
    stage="SIGNATURE";
    const valid=await crypto.subtle.verify("RSASSA-PKCS1-v1_5",key,decode64(parts[2]),new TextEncoder().encode(parts[0]+"."+parts[1]));
    return valid||deny("SIGNATURE_INVALID");
  }catch{return deny(stage+"_EXCEPTION");}
}
export async function automationAuthorized(request,env,fetchKeys=fetch){return ownerAuthorized(request,env,fetchKeys,"automation");}
// Trust only the platform-supplied Access context, never client identity headers.
export async function authorizeOwnerRequest(request,env,ctx){
  if(!ctx?.access)return ownerAuthorized(request,env);
  const deny=reason=>{console.warn("QUORUM_AUTH_DENIED",reason);return false;};
  try{
    const aud=env.QUORUM_ACCESS_AUD,email=env.QUORUM_OWNER_EMAIL;
    if(typeof aud!=="string"||!aud||typeof email!=="string"||!email)return deny("NATIVE_CONFIG_INVALID");
    if(ctx.access.aud!==aud)return deny("NATIVE_AUDIENCE_MISMATCH");
    const identity=await ctx.access.getIdentity();
    if(typeof identity?.email!=="string"||identity.email.toLowerCase()!==email.toLowerCase())
      return deny("NATIVE_OWNER_MISMATCH");
    console.info("QUORUM_AUTH_ACCEPTED","NATIVE_ACCESS");
    return true;
  }catch{return deny("NATIVE_IDENTITY_EXCEPTION");}
}

const DISCOVERY_POLICY="discovery-v2";
const DTRAIN=32,DHOLD=24,DFORWARD=24,DWARM=30;
const defaults={fast:8,slow:21,lookback:20,threshold:1,stop:1,target:1.5,regime:"ANY"};
function variant(family,overrides={}){
  const v={family,...defaults,...overrides};
  return {...v,id:["v2",v.family,v.fast,v.slow,v.lookback,v.threshold,v.stop,v.target,v.regime].join("-")};
}
export function generateVariants(cycle=0){
  const baseline=FAMILIES.map(f=>variant(f));
  const grid=[
    variant("trend",{fast:5,slow:15,stop:1.25,target:2,regime:"TREND"}),
    variant("trend",{fast:10,slow:30,stop:1.5,target:1.5,regime:"TREND"}),
    variant("breakout",{lookback:12,stop:1.25,target:2,regime:"TREND"}),
    variant("breakout",{lookback:30,stop:1.5,target:2,regime:"ANY"}),
    variant("reversion",{slow:15,threshold:0.75,stop:1.25,target:1,regime:"RANGE"}),
    variant("reversion",{slow:30,threshold:1.5,stop:1.5,target:1.5,regime:"RANGE"}),
    variant("trend",{fast:5,slow:21,stop:1,target:2,regime:"ANY"}),
    variant("breakout",{lookback:16,stop:1,target:1.5,regime:"ANY"}),
    variant("reversion",{slow:21,threshold:1.25,stop:1,target:1,regime:"ANY"})
  ];
  const offset=((Math.trunc(cycle)%grid.length)+grid.length)%grid.length;
  return {baseline,explore:Array.from({length:3},(_,i)=>grid[(offset+i)%grid.length])};
}
export function regimeAt(rows,i){
  if(i<20)return "UNKNOWN";
  let path=0;for(let j=i-19;j<=i;j++)path+=Math.abs(rows[j].close-rows[j-1].close);
  const efficiency=path?Math.abs(rows[i].close-rows[i-20].close)/path:0;
  return efficiency>=.45?"TREND":efficiency<=.25?"RANGE":"MIXED";
}
export function variantSignal(rows,i,v){
  if(i<Math.max(20,v.slow-1,v.lookback))return null;
  if(v.regime!=="ANY"&&regimeAt(rows,i)!==v.regime)return null;
  const b=rows[i],atr=atrAt(rows,i);if(!Number.isFinite(atr)||atr<=0)return null;
  let side=0;
  if(v.family==="trend"){const fast=avg(rows.slice(i-v.fast+1,i+1).map(x=>x.close)),slow=avg(rows.slice(i-v.slow+1,i+1).map(x=>x.close));side=fast>slow&&b.close>fast?1:fast<slow&&b.close<fast?-1:0;}
  if(v.family==="breakout"){const prior=rows.slice(i-v.lookback,i);side=b.close>Math.max(...prior.map(x=>x.high))?1:b.close<Math.min(...prior.map(x=>x.low))?-1:0;}
  if(v.family==="reversion"){const slow=avg(rows.slice(i-v.slow+1,i+1).map(x=>x.close));side=b.close<slow-v.threshold*atr?1:b.close>slow+v.threshold*atr?-1:0;}
  return side?{side,atr}:null;
}
function eligibleArm(a){return !!a&&a.training.closed>=5&&a.training.netR>0&&!a.training.halt&&a.holdout.closed>=5&&a.holdout.netR>0&&!a.holdout.halt;}
export function discoveryPlan(rows,cycle,prior=[]){
  const start=rows.length-DTRAIN-DHOLD,end=rows.length-DHOLD;
  if(start<DWARM)return null;
  const {baseline,explore}=generateVariants(cycle);
  // Training rank only, no holdout-informed replacement. Prior outcomes must
  // predate the training window (enforced by caller).
  const score=v=>{const p=prior.filter(x=>x.id===v.id);return p.reduce((n,x)=>n+Math.max(-1,Math.min(1,x.score)),0)/(4+p.length)};
  const all=[...baseline,...explore].map(v=>({variant:v,training:metrics(simulateWindow(rows,start,end,v))}));
  const qualified=all.filter(x=>x.training.closed>=5&&x.training.netR>0&&!x.training.halt);
  const rank=(xs,adaptive)=>xs.slice().sort((a,b)=>(b.training.netR+(adaptive?score(b.variant):0))-(a.training.netR+(adaptive?score(a.variant):0))||a.variant.id.localeCompare(b.variant.id));
  const arm=x=>x?{family:x.variant.family,variant:x.variant,training:x.training,holdout:metrics(simulateWindow(rows,end,rows.length,x.variant))}:null;
  const a=arm(rank(qualified,true)[0]),c=arm(rank(qualified.filter(x=>baseline.some(v=>v.id===x.variant.id)),false)[0]);
  return {adaptive:a,control:c,adaptiveQualified:eligibleArm(a),controlQualified:eligibleArm(c),tested:all,regime:regimeAt(rows,rows.length-1),trainStart:rows[start].epoch,holdoutStart:rows[end].epoch,forwardBars:DFORWARD,policy:DISCOVERY_POLICY};
}
function discoveryEvent(db,id,key,type,message,now){
  return db.prepare("INSERT OR IGNORE INTO quorum_discovery_events(id,symbol,provider,timeframe_seconds,event_type,message,created_at) VALUES (?,?,?,?,?,?,?)").bind(id,...key,type,message,now);
}
export async function nextResearchCycle(db,key,now){
  const old=await db.prepare("SELECT policy FROM quorum_cloud_trials WHERE symbol=? AND provider=? AND timeframe_seconds=? AND policy IN ('bounded-v1','discovery-v2') AND state='FROZEN' ORDER BY cutoff LIMIT 1").bind(...key).first();
  return old?.policy==="bounded-v1"?researchCycle(db,key,now):old?.policy==="discovery-v2"?discoveryCycle(db,key,now):v8Cycle(db,key,now);
}
export async function discoveryCycle(db,key,now){
  const tf=key[2],q=await db.prepare("SELECT epoch,open,high,low,close FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=? AND epoch<=? ORDER BY epoch DESC LIMIT 120").bind(...key,now-tf).all();
  const all=q.results.reverse();if(!all.length)return "NO_DATA";
  const cutoff=all.at(-1).epoch;
  const pending=await db.prepare("SELECT * FROM quorum_cloud_trials WHERE symbol=? AND provider=? AND timeframe_seconds=? AND policy=? AND state='FROZEN' ORDER BY cutoff LIMIT 1").bind(...key,DISCOVERY_POLICY).first();
  if(pending){
    const later=all.filter(r=>r.epoch>=pending.forward_start);
    if(later.length<DFORWARD)return "AWAITING_FORWARD_BARS";
    const window=later.slice(0,DFORWARD),i=all.findIndex(r=>r.epoch===window[0].epoch);
    if(i<DWARM||window[0].epoch!==pending.forward_start||!validWindow(all.slice(i-DWARM,i+DFORWARD),tf)){
      await db.batch([db.prepare("UPDATE quorum_cloud_trials SET state='GAP_REJECTED',completed_at=? WHERE id=? AND state='FROZEN'").bind(now,pending.id),discoveryEvent(db,pending.id+":gap",key,"GAP_REJECTED","Forward window rejected: incomplete or misaligned candles.",now)]);return "GAP_REJECTED";
    }
    const p=JSON.parse(pending.plan_json);
    const a=p.adaptiveQualified?simulateWindow(all,i,i+DFORWARD,p.adaptive.variant):null,c=p.controlQualified?simulateWindow(all,i,i+DFORWARD,p.control.variant):null;
    const matched=!!a&&!!c&&a.closed>=5&&c.closed>=5;
    const outcome=!matched?"INSUFFICIENT_EVIDENCE":a.netR>c.netR&&a.drawdown<=c.drawdown&&!a.halt?"ADAPTIVE_BETTER_WINDOW":"NO_ADAPTIVE_EDGE";
    const positive=!!a&&a.closed>=5&&a.netR>0&&!a.halt;
    const result={prospective:true,first:window[0].epoch,last:window.at(-1).epoch,adaptive:a?metrics(a):null,control:c?metrics(c):null,outcome,candidateResult:positive?"POSITIVE_FORWARD_WINDOW":"NOT_QUALIFIED_OR_NEGATIVE",costModel:"HYPOTHETICAL_ATR_10_PERCENT",notBrokerCertified:true};
    const writes=[];
    for(const [arm,run] of [["adaptive",a],["control",c]])if(run)for(let j=0;j<run.trades.length;j+=8){const group=run.trades.slice(j,j+8);writes.push(db.prepare("INSERT OR IGNORE INTO quorum_cloud_paper(trial_id,arm,epoch,evidence_json) VALUES "+group.map(()=>"(?,?,?,?)").join(",")).bind(...group.flatMap(t=>[pending.id,arm,t.epoch,JSON.stringify(t)])));}
    writes.push(db.prepare("UPDATE quorum_cloud_trials SET state='COMPLETED',result_json=?,completed_at=? WHERE id=? AND state='FROZEN'").bind(JSON.stringify(result),now,pending.id),discoveryEvent(db,pending.id+":completed",key,positive?"POSITIVE_FORWARD_WINDOW":"FORWARD_COMPLETED",outcome+" | "+result.candidateResult+" | one window only",now));
    await db.batch(writes);return "FORWARD_WINDOW_COMPLETED";
  }
  let k=all.length-1;while(k>0&&all[k].epoch-all[k-1].epoch===tf)k--;
  const rows=all.slice(k);if(rows.length<DWARM+DTRAIN+DHOLD||!validWindow(rows,tf))return "AWAITING_CONTIGUOUS_HISTORY";
  // Do not overlap prior forward evaluation intervals, even across policy versions.
  const prev=await db.prepare("SELECT cutoff,forward_start,state FROM quorum_cloud_trials WHERE symbol=? AND provider=? AND timeframe_seconds=? ORDER BY cutoff DESC LIMIT 1").bind(...key).first();
  if(prev&&cutoff<Math.max(prev.cutoff+DFORWARD*tf,prev.state==="HISTORICAL_REJECTED"?0:prev.forward_start+(DFORWARD-1)*tf))return "AWAITING_NEXT_WINDOW";
  const trainStart=rows[rows.length-DTRAIN-DHOLD].epoch;
  const history=await db.prepare("SELECT plan_json,result_json FROM quorum_cloud_trials WHERE symbol=? AND provider=? AND timeframe_seconds=? AND policy=? AND state='COMPLETED' AND completed_at<? ORDER BY cutoff DESC LIMIT 12").bind(...key,DISCOVERY_POLICY,trainStart).all();
  const prior=history.results.flatMap(x=>{const p=JSON.parse(x.plan_json),r=JSON.parse(x.result_json);return ["adaptive","control"].flatMap(a=>p[a]?.variant?.id&&r[a]?.closed>=5?[{id:p[a].variant.id,score:r[a].netR/r[a].closed}]:[]);});
  const p=discoveryPlan(rows,Math.floor(cutoff/(DFORWARD*tf)),prior);if(!p)return "NO_PLAN";
  const id=[...key,DISCOVERY_POLICY,cutoff].join(":"),forward=Math.max(cutoff+tf,Math.ceil(now/tf)*tf),state=p.adaptiveQualified||p.controlQualified?"FROZEN":"HISTORICAL_REJECTED";
  const writes=p.tested.map(x=>db.prepare("INSERT OR IGNORE INTO quorum_strategy_registry(symbol,provider,timeframe_seconds,strategy_id,definition_json,created_at) VALUES (?,?,?,?,?,?)").bind(...key,x.variant.id,JSON.stringify(x.variant),now));
  writes.push(db.prepare("INSERT OR IGNORE INTO quorum_cloud_trials(id,symbol,provider,timeframe_seconds,policy,cutoff,created_at,forward_start,state,plan_json,completed_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)").bind(id,...key,DISCOVERY_POLICY,cutoff,now,forward,state,JSON.stringify(p),state==="HISTORICAL_REJECTED"?now:null),
    discoveryEvent(db,id+":decision",key,state==="FROZEN"?"CANDIDATE_FROZEN":"HISTORICAL_REJECTED",state==="FROZEN"?"Historical gate passed by at least one arm; frozen for later evaluation.":"No selected arm passed both training and holdout.",now));
  await db.batch(writes);return state==="FROZEN"?"TRIAL_FROZEN":"HISTORICAL_REJECTED";
}


// cal (optional session calendar): a gap that the calendar explains as a closure (nightly break, weekend) is not reported as a gap.
export function missingClosedBars(rows,known,last,tf,cal=null){
  const map=new Map(known.map(r=>[r.epoch,r]));
  let conflicts=0,repaired=0;
  const missing=[];
  for(const r of rows){const old=map.get(r[0]);if(old){if([old.open,old.high,old.low,old.close].some((v,i)=>v!==r[i+1]))conflicts++;continue;}missing.push(r);if(last!==null&&r[0]<=last)repaired++;}
  const newer=rows.find(r=>last!==null&&r[0]>last);
  return {missing,conflicts,repaired,gap:!!(newer&&newer[0]>last+tf&&!(cal&&cal.classify(last,newer[0],tf)==="CLOSURE"))};
}
const V8="research-v3";
const V8WARM=40,V8TRAIN=64,V8HOLD=32,V8FORWARD=48,V8SPAN=V8WARM+V8TRAIN+V8HOLD;
function v8Variant(family,p={}){
  const v={family,fast:8,slow:21,lookback:20,threshold:1,stop:1,target:1.5,regime:"ANY",maxBars:6,trail:0,breakeven:0,...p};
  return {...v,id:["v3",family,v.fast,v.slow,v.lookback,v.threshold,v.stop,v.target,v.regime,v.maxBars,v.trail,v.breakeven].join("-")};
}
export function v8Variants(symbol,tf,cycle){
  const base=[v8Variant("trend"),v8Variant("breakout"),v8Variant("reversion")];
  const choices=symbol==="STEP_INDEX"?[
    v8Variant("pullback",{fast:5,slow:21,regime:"TREND",maxBars:8,trail:1.25,breakeven:1}),
    v8Variant("structure",{lookback:12,stop:1.25,target:2,maxBars:8}),
    v8Variant("momentum",{threshold:1.25,regime:"TREND",maxBars:4})
  ]:symbol==="US30"?[
    v8Variant("structure",{lookback:15,stop:1.5,target:2,maxBars:6}),
    v8Variant("momentum",{threshold:1.25,stop:1.5,target:2,maxBars:5}),
    v8Variant("breakout",{lookback:30,stop:1.25,target:2,maxBars:8,trail:1.5})
  ]:[
    v8Variant("momentum",{threshold:1,stop:1.25,target:2,maxBars:tf===900?8:4}),
    v8Variant("pullback",{fast:5,slow:21,regime:"TREND",maxBars:8,breakeven:1}),
    v8Variant("band",{threshold:2,regime:"RANGE",maxBars:6,stop:1.5,target:1.25})
  ];
  return [...base,choices[((Math.trunc(cycle)%choices.length)+choices.length)%choices.length]];
}
export function v8Signal(rows,i,v){
  if(i<Math.max(30,v.slow-1,v.lookback+2))return null;
  if(v.regime!=="ANY"&&regimeAt(rows,i)!==v.regime)return null;
  if(FAMILIES.includes(v.family))return variantSignal(rows,i,v);
  const b=rows[i],p=rows[i-1],atr=atrAt(rows,i);if(!(atr>0))return null;
  const fast=avg(rows.slice(i-v.fast+1,i+1).map(x=>x.close)),slow=avg(rows.slice(i-v.slow+1,i+1).map(x=>x.close));
  let side=0;
  if(v.family==="momentum"){const delta=(b.close-rows[i-5].close)/atr;side=delta>v.threshold?1:delta< -v.threshold?-1:0;}
  if(v.family==="pullback"){side=fast>slow&&p.close<fast&&b.close>fast?1:fast<slow&&p.close>fast&&b.close<fast?-1:0;}
  if(v.family==="structure"){const prior=rows.slice(i-v.lookback,i);side=b.close>Math.max(...prior.map(r=>r.high))?1:b.close<Math.min(...prior.map(r=>r.low))?-1:0;}
  if(v.family==="band"){const values=rows.slice(i-v.slow+1,i+1).map(x=>x.close),sd=Math.sqrt(avg(values.map(x=>(x-slow)**2)));if(sd>0)side=b.close<slow-v.threshold*sd?1:b.close>slow+v.threshold*sd?-1:0;}
  return side?{side,atr}:null;
}
// Independent normalized accounts. One position at a time; stop first,
// adverse gap fills, costs charged on exit, updates to stops only after close.
export function simulateV8(rows,start,end,v,stress=false){
  let equity=100,peak=100,dd=0,streak=0,halt=false,day=null,dayStart=100,position=null,dayLocked=false;
  const trades=[];
  // Session policy, only when the window really contains a closure (validated before this is called): no entry on the first bar after a
  // closure, flat on the last bar before one. Contiguous windows (every earlier experiment) behave exactly as before.
  let unit=Infinity,gapped=false;for(let k=1;k<rows.length;k++){const g=rows[k].epoch-rows[k-1].epoch;if(g<unit)unit=g;}
  for(let k=1;k<rows.length;k++)if(rows[k].epoch-rows[k-1].epoch!==unit){gapped=true;break;}
  for(let i=start;i<end;i++){
    const b=rows[i],d=Math.floor(b.epoch/86400);
    const afterClosure=gapped&&i>0&&b.epoch!==rows[i-1].epoch+unit,beforeClosure=gapped&&i+1<end&&rows[i+1].epoch!==b.epoch+unit;
    if(d!==day){day=d;dayStart=equity;dayLocked=false;}
    if(!position&&!halt&&!dayLocked&&equity>dayStart*.97&&!afterClosure){
      const sig=v8Signal(rows,i-1,v);
      if(sig){
        const risk=sig.atr*v.stop,cost=sig.atr*(stress?.25:.10),slip=stress?.05*sig.atr:0,entry=b.open+sig.side*slip;
        const size=Math.min(.01*equity/(risk+cost+slip),Math.max(0,equity-.97*dayStart)/(risk+cost+slip),equity/entry);
        if(size>0&&entry-sig.side*risk>0&&entry+sig.side*risk*v.target>0)position={side:sig.side,entry,stop:entry-sig.side*risk,target:entry+sig.side*risk*v.target,risk,cost,slip,size,opened:b.epoch,index:i};
      }
    }
    if(!position)continue;
    const p=position,long=p.side===1;
    let exit=null,reason="";
    if(long?b.open<=p.stop:b.open>=p.stop){exit=b.open;reason="GAP_STOP";}
    else if(long?b.low<=p.stop:b.high>=p.stop){exit=p.stop;reason="STOP";}
    else if(long?b.high>=p.target:b.low<=p.target){exit=p.target;reason="TARGET";}
    else if(i-p.index+1>=v.maxBars||i===end-1||beforeClosure){exit=b.close;reason=i===end-1?"WINDOW_END":i-p.index+1>=v.maxBars?"TIME_EXIT":"SESSION_CLOSE";}
    const adverse=long?b.low:b.high;
    const worst=exit!==null&&reason!=="TARGET"?(long?Math.max(adverse,Math.min(p.stop,b.open)):Math.min(adverse,Math.max(p.stop,b.open))):adverse;
    const marked=equity+p.size*(p.side*(worst-p.entry)-p.cost-p.slip);
    dd=Math.max(dd,1-marked/peak);
    if(marked<=dayStart*.97)dayLocked=true;
    if(exit===null&&(dayLocked||dd>=.10)){exit=b.close;reason="RISK_GATE";halt=true;}
    if(exit!==null){
      exit-=p.side*p.slip;
      const netR=(p.side*(exit-p.entry)-p.cost)/p.risk,pnl=p.size*netR*p.risk;
      equity+=pnl;peak=Math.max(peak,equity);dd=Math.max(dd,1-equity/peak);streak=pnl<0?streak+1:0;
      if(equity<=dayStart*.97)dayLocked=true;
      if(dd>=.10||streak>=4||equity<=0)halt=true;
      trades.push({epoch:b.epoch,opened:p.opened,side:p.side,entry:p.entry,exit,netR,pnl,equity,reason});position=null;
    }else{
      const favorable=p.side*(b.close-p.entry);
      if(v.breakeven&&favorable>=v.breakeven*p.risk)p.stop=long?Math.max(p.stop,p.entry):Math.min(p.stop,p.entry);
      if(v.trail){const next=b.close-p.side*v.trail*atrAt(rows,i);p.stop=long?Math.max(p.stop,next):Math.min(p.stop,next);}
    }
  }
  const wins=trades.filter(x=>x.netR>0),losses=trades.filter(x=>x.netR<0),grossLoss=-losses.reduce((n,x)=>n+x.netR,0);
  const netR=trades.reduce((n,x)=>n+x.netR,0);
  return {family:v.family,closed:trades.length,netR,returnPct:equity-100,equity,drawdown:dd,halt,expectancy:trades.length?netR/trades.length:null,profitFactor:grossLoss?wins.reduce((n,x)=>n+x.netR,0)/grossLoss:null,trades};
}
function v8Score(rows,v){
  const start=V8WARM,split=start+V8TRAIN/2,end=start+V8TRAIN;
  const first=metrics(simulateV8(rows,start,split,v)),second=metrics(simulateV8(rows,split,end,v)),stress=metrics(simulateV8(rows,start,end,v,true));
  return {variant:v,first,second,stress,eligible:first.closed>=3&&second.closed>=3&&first.netR>0&&second.netR>0&&stress.netR>0&&!first.halt&&!second.halt&&!stress.halt};
}
function v8Hold(rows,x){
  if(!x)return null;
  const start=V8WARM+V8TRAIN,holdout=metrics(simulateV8(rows,start,V8SPAN,x.variant)),stressHold=metrics(simulateV8(rows,start,V8SPAN,x.variant,true));
  const training={closed:x.first.closed+x.second.closed,netR:x.first.netR+x.second.netR,halt:x.first.halt||x.second.halt};
  return {family:x.variant.family,variant:x.variant,training,holdout,stressHold,qualified:holdout.closed>=4&&holdout.netR>0&&stressHold.netR>0&&!holdout.halt&&!stressHold.halt};
}
export function researchQuality(rows,tf){
  if(!rows.length)return {bars:0,contiguous:0,gaps:0,missing:0};
  let contiguous=1,gaps=0,missing=0;
  for(let i=1;i<rows.length;i++){const d=rows[i].epoch-rows[i-1].epoch;if(d===tf)contiguous++;else{contiguous=1;gaps++;missing+=Math.max(0,Math.round(d/tf)-1);}}
  return {bars:rows.length,contiguous,gaps,missing};
}
async function v8Rows(db,key,from,to,limit){
  return (await db.prepare("SELECT epoch,open,high,low,close FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=? AND epoch>=? AND epoch<=? ORDER BY epoch ASC LIMIT ?").bind(...key,from,to,limit).all()).results;
}
export async function v8Cycle(db,key,now){
  const tf=key[2],pending=await db.prepare("SELECT * FROM quorum_cloud_trials WHERE symbol=? AND provider=? AND timeframe_seconds=? AND policy=? AND state='FROZEN' ORDER BY cutoff LIMIT 1").bind(...key,V8).first();
  if(pending){
    const cal=streamCal(key,pending.forward_start),end=barAdd(cal,pending.forward_start,V8FORWARD-1,tf),from=barAdd(cal,pending.forward_start,-V8WARM,tf);
    if(now<end+tf)return "AWAITING_FORWARD_BARS";
    const rows=await v8Rows(db,key,from,end,V8WARM+V8FORWARD);
    if(rows.length!==V8WARM+V8FORWARD||rows[0]?.epoch!==from||!validWindow(rows,tf,cal)){
      // Allow a bounded repair grace interval before rejecting the window.
      if(now<end+tf+3600)return "AWAITING_GAP_RECOVERY";
      await db.batch([db.prepare("UPDATE quorum_cloud_trials SET state='GAP_REJECTED',completed_at=? WHERE id=? AND state='FROZEN'").bind(now,pending.id),discoveryEvent(db,pending.id+":gap",key,"GAP_REJECTED","V8 forward window failed continuity after recovery grace.",now)]);return "GAP_REJECTED";
    }
    const plan=JSON.parse(pending.plan_json),run=(a,stress=false)=>a?.qualified?simulateV8(rows,V8WARM,rows.length,a.variant,stress):null;
    const a=run(plan.adaptive),c=run(plan.control),as=run(plan.adaptive,true),cs=run(plan.control,true);
    const matched=!!a&&!!c&&a.closed>=5&&c.closed>=5;
    const positive=!!a&&a.closed>=5&&a.netR>0&&as.netR>0&&!a.halt&&!as.halt;
    const result={prospective:true,first:pending.forward_start,last:end,adaptive:a?metrics(a):null,control:c?metrics(c):null,adaptiveStress:as?metrics(as):null,controlStress:cs?metrics(cs):null,outcome:!matched?"INSUFFICIENT_EVIDENCE":a.netR>c.netR&&a.drawdown<=c.drawdown&&!a.halt?"ADAPTIVE_BETTER_WINDOW":"NO_ADAPTIVE_EDGE",candidateResult:positive?"POSITIVE_FORWARD_WINDOW":"NOT_QUALIFIED_OR_NEGATIVE",costModel:"V8_HYPOTHETICAL_0.10_ATR_STRESS_0.25_ATR_PLUS_SLIPPAGE",notBrokerCertified:true};
    const writes=[];
    for(const [arm,r] of [["adaptive",a],["control",c]])if(r)for(let j=0;j<r.trades.length;j+=8){const group=r.trades.slice(j,j+8);writes.push(db.prepare("INSERT OR IGNORE INTO quorum_cloud_paper(trial_id,arm,epoch,evidence_json) VALUES "+group.map(()=>"(?,?,?,?)").join(",")).bind(...group.flatMap(t=>[pending.id,arm,t.epoch,JSON.stringify(t)])));}
    writes.push(db.prepare("UPDATE quorum_cloud_trials SET state='COMPLETED',result_json=?,completed_at=? WHERE id=? AND state='FROZEN'").bind(JSON.stringify(result),now,pending.id),discoveryEvent(db,pending.id+":completed",key,positive?"POSITIVE_FORWARD_WINDOW":"FORWARD_COMPLETED",result.outcome+" | "+result.candidateResult+" | stress comparison; not certification",now));
    await db.batch(writes);return "FORWARD_WINDOW_COMPLETED";
  }
  const job=await db.prepare("SELECT * FROM quorum_v8_jobs WHERE symbol=? AND provider=? AND timeframe_seconds=? AND state='RUNNING' ORDER BY cutoff LIMIT 1").bind(...key).first();
  if(job){
    const cal=streamCal(key,job.cutoff),rows=await v8Rows(db,key,barAdd(cal,job.cutoff,-(V8SPAN-1),tf),job.cutoff,V8SPAN);
    if(rows.length!==V8SPAN||!validWindow(rows,tf,cal)){await db.prepare("UPDATE quorum_v8_jobs SET state='DATA_REJECTED',updated_at=? WHERE id=?").bind(now,job.id).run();return "JOB_DATA_REJECTED";}
    // Frozen training snapshot: revision conflicts cannot silently change candidate results.
    if(JSON.stringify(rows)!==job.snapshot_json){await db.prepare("UPDATE quorum_v8_jobs SET state='DATA_REJECTED',updated_at=? WHERE id=?").bind(now,job.id).run();return "JOB_SNAPSHOT_CHANGED";}
    const variants=JSON.parse(job.variants_json),scores=JSON.parse(job.scores_json);
    if(scores.length<variants.length){
      const score=v8Score(rows,variants[scores.length]);scores.push(score);
      await db.prepare("UPDATE quorum_v8_jobs SET scores_json=?,updated_at=? WHERE id=? AND scores_json=?").bind(JSON.stringify(scores),now,job.id,job.scores_json).run();return "DISCOVERY_BATCH_"+scores.length+"_OF_"+variants.length;
    }
    const history=(await db.prepare("SELECT plan_json,result_json FROM quorum_cloud_trials WHERE symbol=? AND provider=? AND timeframe_seconds=? AND policy=? AND state='COMPLETED' AND completed_at<? ORDER BY cutoff DESC LIMIT 12").bind(...key,V8,rows[V8WARM].epoch).all()).results;
    const priors=history.flatMap(x=>{const p=JSON.parse(x.plan_json),r=JSON.parse(x.result_json);return p.adaptive?.variant?.id&&r.adaptive?.closed>=5?[{id:p.adaptive.variant.id,score:r.adaptive.netR/r.adaptive.closed}]:[]});
    const rank=(a,adaptive)=>a.filter(x=>x.eligible).sort((x,y)=>{const points=z=>z.first.netR+z.second.netR+(adaptive?priors.filter(p=>p.id===z.variant.id).reduce((n,p)=>n+Math.max(-1,Math.min(1,p.score)),0)/(4+priors.length):0);return points(y)-points(x)||x.variant.id.localeCompare(y.variant.id)});
    const adaptive=v8Hold(rows,rank(scores.slice(),true)[0]),control=v8Hold(rows,rank(scores.slice(0,3),false)[0]);
    const plan={policy:V8,adaptive,control,adaptiveQualified:!!adaptive?.qualified,controlQualified:!!control?.qualified,tested:scores.map(x=>({variant:x.variant,training:{closed:x.first.closed+x.second.closed,netR:x.first.netR+x.second.netR,drawdown:Math.max(x.first.drawdown,x.second.drawdown),halt:x.first.halt||x.second.halt},walkForward:[x.first,x.second],stress:x.stress})),forwardBars:V8FORWARD,regime:regimeAt(rows,rows.length-1)};
    const state=plan.adaptiveQualified||plan.controlQualified?"FROZEN":"HISTORICAL_REJECTED",forward=Math.max(barAdd(cal,job.cutoff,1,tf),firstBarAtOrAfter(cal,Math.ceil(now/tf)*tf,tf));
    // Shared governance: register every variant (best effort, never blocks collection) and gate the promotion to a shadow account below.
    const govId=async v=>govSha("v8|"+key.join("|")+"|"+v.id);
    for(const v of variants)await registerHypothesis(db,{engine:"v8",artifactId:await govId(v),spec:{definition:v},symbol:key[0],provider:key[1],timeframe:key[2],now});
        const writes=variants.map(v=>db.prepare("INSERT OR IGNORE INTO quorum_strategy_registry(symbol,provider,timeframe_seconds,strategy_id,definition_json,created_at) VALUES (?,?,?,?,?,?)").bind(...key,v.id,JSON.stringify(v),now));
    writes.push(db.prepare("INSERT OR IGNORE INTO quorum_cloud_trials(id,symbol,provider,timeframe_seconds,policy,cutoff,created_at,forward_start,state,plan_json,completed_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)").bind(job.id,...key,V8,job.cutoff,now,forward,state,JSON.stringify(plan),state==="HISTORICAL_REJECTED"?now:null),db.prepare("UPDATE quorum_v8_jobs SET state='FINISHED',updated_at=? WHERE id=?").bind(now,job.id),discoveryEvent(db,job.id+":decision",key,state==="FROZEN"?"CANDIDATE_FROZEN":"HISTORICAL_REJECTED","V8 two chronological training slices, separate holdout and cost stress; "+state,now));
    if(plan.adaptiveQualified&&allowedProvider(key[0],key[2],key[1])&&(await promotionGate(db,{artifactId:await govId(plan.adaptive.variant)})).allowed){const prev=await db.prepare("SELECT account_json FROM quorum_shadow_accounts WHERE symbol=? AND timeframe_seconds=? AND state='COMPLETED' ORDER BY updated_at DESC,id DESC LIMIT 1").bind(key[0],tf).first();const equity=prev?JSON.parse(prev.account_json).equity:25;if(equity>0)writes.push(db.prepare("INSERT OR IGNORE INTO quorum_shadow_accounts(id,symbol,provider,timeframe_seconds,strategy_json,forward_start,next_epoch,state,account_json,created_at,updated_at) SELECT ?,?,?,?,?,?,?,'ACTIVE',?,?,? WHERE NOT EXISTS (SELECT 1 FROM quorum_shadow_accounts WHERE symbol=? AND timeframe_seconds=? AND state IN ('ACTIVE','GAP_SUSPENDED'))").bind(job.id,...key,JSON.stringify(plan.adaptive.variant),forward,forward,JSON.stringify({...initialShadow(),equity,peak:equity,dayStart:equity}),now,now,key[0],key[2]));}
    await db.batch(writes);return state==="FROZEN"?"TRIAL_FROZEN":"HISTORICAL_REJECTED";
  }
  const all=(await db.prepare("SELECT epoch,open,high,low,close FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=? AND epoch<=? ORDER BY epoch DESC LIMIT 136").bind(...key,now-tf).all()).results.reverse();
  const cal=streamCal(key,now-tf);
  if(all.length!==V8SPAN||!validWindow(all,tf,cal))return "AWAITING_V8_HISTORY";
  const cutoff=all.at(-1).epoch;
  const previous=await db.prepare("SELECT cutoff,forward_start,state,policy FROM quorum_cloud_trials WHERE symbol=? AND provider=? AND timeframe_seconds=? ORDER BY cutoff DESC LIMIT 1").bind(...key).first();
  if(previous&&cutoff<Math.max(barAdd(cal,previous.cutoff,V8FORWARD,tf),previous.state==="HISTORICAL_REJECTED"?0:barAdd(cal,previous.forward_start,(previous.policy===V8?V8FORWARD:24)-1,tf)))return "AWAITING_NEXT_WINDOW";
  const id=[...key,V8,cutoff].join(":"),variants=v8Variants(key[0],tf,Math.floor(cutoff/(V8FORWARD*tf)));
  await db.prepare("INSERT OR IGNORE INTO quorum_v8_jobs(id,symbol,provider,timeframe_seconds,cutoff,state,variants_json,snapshot_json,scores_json,created_at,updated_at) VALUES (?,?,?,?,?,'RUNNING',?,?, '[]',?,?)").bind(id,...key,cutoff,JSON.stringify(variants),JSON.stringify(all),now,now).run();return "DISCOVERY_JOB_STARTED";
}


export function v8Leaderboard(trials){
  const records=new Map();
  const ordered=trials.slice().sort((a,b)=>a.forward_start-b.forward_start);
  for(const t of ordered){
    if(t.state!=="COMPLETED"||t.policy!==V8)continue;
    let p,r;try{p=JSON.parse(t.plan_json);r=JSON.parse(t.result_json)}catch{continue;}
    const seen=new Set();
    for(const arm of ["adaptive","control"]){
      const id=p[arm]?.variant?.id,a=r[arm],stress=r[arm+"Stress"];
      if(!id||!a||!stress||seen.has(id)||!r.prospective||!Number.isSafeInteger(r.first)||!Number.isSafeInteger(r.last)||r.first!==t.forward_start||r.last<r.first||!Number.isFinite(a.netR)||!Number.isFinite(stress.netR)||!Number.isFinite(a.drawdown)||!Number.isFinite(stress.drawdown)||!Number.isInteger(a.closed)||a.closed<0)continue;
      seen.add(id);
      const x=records.get(id)||{id,family:p[arm].variant.family,windows:0,trades:0,positiveWindows:0,netR:0,stressNetR:0,maxDrawdown:0,maxStressDrawdown:0,lastEnd:0,consecutiveFailures:0};
      if(r.first<=x.lastEnd)continue;
      x.windows++;x.trades+=a.closed;x.netR+=a.netR;x.stressNetR+=stress.netR;x.maxDrawdown=Math.max(x.maxDrawdown,a.drawdown);x.maxStressDrawdown=Math.max(x.maxStressDrawdown,stress.drawdown);x.lastEnd=r.last;
      const positive=a.closed>=5&&a.netR>0&&stress.netR>0&&!a.halt&&!stress.halt;
      x.positiveWindows+=positive?1:0;x.consecutiveFailures=positive?0:x.consecutiveFailures+1;
      records.set(id,x);
    }
  }
  return [...records.values()].map(x=>({...x,status:x.consecutiveFailures>=3?"REVIEW_REQUIRED":x.windows>=5&&x.trades>=50&&x.positiveWindows/x.windows>=.6&&x.netR>0&&x.stressNetR>0&&x.maxStressDrawdown<.10?"RESEARCH_REVIEW_ELIGIBLE":"INSUFFICIENT_EVIDENCE",expectancy:x.trades?x.netR/x.trades:null})).sort((a,b)=>b.windows-a.windows||b.stressNetR-a.stressNetR||a.id.localeCompare(b.id));
}
export function compareTimeframes(m5,m15){
  const map=new Map(m5.map(b=>[b.epoch,b]));
  let matched=0,mismatch=0,unmatched=0;
  for(const b of m15){const rows=[map.get(b.epoch),map.get(b.epoch+300),map.get(b.epoch+600)];if(rows.some(r=>!r)){unmatched++;continue;}
    matched++;
    const aggregate=[rows[0].open,Math.max(...rows.map(r=>r.high)),Math.min(...rows.map(r=>r.low)),rows[2].close];
    if([b.open,b.high,b.low,b.close].some((v,i)=>Math.abs(v-aggregate[i])>Math.max(1e-8,Math.abs(v)*1e-8)))mismatch++;
  }
  return {matched,mismatch,unmatched,status:matched===0?"INSUFFICIENT_OVERLAP":mismatch?"DIFFERENCES_RECORDED":"MATCHED_SAMPLE"};
}


/* V9: provider calendar evidence, prospective shadow book and research audit.
 * Existing research-v3 cohorts retain their frozen simulator and result schema.
 */
export function parseCalendar(payload,date){
  if(payload?.error||payload?.msg_type!=="trading_times"||payload.req_id!==1||payload.echo_req?.trading_times!==date||!Array.isArray(payload.trading_times?.markets))throw Error("CALENDAR_RESPONSE_INVALID");
  const result=[];
  for(const market of payload.trading_times.markets)for(const sub of market.submarkets||[])for(const entry of sub.symbols||[]){
    const symbol=Object.keys(DERIV).find(k=>DERIV[k]===(entry.underlying_symbol??entry.symbol));
    if(!symbol)continue;
    const opens=entry.times?.open,closes=entry.times?.close;
    if(!Array.isArray(opens)||!Array.isArray(closes)||opens.length!==closes.length||opens.length>12||!opens.every(x=>typeof x==="string"&&/^(?:[01]\d|2[0-4]):[0-5]\d(?::[0-5]\d)?$/.test(x))||!closes.every(x=>typeof x==="string"&&/^(?:[01]\d|2[0-4]):[0-5]\d(?::[0-5]\d)?$/.test(x)))continue;
    result.push({symbol,date,opens,closes,tradingDays:Array.isArray(entry.trading_days)?entry.trading_days:[],events:Array.isArray(entry.events)?entry.events.slice(0,12):[]});
  }
  if(!result.length)throw Error("CALENDAR_NO_FOCUS_SYMBOLS");
  return result;
}
async function collectCalendar(env,now){
  const db=env.RESEARCH_DB,date=new Date(now*1000).toISOString().slice(0,10),worker="cloud-session-calendar";
  const save=status=>db.prepare("INSERT INTO quorum_workers(worker_id,worker_type,status,heartbeat_at) VALUES (?,'SESSION_CALENDAR',?,?) ON CONFLICT(worker_id) DO UPDATE SET status=excluded.status,heartbeat_at=excluded.heartbeat_at").bind(worker,status,now);
  await save("RUNNING").run();
  try{
    const p=await gatewayRequest(null,300,"latest",date),rows=parseCalendar(p,date);
    const writes=rows.map(r=>db.prepare("INSERT INTO quorum_session_calendar(symbol,provider,utc_date,evidence_json,observed_at) VALUES (?,'DERIV_PUBLIC',?,?,?) ON CONFLICT(symbol,provider,utc_date) DO UPDATE SET evidence_json=excluded.evidence_json,observed_at=excluded.observed_at").bind(r.symbol,date,JSON.stringify(r),now));
    writes.push(save("CALENDAR_OBSERVED"));await db.batch(writes);return "CALENDAR_OBSERVED";
  }catch(err){const msg=String(err?.message??"");const status=/^DERIV_[A-Za-z0-9_]{1,64}$/.test(msg)?msg:"CALENDAR_UNVERIFIED";await save(status).run();return {status,retryAfter:err?.retryAfter};}
}
// Fixed shadow slots reserve 25 units of a 100-unit book per focus stream.
// Each slot risks <=0.5% of its own capital per entry; total modeled
// initial-stop risk <=0.5% book if all four slots are active. Gap risk may exceed.
export function initialShadow(){return {equity:25,peak:25,dd:0,position:null,streak:0,halt:false,day:null,dayStart:25,dayLocked:false,closed:0,netR:0};}
// cal+tf (optional): session policy as in the V12 simulator, no entry on the first bar after a closure, flat on the last bar before one.
export function shadowStep(state,rows,i,v,final=false,cal=null,tf=0){
  const x=JSON.parse(JSON.stringify(state)),b=rows[i],day=Math.floor(b.epoch/86400),events=[];
  const afterClosure=!!cal&&i>0&&b.epoch!==rows[i-1].epoch+tf,beforeClosure=!!cal&&cal.next(b.epoch,tf)!==b.epoch+tf;
  if(day!==x.day){x.day=day;x.dayStart=x.equity;x.dayLocked=false;}
  if(!x.position&&!x.halt&&!x.dayLocked&&!afterClosure){
    const sig=v8Signal(rows,i-1,v);
    if(sig){
      const risk=sig.atr*v.stop,cost=.10*sig.atr,entry=b.open,stop=entry-sig.side*risk,target=entry+sig.side*risk*v.target;
      const size=Math.min(.125/(risk+cost),.005*x.equity/(risk+cost),Math.max(0,x.equity-.97*x.dayStart)/(risk+cost),x.equity/entry);
      if(size>0&&stop>0&&target>0){x.position={side:sig.side,entry,stop,target,risk,cost,size,remaining:size,opened:b.epoch,age:0,partial:false,realized:0,netR:0};events.push({type:"OPEN",price:entry,size});}
    }
  }
  const p=x.position;
  if(p){
    p.age++;const long=p.side===1;
    const close=(amount,price,type)=>{
      const pnl=amount*(p.side*(price-p.entry)-p.cost);
      x.equity+=pnl;p.realized+=pnl;p.netR+=pnl/(p.size*p.risk);p.remaining-=amount;events.push({type,price,size:amount,pnl});
    };
    const adverse=long?b.low:b.high;
    const stopHit=long?b.low<=p.stop:b.high>=p.stop;
    const worst=stopHit?(long?Math.min(b.open,p.stop):Math.max(b.open,p.stop)):adverse;
    const marked=x.equity+p.remaining*(p.side*(worst-p.entry)-p.cost);
    x.dd=Math.max(x.dd,1-marked/x.peak);
    if(marked<=.97*x.dayStart)x.dayLocked=true;
    if(stopHit)close(p.remaining,long?Math.min(b.open,p.stop):Math.max(b.open,p.stop),"STOP");
    else{
      const first=p.entry+p.side*p.risk;
      if(!p.partial&&v.target>1&&(long?b.high>=first:b.low<=first)){close(p.size*.5,first,"PARTIAL_1R");p.partial=true;}
      if(p.remaining>0&&(long?b.high>=p.target:b.low<=p.target))close(p.remaining,p.target,"TARGET");
      else if(p.remaining>0&&(final||p.age>=v.maxBars||x.dayLocked||x.dd>=.10||beforeClosure))close(p.remaining,b.close,final?"WINDOW_END":x.dayLocked||x.dd>=.10?"RISK_EXIT":p.age>=v.maxBars?"TIME_EXIT":"SESSION_CLOSE");
    }
    if(p.remaining<=1e-12){x.closed++;x.netR+=p.netR;x.streak=p.realized<0?x.streak+1:0;x.position=null;}
    else{
      if(p.partial)p.stop=long?Math.max(p.stop,p.entry):Math.min(p.stop,p.entry);
      if(v.trail){const next=b.close-p.side*v.trail*atrAt(rows,i);p.stop=long?Math.max(p.stop,next):Math.min(p.stop,next);}
    }
    x.peak=Math.max(x.peak,x.equity);x.dd=Math.max(x.dd,1-x.equity/x.peak);
    if(x.equity<=.97*x.dayStart)x.dayLocked=true;
    if(x.dd>=.10||x.streak>=4||x.equity<=0)x.halt=true;
  }
  return {state:x,events,epoch:b.epoch};
}
// Separate prospective experiment: starts only after registration. No retroactive
// paper trades on already known candles. One atomic bar per scheduled step.
export async function shadowCycle(db,key,now){
  const tf=key[2],row=await db.prepare("SELECT * FROM quorum_shadow_accounts WHERE symbol=? AND provider=? AND timeframe_seconds=? AND state IN ('ACTIVE','GAP_SUSPENDED') ORDER BY created_at LIMIT 1").bind(...key).first();
  if(!row)return "SHADOW_AWAITING_FUTURE_TRIAL";
  if(now<row.next_epoch+tf)return "SHADOW_AWAITING_BAR";
  const strategy=JSON.parse(row.strategy_json),isV12=strategy.policy===V12.V12_POLICY,warm=isV12?V12.WARM:V8WARM;
  const cal=streamCal(key,row.forward_start),from=barAdd(cal,row.next_epoch,-warm,tf);
  const bars=await v8Rows(db,key,from,row.next_epoch,warm+1);
  if(bars.length!==warm+1||bars[0]?.epoch!==from||!validWindow(bars,tf,cal)){
    if(now<row.next_epoch+tf+3600)return "SHADOW_AWAITING_REPAIR";
    await db.prepare("UPDATE quorum_shadow_accounts SET state='GAP_SUSPENDED',updated_at=? WHERE id=? AND next_epoch=?").bind(now,row.id,row.next_epoch).run();return "SHADOW_GAP_SUSPENDED";
  }
  const final=row.next_epoch>=barAdd(cal,row.forward_start,(isV12?V12.FORWARD:V8FORWARD)-1,tf),step=isV12?Accept.bookStep(JSON.parse(row.account_json),bars,warm,strategy,tf,final,cal):shadowStep(JSON.parse(row.account_json),bars,warm,strategy,final,cal,tf);
  await db.batch([db.prepare("INSERT OR IGNORE INTO quorum_shadow_bars(account_id,epoch,evidence_json) VALUES (?,?,?)").bind(row.id,row.next_epoch,JSON.stringify(step)),db.prepare("UPDATE quorum_shadow_accounts SET next_epoch=?,state=?,account_json=?,updated_at=? WHERE id=? AND next_epoch=?").bind(barAdd(cal,row.next_epoch,1,tf),final?"COMPLETED":"ACTIVE",JSON.stringify(step.state),now,row.id,row.next_epoch)]);
  return final?"SHADOW_COMPLETED":"SHADOW_BAR_STORED";
}
// Descriptive uncertainty over non-overlapping cohort returns (not an IID trade
// sample). Bonferroni screen uses number of tested variants, not winners alone.
// No significance or certification claim for tiny or serially dependent samples.
async function persistLifecycle(db,key,trialId,now){
  const evidence=(await db.prepare("SELECT policy,state,forward_start,plan_json,result_json FROM quorum_cloud_trials WHERE symbol=? AND provider=? AND timeframe_seconds=? AND policy=? AND state='COMPLETED' ORDER BY cutoff DESC LIMIT 100").bind(...key,V8).all()).results;
  const changes=v8Leaderboard(evidence),writes=[];
  for(const x of changes){
    const prev=await db.prepare("SELECT status FROM quorum_strategy_lifecycle WHERE symbol=? AND provider=? AND timeframe_seconds=? AND strategy_id=?").bind(...key,x.id).first();
    writes.push(db.prepare("INSERT INTO quorum_strategy_lifecycle(symbol,provider,timeframe_seconds,strategy_id,status,evidence_json,updated_at) VALUES (?,?,?,?,?,?,?) ON CONFLICT(symbol,provider,timeframe_seconds,strategy_id) DO UPDATE SET status=excluded.status,evidence_json=excluded.evidence_json,updated_at=excluded.updated_at").bind(...key,x.id,x.status,JSON.stringify(x),now));
    if(prev?.status!==x.status)writes.push(discoveryEvent(db,trialId+":"+x.id+":"+x.status,key,"STRATEGY_"+x.status,x.id+" | "+x.windows+" independent windows | review only",now));
  }
  writes.push(db.prepare("INSERT OR IGNORE INTO quorum_lifecycle_checkpoints(trial_id,processed_at) VALUES (?,?)").bind(trialId,now));
  await db.batch(writes);return "STRATEGY_LIFECYCLE_UPDATED";
}
export function statisticalAudit(returns,tested){
  const xs=returns.filter(Number.isFinite),n=xs.length,m=Math.max(1,tested|0);
  if(n<20)return {n,tested:m,status:"INSUFFICIENT_WINDOWS"};
  const mean=avg(xs),sd=Math.sqrt(xs.reduce((a,b)=>a+(b-mean)**2,0)/(n-1)),se=sd/Math.sqrt(n);
  // Hoeffding on bounded sign outcomes: conservative under independent windows,
  // independence itself is not established by this calculation.
  const positive=xs.filter(v=>v>0).length/n,bound=Math.max(0,positive-Math.sqrt(Math.log(m/.05)/(2*n)));
  return {n,tested:m,mean,descriptiveSE:se,positiveFraction:positive,adjustedSignLower:bound,status:"DESCRIPTIVE_ONLY_DEPENDENCE_UNVERIFIED"};
}
async function dashboardData(db,url){
  const symbol=url.searchParams.get("symbol")||"STEP_INDEX",tf=Number(url.searchParams.get("tf")||300),provider=url.searchParams.get("provider")||"DERIV_PUBLIC";
  if(!allowedProvider(symbol,tf,provider))throw Error("INVALID_STREAM");
  const key=[symbol,provider,tf];
  const [streams,workers,candles,trials,paper,events,registry,discoveries,jobs,evidence,cross,calendar,shadow,gateway,comparison,v12jobs,coverage,history,book]=await Promise.all([
    db.prepare(`SELECT m.symbol,m.provider,m.timeframe_seconds,m.enabled,c.status,c.last_candle_epoch,c.last_attempt_at,c.last_success_at,c.failure_count,
      ((SELECT MAX(epoch) FROM quorum_candles b WHERE b.symbol=m.symbol AND b.provider=m.provider AND b.timeframe_seconds=m.timeframe_seconds)-(SELECT MIN(epoch) FROM quorum_candles b WHERE b.symbol=m.symbol AND b.provider=m.provider AND b.timeframe_seconds=m.timeframe_seconds))/m.timeframe_seconds+1 AS candle_count,
      (SELECT close FROM quorum_candles b WHERE b.symbol=m.symbol AND b.provider=m.provider AND b.timeframe_seconds=m.timeframe_seconds ORDER BY epoch DESC LIMIT 1) AS last_close,
      (SELECT close FROM quorum_candles b WHERE b.symbol=m.symbol AND b.provider=m.provider AND b.timeframe_seconds=m.timeframe_seconds ORDER BY epoch DESC LIMIT 1 OFFSET 1) AS previous_close
      FROM quorum_markets m LEFT JOIN quorum_collectors c ON c.symbol=m.symbol AND c.provider=m.provider AND c.timeframe_seconds=m.timeframe_seconds WHERE m.provider IN ('DERIV_PUBLIC','BIQUOTE_AGGREGATE','DERIV_CTRADER_DEMO') AND m.enabled=1 AND ((m.symbol IN ('STEP_INDEX','US30','BTCUSD') AND m.timeframe_seconds=300) OR (m.symbol='XAUUSD' AND m.timeframe_seconds IN (300,900))) ORDER BY m.provider,m.symbol,m.timeframe_seconds`).all(),
    db.prepare("SELECT worker_id,status,heartbeat_at FROM quorum_workers LIMIT 32").all(),
    db.prepare("SELECT epoch,open,high,low,close FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=? ORDER BY epoch DESC LIMIT 180").bind(...key).all(),
    db.prepare("SELECT id,state,cutoff,created_at,forward_start,completed_at,plan_json,result_json FROM quorum_cloud_trials WHERE symbol=? AND provider=? AND timeframe_seconds=? ORDER BY cutoff DESC LIMIT 12").bind(...key).all(),
    db.prepare("SELECT p.trial_id,p.arm,p.epoch,p.evidence_json FROM quorum_cloud_paper p JOIN quorum_cloud_trials t ON t.id=p.trial_id WHERE t.symbol=? AND t.provider=? AND t.timeframe_seconds=? ORDER BY p.epoch DESC LIMIT 48").bind(...key).all(),
    db.prepare("SELECT event_type,component,severity,message,created_at FROM quorum_system_events ORDER BY id DESC LIMIT 20").all(),
    db.prepare("SELECT strategy_id,definition_json,created_at FROM quorum_strategy_registry WHERE symbol=? AND provider=? AND timeframe_seconds=? ORDER BY created_at DESC,strategy_id LIMIT 24").bind(...key).all(),
    db.prepare("SELECT event_type,message,created_at FROM quorum_discovery_events WHERE symbol=? AND provider=? AND timeframe_seconds=? ORDER BY created_at DESC LIMIT 30").bind(...key).all(),
    db.prepare("SELECT id,state,cutoff,created_at,updated_at,variants_json,scores_json FROM quorum_v8_jobs WHERE symbol=? AND provider=? AND timeframe_seconds=? ORDER BY cutoff DESC LIMIT 12").bind(...key).all(),
    db.prepare("SELECT policy,state,forward_start,plan_json,result_json FROM quorum_cloud_trials WHERE symbol=? AND provider=? AND timeframe_seconds=? AND policy=? AND state='COMPLETED' ORDER BY cutoff DESC LIMIT 100").bind(...key,V8).all(),
    db.prepare("SELECT epoch,open,high,low,close FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=? ORDER BY epoch DESC LIMIT 180").bind(symbol,provider,tf===300?900:300).all(),
    db.prepare("SELECT utc_date,evidence_json,observed_at FROM quorum_session_calendar WHERE symbol=? AND provider=? ORDER BY utc_date DESC LIMIT 3").bind(symbol,provider).all(),
    db.prepare("SELECT id,state,forward_start,next_epoch,account_json,updated_at FROM quorum_shadow_accounts WHERE symbol=? AND provider=? AND timeframe_seconds=? ORDER BY created_at DESC LIMIT 12").bind(...key).all(),
    db.prepare("SELECT provider,status,reason,failures,next_probe_at,updated_at FROM quorum_provider_gateway WHERE provider=?").bind(provider).all(),
    db.prepare("SELECT epoch,open,high,low,close FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=? ORDER BY epoch DESC LIMIT 180").bind(symbol,provider==="DERIV_PUBLIC"?ALT:"DERIV_PUBLIC",tf).all(),
    db.prepare("SELECT id,state,cutoff,forward_start,updated_at,scores_json,decision_json,hypotheses_json FROM quorum_v12_jobs WHERE symbol=? AND provider=? AND timeframe_seconds=? ORDER BY cutoff DESC LIMIT 100").bind(...key).all(),
    db.prepare("SELECT ((SELECT MAX(epoch) FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=?)-(SELECT MIN(epoch) FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=?))/? + 1 n,(SELECT MIN(epoch) FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=?) first,(SELECT MAX(epoch) FROM quorum_candles WHERE symbol=? AND provider=? AND timeframe_seconds=?) last").bind(...key,...key,tf,...key,...key).all(),
    db.prepare("SELECT next_end,status,updated_at,pages FROM quorum_v12_history WHERE symbol=? AND provider=? AND timeframe_seconds=?").bind(...key).all(),
    db.prepare("SELECT symbol,provider,timeframe_seconds,state,account_json FROM (SELECT symbol,provider,timeframe_seconds,state,account_json,ROW_NUMBER() OVER(PARTITION BY symbol,timeframe_seconds ORDER BY CASE WHEN state IN ('ACTIVE','GAP_SUSPENDED') THEN 0 ELSE 1 END,updated_at DESC,id DESC) rn FROM quorum_shadow_accounts) WHERE rn=1 LIMIT 4").all()
  ]);
  const rows=candles.results.reverse();
  let rules={state:[],signals:[],available:false};
  try{
    const [rs,sg]=await Promise.all([
      db.prepare("SELECT symbol,provider,timeframe_seconds,rule,bars,gap_count,last_epoch,status,last_signal_epoch,evaluated_at FROM quorum_rule_state ORDER BY symbol,provider,timeframe_seconds").all(),
      db.prepare("SELECT symbol,provider,timeframe_seconds,rule,epoch,side,source,entry,stop,tp1,tp1_share,trail_mult,exit_epoch FROM quorum_rule_signals ORDER BY epoch DESC LIMIT 30").all()]);
    rules={classification:"OBSERVATIONAL_UNQUALIFIED",state:rs.results,signals:sg.results,available:true};
  }catch{rules.available=false;}
  return {rules,streams:streams.results,workers:workers.results,candles:rows,trials:trials.results,paper:paper.results,events:events.results,registry:registry.results,discoveries:discoveries.results,jobs:jobs.results,provider,v12:{policy:V12.V12_POLICY,review:Accept.reviewEvidence(v12jobs.results,tf),jobs:v12jobs.results.slice(0,6).map(j=>({...j,scores_json:undefined,hypotheses_json:undefined,progress:JSON.parse(j.scores_json).done.length,phase:JSON.parse(j.scores_json).parts.length,decision_json:j.decision_json?JSON.stringify(Object.fromEntries(Object.entries(JSON.parse(j.decision_json)).filter(([k])=>k!=="forwardSnapshot"))):null})),coverage:V12.coverageStats(coverage.results[0],tf,Math.floor(Date.now()/1000)),history:history.results[0]??null,portfolio:Accept.portfolioSummary(book.results),regime:rows.length>=66&&V12.validSample(rows.slice(-66),tf)?V12.features(rows,rows.length-1):null,m15:symbol==="XAUUSD"&&tf===300?V12.confirmedM15(rows,rows.length-1):null,book:book.results.map(x=>({symbol:x.symbol,provider:x.provider,tf:x.timeframe_seconds,state:x.state,riskReserve:.125,open:!!JSON.parse(x.account_json).position,equity:JSON.parse(x.account_json).equity}))},quality:researchQuality(rows,tf),providerComparison:compareProviders(rows,comparison.results,tf),gateway:gateway.results[0]??null,calendar:calendar.results,shadow:shadow.results,statistics:statisticalAudit(evidence.results.flatMap(t=>{try{const r=JSON.parse(t.result_json);return r.adaptive?.netR!==undefined?[r.adaptive.netR]:[]}catch{return[]}}),registry.results.length),leaderboard:v8Leaderboard(evidence.results),crossTimeframe:symbol==="XAUUSD"?compareTimeframes(tf===300?rows:cross.results,tf===900?rows:cross.results):null,analysis:marketAnalysis(rows,tf),asOf:Math.floor(Date.now()/1000),policy:V8,costModel:"V8_HYPOTHETICAL_0.10_ATR_STRESS_0.25_ATR_PLUS_SLIPPAGE",trading_enabled:false};
}

export function marketAnalysis(rows,tf){
  if(!rows.length)return {status:"NO_DATA",contiguous:0};
  let start=rows.length-1;
  while(start>0&&rows[start].epoch-rows[start-1].epoch===tf)start--;
  const bars=rows.slice(start);
  if(bars.length<21||!validWindow(bars,tf))return {status:"INSUFFICIENT_CONTIGUOUS_HISTORY",contiguous:bars.length};
  const i=bars.length-1,close=bars[i].close,ma8=avg(bars.slice(-8).map(x=>x.close)),ma21=avg(bars.slice(-21).map(x=>x.close));
  const prior=bars.slice(-21,-1);
  return {status:"MEASURED_CLOSED_BARS",contiguous:bars.length,close,ma8,ma21,atr14:atrAt(bars,i),support:Math.min(...prior.map(x=>x.low)),resistance:Math.max(...prior.map(x=>x.high)),regime:regimeAt(bars,i),alignment:ma8>ma21?"BULLISH":ma8<ma21?"BEARISH":"MIXED",families:FAMILIES.map(f=>({family:f,observation:signalAt(bars,i,f)?.side===1?"LONG_CONDITION":signalAt(bars,i,f)?.side===-1?"SHORT_CONDITION":"NO_CONDITION"}))};
}

const DASHBOARD = "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><title>Quorum AI | Research Cloud</title><style>\n:root{color-scheme:dark;--bg:#0b1220;--panel:#131f31;--border:#283a52;--muted:#a8b9cf;--teal:#55dfc4;--gold:#f4c77b;--red:#ff8d93}*{box-sizing:border-box}body{margin:0;color:#edf4ff;background:var(--bg);font:14px system-ui,sans-serif}button,select,input{font:inherit;color:inherit;background:#182a40;border:1px solid var(--border);border-radius:8px;padding:9px 12px}button{cursor:pointer}button:hover,button[aria-current=true]{border-color:var(--teal);color:var(--teal)}button:focus-visible,select:focus-visible,input:focus-visible,a:focus-visible{outline:2px solid var(--teal)}button:disabled{opacity:.5;cursor:default}a{color:var(--teal)}.shell{display:grid;grid-template-columns:226px minmax(0,1fr);min-height:100vh}aside{padding:26px 18px;border-right:1px solid var(--border);background:#0e1828}aside .brand{font-weight:850;font-size:24px;letter-spacing:.11em}.brand b{color:var(--teal)}small,.muted{color:var(--muted)}nav{display:grid;gap:8px;margin:34px 0}nav button{text-align:left;border-color:transparent;background:transparent;color:var(--muted)}nav button[aria-current=true]{background:#17343c;border-color:#2a5660}main{width:100%;max-width:1580px;margin:0 auto;padding:26px}header,.toolbar,.sectionhead{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}h1{font-size:clamp(25px,3vw,34px);margin:4px 0}h2{font-size:19px;margin:0 0 14px}h3{font-size:16px;margin:0 0 9px}.eyebrow{color:var(--teal);font-size:11px;letter-spacing:.13em;text-transform:uppercase}.chip{font-size:12px;color:var(--teal);border:1px solid #36535b;border-radius:30px;padding:7px 12px}.cards,.metrics{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin:20px 0}.market,.panel{background:var(--panel);border:1px solid var(--border);border-radius:14px;padding:18px;min-width:0}.market{text-align:left;width:100%}.market.selected{border-color:var(--teal)}.value{font-size:24px;font-weight:750;font-variant-numeric:tabular-nums;margin:7px 0;overflow-wrap:anywhere}.market small{display:block}.good{color:var(--teal)}.warn{color:var(--gold)}.bad{color:var(--red)}.grid{display:grid;grid-template-columns:minmax(0,2fr) minmax(0,1fr);gap:14px}.duo{display:grid;grid-template-columns:1fr 1fr;gap:14px}.stack{display:grid;gap:14px}.page[hidden]{display:none!important}.toolbar{margin:16px 0}.chart{min-height:200px;background:#0d1727;border:1px solid var(--border);border-radius:10px;overflow:hidden;position:relative}.chart svg{display:block;width:100%;height:auto;min-height:180px}.legend{display:flex;gap:14px;flex-wrap:wrap;margin:10px 0}.legend span{font-size:12px;color:var(--muted)}.dot{display:inline-block;width:8px;height:8px;border-radius:50%;background:var(--teal);margin-right:5px}.statusline{font-size:12px;margin:8px 0;overflow-wrap:anywhere}.tablewrap{overflow:auto}table{border-collapse:collapse;width:100%;font-size:13px;text-align:left}th,td{border-bottom:1px solid var(--border);padding:10px 9px;vertical-align:top;overflow-wrap:anywhere}th{color:var(--muted);font-size:11px;letter-spacing:.04em;white-space:nowrap}td.num{font-variant-numeric:tabular-nums;text-align:right}.row{display:flex;justify-content:space-between;gap:12px;border-bottom:1px solid var(--border);padding:10px 0}.row:last-child{border:0}.row strong{text-align:right;overflow-wrap:anywhere}.notice{padding:13px;border:1px solid #475236;background:#24291e;border-radius:10px;color:#f2d69c}.empty{padding:24px;text-align:center;color:var(--muted)}.range{width:140px;padding:0}.controls{display:flex;align-items:center;gap:10px;flex-wrap:wrap}footer{margin-top:22px;color:var(--muted);font-size:12px}.sectionhead{margin-bottom:16px}progress{width:100%;accent-color:var(--teal)}@media(max-width:1100px){.shell{grid-template-columns:180px minmax(0,1fr)}main{padding:20px}.cards,.metrics{grid-template-columns:repeat(2,minmax(0,1fr))}.grid{grid-template-columns:1fr}}@media(max-width:680px){.shell{display:block}aside{padding:14px}nav{display:flex;overflow:auto;margin:12px 0 0;white-space:nowrap}nav button{padding:8px}main{padding:14px}.duo{grid-template-columns:1fr}.panel,.market{padding:13px}.value{font-size:21px}th,td{padding:8px}}\n</style></head><body><div class=\"shell\"><aside><div class=\"brand\">QUORUM <b>AI</b></div><small>Autonomous market research</small><nav id=\"nav\" aria-label=\"Workspace\"></nav><a href=\"/dashboard\" style=\"display:block;margin:-14px 0 10px;padding:9px 12px;border:1px solid #2a5660;border-radius:8px;background:#17343c\">&larr; Home dashboard</a><a href=\"/advisory\" style=\"display:block;margin:-14px 0 24px;padding:9px 12px;border:1px solid #2a5660;border-radius:8px;background:#17343c\">Market advisory &rarr;</a><small>Private owner workspace<br>Research only · no real orders</small></aside><main><header><div><div class=\"eyebrow\">Independent cloud research</div><h1 id=\"heading\">Research overview</h1><div class=\"muted\" id=\"subheading\">Three instruments · source-separated market research</div></div><span class=\"chip\">REAL ORDERS DISABLED</span></header><div class=\"toolbar\"><div class=\"controls\"><label for=\"stream\">Research stream</label><select id=\"stream\"><option value=\"STEP_INDEX:300\">Step Index M5 · Deriv</option><option value=\"XAUUSD:300:BIQUOTE_AGGREGATE\">XAUUSD M5 · biquote</option><option value=\"XAUUSD:900:BIQUOTE_AGGREGATE\">XAUUSD M15 · biquote</option><option value=\"US30:300:BIQUOTE_AGGREGATE\">US30 M5 · biquote</option><option value=\"BTCUSD:300:BIQUOTE_AGGREGATE\">BTCUSD M5 · biquote</option></select></div><div class=\"controls\"><span id=\"sync\" class=\"muted\" role=\"status\">Connecting securely…</span><button id=\"refresh\">Refresh</button><a href=\"/cdn-cgi/access/logout\">Sign out</a></div></div><div id=\"error\" role=\"alert\" class=\"notice\" hidden></div><section class=\"cards\" id=\"marketCards\" aria-label=\"Market streams\"></section>\n<section id=\"page-overview\" class=\"page stack\"><div class=\"metrics\" id=\"overviewMetrics\"></div><div class=\"grid\"><article class=\"panel\"><div class=\"eyebrow\">Market workspace</div><h2>Closed candle chart</h2><div id=\"chartOverview\" class=\"chart\"></div><div id=\"ohlcOverview\" class=\"statusline muted\"></div><div class=\"legend\"><span><i class=\"dot\"></i>Up candle</span><span>Red · down candle</span><span>PHT · sequential stored bars</span></div></article><article class=\"panel\"><h2>Research readiness</h2><div id=\"readiness\"></div></article></div><article class=\"panel\"><h2>Stream health</h2><div id=\"overviewStreams\"></div></article></section>\n<section id=\"page-markets\" class=\"page stack\" hidden><article class=\"panel\"><div class=\"sectionhead\"><h2>Price action</h2><div class=\"controls\"><label for=\"bars\">Visible bars</label><select id=\"bars\"><option>30</option><option>60</option><option selected>120</option></select><label for=\"offset\">Scroll back</label><input id=\"offset\" class=\"range\" type=\"range\" min=\"0\" max=\"0\" value=\"0\"></div></div><div id=\"chartMarket\" class=\"chart\"></div><p id=\"ohlcMarket\" class=\"statusline muted\"></p><small>Hover or select a candle for OHLC. Time axis in Manila; gaps are not filled with invented candles.</small></article><article class=\"panel\"><h2>V12 historical coverage</h2><div id=\"v12Coverage\"></div><small>Observed calendar span is not proof of continuous coverage. Targets: 30, 90 and 365 days.</small></article><article class=\"panel\"><h2>V12 closed-bar regime intelligence</h2><div id=\"v12Regime\"></div><small>Same-source, completed M15 aggregation; no future candles used.</small></article><article class=\"panel\"><h2>Data quality · latest stored sample</h2><div id=\"quality\"></div><small>Gap counts include session closures; no exchange calendar is certified.</small></article><article class=\"panel\"><h2>Cross-timeframe data consistency · Gold</h2><div id=\"crossQuality\"></div><small>Comparison of available closed M15 bars with the three corresponding stored M5 bars; differences are diagnostic, not automatic revisions.</small></article><article class=\"panel\"><h2>Provider session calendar evidence</h2><div id=\"calendar\"></div><small>Provider observations only. Missing calendar does not imply a closure.</small></article><article class=\"panel\"><h2>Technical observations</h2><div id=\"analysis\"></div></article><article class=\"panel\"><h2>Latest closed candles</h2><div id=\"candlesTable\"></div></article></section>\n<section id=\"page-agents\" class=\"page stack\" hidden><article class=\"panel\"><h2>Cloud worker heartbeats</h2><div id=\"agents\"></div></article><article class=\"panel\"><h2>Deterministic research modules</h2><div id=\"modules\"></div><p class=\"muted\">These are logical modules inside the bounded Cloud Worker, not thirteen separate deployed AI agents.</p></article></section>\n<section id=\"page-strategy\" class=\"page stack\" hidden><article class=\"panel\"><h2>Real rules · Premium Fusion, Step Q, US30 Monday dip, US30 all day long</h2><div id=\"ruleState\"></div><div id=\"ruleSignals\"></div><div class=\"notice\">OBSERVATIONAL SIGNALS ONLY. Generated by fixed rules whatever the data quality; they are not data-qualified, not prospective paper tests, not discovery alerts and cannot become a champion. Signal generation is not evidence of profitability.</div><small>Your rules, ported and checked against the Python engine. Signals are research evidence, not trade instructions. The US30 Monday dip is the one rule with evidence (see the Home dashboard); treat every other signal as unproven. Both US30 rules sleep (OUT_OF_WINDOW) outside their entry window, and the Monday dip uses 25 daily closes seeded from MT5 history.</small></article><article class=\"panel\"><h2>Strategy family observations</h2><div id=\"families\"></div><small>Conditions are informational, not buy/sell instructions.</small></article><article class=\"panel\"><h2>Historical training and holdout</h2><div id=\"candidate\"></div></article><article class=\"panel\"><h2>Strategy registry · generated rule variants</h2><div id=\"registry\"></div><p class=\"muted\">Registered means generated and tested, not approved. Each rule ID is immutable.</p></article><article class=\"panel\"><h2>Research supervisor · resumable jobs</h2><div id=\"jobs\"></div></article><article class=\"panel\"><h2>Latest research candidates</h2><div id=\"variantTests\"></div></article><article class=\"panel\"><h2>Frozen research lineage</h2><div id=\"trialTable\"></div></article><article class=\"panel\"><h2>Discovery notifications</h2><div id=\"discoveries\"></div></article></section>\n<section id=\"page-learning\" class=\"page stack\" hidden><article class=\"panel\"><h2>Prospective learning evidence</h2><div id=\"learningSummary\"></div></article><article class=\"panel\"><h2>Statistical research audit</h2><div id=\"statistics\"></div><small>Descriptive uncertainty only; independence of returns is not established.</small></article><article class=\"panel\"><h2>V12 exploratory experiments</h2><div id=\"v12Jobs\"></div><small>Training only selects candidates. Separate holdout and future data required. No strategy is certified.</small><div id=\"v12Decision\"></div><div id=\"v12Review\"></div><div id=\"v12Curve\"></div></article><article class=\"panel\"><h2>Strategy evidence leaderboard</h2><div id=\"leaderboard\"></div><p class=\"muted\">Up to 100 recent completed V8 trials for the selected stream. Same strategy on both arms counted once per non-overlapping window. Review eligibility is a screening threshold, not certification or execution approval.</p></article><article class=\"panel\"><h2>Matched adaptive vs. static control</h2><div id=\"learningTable\"></div><p class=\"muted\">A single comparison cannot establish a learning edge. Rejected and insufficient-evidence windows are retained. No automatic strategy promotion.</p></article></section>\n<section id=\"page-portfolio\" class=\"page stack\" hidden><article class=\"panel\"><h2>Independent virtual accounts</h2><div class=\"notice\">Normalized hypothetical units, not actual USD, broker lots or live positions. Each trial/arm starts at 100. No combined portfolio return.</div><div id=\"accounts\"></div></article><article class=\"panel\"><h2>Source-aware risk reservation book</h2><div id=\"v12Portfolio\"></div><div id=\"v12Book\"></div><small>Maximum four market/timeframe slots, one source per slot, 0.125 modeled initial loss each. Gap-suspended accounts retain their slot. Price gaps may exceed reserve.</small></article><article class=\"panel\"><h2>Persistent shadow accounts · partial exits</h2><div id=\"shadow\"></div><small>Separate experiment, 25 normalized units per market/timeframe slot. Sources compete for the same slot; V12 experiments remain independent simulations. Gap suspensions retain the last known position without inventing an exit.</small></article><article class=\"panel\"><h2>Latest simulated trade evidence</h2><div id=\"paperTable\"></div></article></section>\n<section id=\"page-risk\" class=\"page stack\" hidden><article class=\"panel\"><h2>Research-only risk controls</h2><div id=\"risk\"></div></article><article class=\"panel\"><h2>Evidence limitations</h2><p>V8 base costs are 0.10 ATR per round trip; stress costs 0.25 ATR plus adverse entry/exit slippage. Stop-first OHLC simulation with multi-bar positions. Legacy trials retain one-bar rules. Costs are not broker verified. Market gaps reject forward windows. No real execution, credential intake or account connection.</p><p>Loss and drawdown gates apply to normalized accounts; they are not guarantees against real market loss.</p></article></section>\n<section id=\"page-health\" class=\"page stack\" hidden><article class=\"panel\"><h2>Cloud infrastructure</h2><div id=\"health\"></div></article><article class=\"panel\"><h2>Deriv fallback connection</h2><div id=\"gateway\"></div><small>Step Index candles come from the GitHub collector. This is only the Worker's own fallback connection to Deriv, so an open circuit or HTTP 429 here is expected and does not stop data collection.</small></article><article class=\"panel\"><h2>cTrader Open API · view-only demo</h2><div id=\"ctrader\"></div><div class=\"controls\" style=\"margin-top:12px\"><button id=\"ctConnect\" disabled>Connect cTrader</button></div><small>Opens Spotware&#39;s consent page for view-only access to one Deriv demo account. No trading permission, no live account; collection status above is read from the live collector; trading is always disabled.</small></article><article class=\"panel\"><h2>Collector diagnostics</h2><div id=\"healthStreams\"></div></article><article class=\"panel\"><h2>Recent system events</h2><div id=\"events\"></div></article></section>\n<footer>Quorum AI · Private research workspace · All figures derived from stored closed candles and research evidence · No real orders</footer></main></div><script>\n'use strict';\nconst $=id=>document.getElementById(id),text=(id,v)=>$(id).textContent=v;\nconst PAGES=[['overview','Overview'],['markets','Market Data'],['agents','Research Agents'],['strategy','Strategy Lab'],['learning','Learning Evidence'],['portfolio','Virtual Portfolio'],['risk','Risk & Safety'],['health','System Health']];\nconst FOCUS=[['STEP_INDEX',300,'Step Index','DERIV_PUBLIC'],['XAUUSD',300,'XAUUSD','BIQUOTE_AGGREGATE'],['XAUUSD',900,'XAUUSD','BIQUOTE_AGGREGATE'],['US30',300,'US30','BIQUOTE_AGGREGATE'],['BTCUSD',300,'BTCUSD','BIQUOTE_AGGREGATE']];const sourceKey=(s,t,p)=>s+':'+t+(p&&p!=='DERIV_PUBLIC'?':'+p:'');const providerLabel=p=>p==='BIQUOTE_AGGREGATE'?'BIQUOTE · AGGREGATED':p==='DERIV_CTRADER_DEMO'?'DERIV · cTRADER DEMO':'DERIV';\nlet data=null,health=null,page='overview',generation=0,busy=false;\nconst fmt=(v,n=2)=>typeof v==='number'&&Number.isFinite(v)?v.toLocaleString('en-US',{minimumFractionDigits:n,maximumFractionDigits:n}):'—';\nconst when=e=>Number.isFinite(e)&&e>0?new Date(e*1000).toLocaleString('en-PH',{timeZone:'Asia/Manila',month:'short',day:'numeric',hour:'2-digit',minute:'2-digit',hour12:false}):'—';\nconst time=e=>new Date(e*1000).toLocaleTimeString('en-PH',{timeZone:'Asia/Manila',hour:'2-digit',minute:'2-digit',hour12:false});\nconst status=s=>s==='ONLINE'||s==='CONNECTED'?'good':!s?'muted':'warn';\nconst clean=s=>String(s??'—').replaceAll('_',' ');\nfunction node(tag,value,cls){const el=document.createElement(tag);if(value!==undefined)el.textContent=value;if(cls)el.className=cls;return el}\nfunction empty(id,message){$(id).replaceChildren(node('div',message,'empty'))}\nfunction table(id,cols,rows,emptyMessage='No evidence recorded yet.'){if(!rows.length){empty(id,emptyMessage);return;}const wrap=node('div',undefined,'tablewrap'),t=node('table'),thead=node('thead'),head=node('tr');cols.forEach(c=>head.append(node('th',c)));thead.append(head);t.append(thead);const body=node('tbody');rows.forEach(row=>{const tr=node('tr');row.forEach(v=>tr.append(node('td',v??'—')));body.append(tr)});t.append(body);wrap.append(t);$(id).replaceChildren(wrap)}\nfunction pairs(id,items){const wrap=node('div');items.forEach(([k,v])=>{const r=node('div',undefined,'row');r.append(node('span',k,'muted'),node('strong',v));wrap.append(r)});$(id).replaceChildren(wrap)}\nfunction metric(label,value,detail){const p=node('article',undefined,'panel');p.append(node('small',label),node('div',value,'value'),node('small',detail||''));return p}\nfunction selectStream(key){$('stream').value=key;$('offset').value=0;load()}\nfunction showPage(p){if(!PAGES.some(x=>x[0]===p))p='overview';page=p;PAGES.forEach(([id,title])=>{$('page-'+id).hidden=id!==p;const b=$('nav-'+id);b.setAttribute('aria-current',String(id===p));if(id===p)text('heading',title==='Overview'?'Research overview':title)});if(location.hash!=='#'+p)history.replaceState(null,'','#'+p);if(data)renderCharts()}\nPAGES.forEach(([id,label])=>{const b=node('button',label);b.id='nav-'+id;b.addEventListener('click',()=>showPage(id));$('nav').append(b)});\nfunction cards(){const wrap=$('marketCards');wrap.replaceChildren();FOCUS.forEach(([symbol,tf,label,provider])=>{const x=data?.streams.find(s=>s.symbol===symbol&&s.timeframe_seconds===tf&&s.provider===provider),key=sourceKey(symbol,tf,provider),b=node('button',undefined,'market'+($('stream').value===key?' selected':''));b.append(node('small',providerLabel(provider)+' · M'+tf/60),node('h3',label),node('div',fmt(x?.last_close),'value'));const change=Number.isFinite(x?.last_close)&&Number.isFinite(x?.previous_close)&&x.previous_close>0?(x.last_close/x.previous_close-1)*100:null;b.append(node('small',change===null?'No price change available':(change>=0?'+':'')+fmt(change,3)+'% vs prior stored bar',change===null?'muted':change>=0?'good':'bad'),node('small',clean(x?.status||'AWAITING DATA'),status(x?.status)),node('small',when(x?.last_candle_epoch)+' PHT · ~'+(x?.candle_count??'—')+' bars (span)'));b.addEventListener('click',()=>selectStream(key));wrap.append(b)})}\nfunction chart(id,ohlc,rows,limit,offset){const host=$(id);host.replaceChildren();const end=Math.max(0,rows.length-offset),slice=rows.slice(Math.max(0,end-limit),end);if(!slice.length){host.append(node('div','No stored closed candles for this stream.','empty'));text(ohlc,'');return}\nconst ns='http://www.w3.org/2000/svg',make=(tag,attrs,label)=>{const el=document.createElementNS(ns,tag);Object.entries(attrs).forEach(([k,v])=>el.setAttribute(k,v));if(label!==undefined)el.textContent=label;return el},svg=make('svg',{viewBox:'0 0 850 340',role:'img','aria-label':'Stored closed OHLC candles, with Manila time and price axes'});const lo0=Math.min(...slice.map(r=>r.low)),hi0=Math.max(...slice.map(r=>r.high)),pad=Math.max((hi0-lo0)*.08,Math.abs(hi0)*.00001),lo=lo0-pad,hi=hi0+pad,L=14,R=765,T=16,B=300,w=(R-L)/slice.length,y=v=>T+(B-T)*(hi-v)/(hi-lo);\nfor(let j=0;j<=5;j++){const yy=T+(B-T)*j/5;svg.append(make('line',{x1:L,y1:yy,x2:R,y2:yy,stroke:'#293950'}),make('text',{x:R+8,y:yy+4,fill:'#a8b9cf','font-size':11},fmt(hi-(hi-lo)*j/5)))}\nconst tf=Number($('stream').value.split(':')[1]);slice.forEach((r,i)=>{const x=L+w*(i+.5),color=r.close>=r.open?'#55dfc4':'#ff8d93';if(i&&r.epoch-slice[i-1].epoch!==tf)svg.append(make('line',{x1:x-w/2,x2:x-w/2,y1:T,y2:B,stroke:'#f4c77b','stroke-dasharray':'3 4'}));svg.append(make('line',{x1:x,x2:x,y1:y(r.high),y2:y(r.low),stroke:color}),make('rect',{x:x-Math.max(1,w*.3),y:Math.min(y(r.open),y(r.close)),width:Math.max(1,w*.6),height:Math.max(1,Math.abs(y(r.open)-y(r.close))),fill:color}));if(i===0||i===slice.length-1||i%Math.max(1,Math.ceil(slice.length/5))===0){svg.append(make('text',{x:x,y:B+20,fill:'#a8b9cf','font-size':10,'text-anchor':i===0?'start':i===slice.length-1?'end':'middle'},time(r.epoch)))}});\nconst cross=make('line',{y1:T,y2:B,stroke:'#d6e1ee','stroke-dasharray':'3 3',visibility:'hidden'});svg.append(cross);const show=r=>text(ohlc,when(r.epoch)+' PHT  ·  O '+fmt(r.open)+'  H '+fmt(r.high)+'  L '+fmt(r.low)+'  C '+fmt(r.close));show(slice.at(-1));function pointer(ev){const rect=svg.getBoundingClientRect(),px=(ev.clientX-rect.left)/rect.width*850,i=Math.max(0,Math.min(slice.length-1,Math.floor((px-L)/w))),x=L+w*(i+.5);cross.setAttribute('x1',x);cross.setAttribute('x2',x);cross.setAttribute('visibility','visible');show(slice[i])}svg.addEventListener('pointermove',pointer);svg.addEventListener('pointerdown',pointer);svg.addEventListener('pointerleave',()=>{cross.setAttribute('visibility','hidden');show(slice.at(-1))});host.append(svg)}\nfunction renderCharts(){if(!data)return;const rows=data.candles,limit=Number($('bars').value);$('offset').max=Math.max(0,rows.length-limit);const offset=Math.min(Number($('offset').value),Number($('offset').max));$('offset').value=offset;if(page==='overview')chart('chartOverview','ohlcOverview',rows,60,0);if(page==='markets')chart('chartMarket','ohlcMarket',rows,limit,offset)}\nfunction parsed(raw){try{return raw?JSON.parse(raw):null}catch{return null}}\nfunction renderRules(){const r=data.rules||{};if(!r.available){empty('ruleState','Real-rule tables are not installed yet. Apply rules-schema.sql.');empty('ruleSignals','');return}table('ruleState',['Stream','Rule','Bars','Gaps','Status','Last candle PHT','Last signal PHT'],(r.state||[]).map(x=>[x.symbol+' M'+x.timeframe_seconds/60+' · '+providerLabel(x.provider),x.rule,String(x.bars),String(x.gap_count),clean(x.status),when(x.last_epoch),when(x.last_signal_epoch)]),'Not evaluated yet.');table('ruleSignals',['Candle PHT','Stream','Side','Rule','Entry','Stop','First target','Share','Timed exit PHT'],(r.signals||[]).map(x=>[when(x.epoch),x.symbol+' M'+x.timeframe_seconds/60+' · '+providerLabel(x.provider),x.side>0?'BUY':'SELL',clean(x.rule),fmt(x.entry),fmt(x.stop),x.tp1>0?fmt(x.tp1):'—',x.tp1_share>0?fmt(x.tp1_share*100,0)+'%':'—',x.exit_epoch?when(x.exit_epoch):'—']),'No signal recorded yet.')}\nfunction render(){cards();renderRules();ctPaint();const streams=data.streams,workers=data.workers,trials=data.trials,complete=trials.filter(t=>t.state==='COMPLETED'),frozen=trials.filter(t=>t.state==='FROZEN'),now=data.asOf;const sr=streams.map(s=>[s.symbol+' M'+s.timeframe_seconds/60+' · '+providerLabel(s.provider),clean(s.status),'~'+String(s.candle_count??0),when(s.last_success_at),String(s.failure_count??0)]);for(const id of ['overviewStreams','healthStreams'])table(id,['Stream','Collector','Bars','Last success PHT','Failures'],sr);const selected=streams.find(x=>sourceKey(x.symbol,x.timeframe_seconds,x.provider)===$('stream').value);$('overviewMetrics').replaceChildren(metric('Candle span (approx.)',String(streams.reduce((n,x)=>n+(x.candle_count||0),0)),'All configured streams'),metric('Online streams',streams.filter(x=>x.status==='ONLINE').length+'/'+streams.length,'Latest attempts'),metric('Selected frozen trials',String(frozen.length),'Prospective windows'),metric('Selected completed trials',String(complete.length),'Not a profitability claim'));pairs('readiness',[['Selected source',providerLabel(data.provider)],['Selected collector',clean(selected?.status)],['Latest close',fmt(selected?.last_close)],['Contiguous history',String(data.analysis?.contiguous??0)+' bars'],['Research',clean(workers.find(w=>w.worker_id==='research:'+$('stream').value.split(':')[0]+':'+(data.provider||'DERIV_PUBLIC')+':'+$('stream').value.split(':')[1])?.status)],['Execution','DISABLED']]);const a=data.analysis||{};const v12=data.v12||{},cv=v12.coverage||{},rg=v12.regime||{},ctx=v12.m15,v12Latest=v12.jobs?.[0],vd=v12Latest?.decision_json?parsed(v12Latest.decision_json):null;pairs('v12Coverage',[['Stored source candles',String(cv.n??0)],['Observed span days',fmt(cv.observedSpanDays)],['Earliest stored PHT',when(cv.first)],['Latest stored PHT',when(cv.last)],['History checkpoint',clean(v12.history?.status)],...((cv.targets||[]).map(t=>[t.days+' days span',t.spanReached?'SPAN REACHED · coverage unverified':'NOT REACHED']))]);pairs('v12Regime',[['Regime',clean(rg.regime)],['Volatility',clean(rg.volatility)],['EMA20 / EMA50',fmt(rg.ema20)+' / '+fmt(rg.ema50)],['Hull 21',fmt(rg.hma)],['RSI14 (simple)',fmt(rg.rsi)],['MACD histogram (bounded)',fmt(rg.hist,4)],['Confirmed M15 direction',ctx?ctx.direction===1?'UP':ctx.direction===-1?'DOWN':'FLAT':'Unavailable'],['M15 close PHT',when(ctx?.end)]]);table('v12Jobs',['Cutoff PHT','State','Scored hypotheses','Phase','Forward start PHT'],(v12.jobs||[]).map(j=>[when(j.cutoff),clean(j.state),String(j.progress),String(j.phase),when(j.forward_start)]),'Waiting for 210 contiguous closed bars.');pairs('v12Decision',[['Latest candidate',vd?.variant?.id??'—'],['Historical qualification',vd?.qualified===true?'Qualified for research only':vd?.qualified===false?'Rejected':'Pending'],['Holdout net R',fmt(vd?.holdBase?.netR)],['Stressed holdout net R',fmt(vd?.holdStress?.netR)],['Prospective net R',fmt(vd?.forwardBase?.netR)],['Prospective stress net R',fmt(vd?.forwardStress?.netR)],['Block-resample status',clean(vd?.bootstrap?.status)],['Exploratory mean R interval',fmt(vd?.bootstrap?.lower)+' / '+fmt(vd?.bootstrap?.upper)]]);table('v12Curve',['Closed trade PHT','Normalized equity'],(vd?.equityCurve||[]).map(p=>[when(p.epoch),fmt(p.equity)]),'No V12 prospective closed-trade equity evidence.');pairs('v12Portfolio',[['Realized normalized equity',fmt(v12.portfolio?.realizedEquity)],['Mark-to-market (unavailable if suspended)',fmt(v12.portfolio?.markToMarket)],['Reserved modeled initial loss',fmt(v12.portfolio?.reserved,3)],['Open virtual positions',String(v12.portfolio?.open??0)]]);table('v12Review',['Strategy','Windows','Trades','Review status'],(v12.review||[]).map(x=>[x.id,String(x.windows),String(x.trades),clean(x.status)]),'No completed prospective V12 evidence.');table('v12Book',['Market','Source','State','Open position','Reserve','Equity'],(v12.book||[]).map(x=>[x.symbol+' M'+x.tf/60,providerLabel(x.provider),clean(x.state),x.open?'YES':'NO',fmt(x.riskReserve,3),fmt(x.equity)]),'No active shared-book slot; reserved risk 0.');const gw=data.gateway;pairs('gateway',[['Provider',providerLabel(data.provider)],['Neutral HTTPS control',clean(workers.find(w=>w.worker_id==='cloud-egress-control')?.status)],['Control observed PHT',when(workers.find(w=>w.worker_id==='cloud-egress-control')?.heartbeat_at)],['Circuit',clean(gw?.status)],['Last result',clean(gw?.reason)],['Consecutive provider failures',String(gw?.failures??0)],['Next permitted probe PHT',when(gw?.next_probe_at)],['Updated PHT',when(gw?.updated_at)]]);const q=data.quality||{};const st=data.statistics||{};pairs('statistics',[['Status',clean(st.status)],['Completed windows',String(st.n??0)],['Registered variants in sample',String(st.tested??0)],['Mean net R',fmt(st.mean)],['Descriptive standard error',fmt(st.descriptiveSE)],['Adjusted positive-window lower bound (conditional)',fmt(st.adjustedSignLower)]]);table('calendar',['UTC date','Provider opening times','Provider closing times','Observed PHT'],(data.calendar||[]).map(x=>{const p=parsed(x.evidence_json);return [x.utc_date,(p?.opens||[]).join(', '),(p?.closes||[]).join(', '),when(x.observed_at)]}),'No verified provider schedule received.');table('shadow',['Account','State','Equity units','Closed positions','Open position','Next bar PHT'],(data.shadow||[]).map(x=>{const a=parsed(x.account_json);return [x.id,clean(x.state),fmt(a?.equity),String(a?.closed??0),a?.position?'OPEN · '+fmt(a.position.remaining,4):'NONE',when(x.next_epoch)]}),'Awaiting a genuinely future qualifying V8 trial.');const cross=data.crossTimeframe;table('crossQuality',['Comparable M15','Differences','Missing M5 coverage','Status'],cross?[[String(cross.matched),String(cross.mismatch),String(cross.unmatched),clean(cross.status)]]:[],'Available for XAUUSD only.');table('leaderboard',['Versioned strategy','Windows','Trades','Positive windows','Net R','Stress R','Max stress DD','Research status'],(data.leaderboard||[]).map(x=>[x.id,String(x.windows),String(x.trades),String(x.positiveWindows),fmt(x.netR),fmt(x.stressNetR),fmt(x.maxStressDrawdown*100)+'%',clean(x.status)]),'No completed V8 evidence yet.');pairs('quality',[['Sample bars',String(q.bars??0)],['Contiguous suffix',String(q.contiguous??0)],['Observed gaps',String(q.gaps??0)],['Missing grid intervals (includes sessions)',String(q.missing??0)]]);table('jobs',['Cutoff PHT','State','Tested / total','Updated PHT'],(data.jobs||[]).map(j=>[when(j.cutoff),clean(j.state),(parsed(j.scores_json)||[]).length+' / '+(parsed(j.variants_json)||[]).length,when(j.updated_at)]),'Waiting for 136 contiguous bars.');pairs('analysis',[['Evidence',clean(a.status)],['Contiguous bars',String(a.contiguous??0)],['SMA 8 / 21',fmt(a.ma8)+' / '+fmt(a.ma21)],['ATR 14',fmt(a.atr14)],['20-bar support / resistance',fmt(a.support)+' / '+fmt(a.resistance)],['Alignment',clean(a.alignment)],['Market regime',clean(a.regime)]]);table('candlesTable',['Closed bar PHT','Open','High','Low','Close'],data.candles.slice(-15).reverse().map(r=>[when(r.epoch),fmt(r.open),fmt(r.high),fmt(r.low),fmt(r.close)]));table('agents',['Worker','Status','Heartbeat PHT','Age'],workers.map(w=>[w.worker_id,clean(w.status),when(w.heartbeat_at),w.heartbeat_at?Math.max(0,now-w.heartbeat_at)+' s':'—']));pairs('modules',[['Market collector','Deriv public closed-bar ingestion'],['Quality gate','Aligned timestamps, OHLC and contiguous windows'],['Strategy analyst','Trend / breakout / reversion'],['Research lab','Training + historical holdout'],['Forward evaluator','Frozen later-window evaluation'],['Risk simulator','Cost-adjusted normalized accounts'],['Adaptive prioritization','Completed prior evidence only']]);table('families',['Family','Current measured condition'],(a.families||[]).map(f=>[f.family,clean(f.observation)]),'Waiting for contiguous data.');const latest=trials[0],plan=parsed(latest?.plan_json);table('registry',['Strategy ID','Family','Fast / slow','Lookback','Threshold ATR','Stop ATR / target R','Regime','Registered PHT'],(data.registry||[]).map(x=>{const v=parsed(x.definition_json);return [x.strategy_id,v?.family,fmt(v?.fast,0)+' / '+fmt(v?.slow,0),fmt(v?.lookback,0),fmt(v?.threshold),fmt(v?.stop)+' / '+fmt(v?.target),v?.regime,when(x.created_at)]}),'No variants registered yet.');table('variantTests',['Variant','Training trades','Training net R','Drawdown','Halted'],(plan?.tested||[]).map(x=>[x.variant.id,String(x.training.closed),fmt(x.training.netR),fmt(x.training.drawdown*100)+'%',x.training.halt?'YES':'NO']),'No discovery-v2 cohort yet.');table('discoveries',['Time PHT','Event','Evidence'],(data.discoveries||[]).map(x=>[when(x.created_at),clean(x.event_type),x.message]),'No discovery events yet.');const arms=['adaptive','control'].map(k=>[k,plan?.[k]]);table('candidate',['Arm','Family','Train trades','Train net R','Holdout trades','Holdout net R'],arms.map(([k,v])=>[k,v?.variant?.id||v?.family||'No qualifying candidate',fmt(v?.training?.closed,0),fmt(v?.training?.netR),fmt(v?.holdout?.closed,0),fmt(v?.holdout?.netR)]));table('trialTable',['Frozen PHT','Forward start PHT','State','Adaptive','Static control'],trials.map(t=>{const p=parsed(t.plan_json);return [when(t.created_at),when(t.forward_start),clean(t.state),p?.adaptive?.variant?.id||p?.adaptive?.family||'None',p?.control?.variant?.id||p?.control?.family||'None']}));const trial=frozen[0];const forwardBars=parsed(trial?.plan_json)?.forwardBars||24;const progress=trial?Math.min(forwardBars,data.candles.filter(b=>b.epoch>=trial.forward_start).length):0;pairs('learningSummary',[['Frozen trials',String(frozen.length)],['Completed trials',String(complete.length)],['Historical rejections',String(trials.filter(t=>t.state==='HISTORICAL_REJECTED').length)],['Rejected gaps',String(trials.filter(t=>t.state==='GAP_REJECTED').length)],['Latest frozen window',trial?progress+' / '+forwardBars+' later stored bars (continuity checked at evaluation)':'No active window'],['Learning edge','Not established']]);table('learningTable',['Completed PHT','Outcome','Adaptive net R','Control net R','Adaptive DD','Control DD'],complete.map(t=>{const r=parsed(t.result_json);return [when(t.completed_at),clean(r?.outcome),fmt(r?.adaptive?.netR),fmt(r?.control?.netR),r?.adaptive?fmt(r.adaptive.drawdown*100)+'%':'—',r?.control?fmt(r.control.drawdown*100)+'%':'—']}));const acc=complete.flatMap(t=>{const r=parsed(t.result_json);return ['adaptive','control'].filter(k=>r?.[k]).map(k=>[when(t.completed_at),k,r[k].family,fmt(r[k].equity),fmt(r[k].returnPct)+'%',fmt(r[k].drawdown*100)+'%',String(r[k].closed),r[k].halt?'HALTED':'WINDOW ENDED'])});table('accounts',['Completed PHT','Arm','Family','Equity units','Return','Drawdown','Trades','State'],acc,'No completed virtual accounts with simulated trades yet.');table('paperTable',['Bar PHT','Arm','Direction','Entry','Exit','Net R','Equity units','Exit reason'],data.paper.map(p=>{const t=parsed(p.evidence_json);return [when(p.epoch),p.arm,t?.side===1?'LONG':t?.side===-1?'SHORT':'—',fmt(t?.entry),fmt(t?.exit),fmt(t?.netR),fmt(t?.equity),clean(t?.reason)]}),'No prospective simulated trades recorded.');pairs('risk',[['Real orders','DISABLED'],['Automatic promotion','DISABLED'],['Risk budget','1% per simulated trade'],['Daily loss gate','3% (UTC day)'],['Drawdown halt','10%'],['Loss streak halt','4'],['Round trip cost','0.10 ATR (hypothetical)'],['Model','V8 multi-bar; legacy one-bar cohorts preserved']]);pairs('health',[['Worker',health?.worker_status||'UNVERIFIED'],['Database',health?.database_status||'UNVERIFIED'],['Application version',health?.version||'—'],['Authenticated snapshot',when(data.asOf)+' PHT'],['Collector heartbeat',when(workers.find(w=>w.worker_id==='cloud-market-collector')?.heartbeat_at)+' PHT'],['Research policy',data.policy],['Continuous learning','Evidence collection, not proven improvement']]);table('events',['Time PHT','Component','Severity','Event','Details'],data.events.map(e=>[when(e.created_at),e.component,e.severity,clean(e.event_type),e.message]));renderCharts()}\nfunction clearPrivate(message){data=null;health=null;cards();for(const id of ['overviewMetrics','readiness','overviewStreams','analysis','candlesTable','agents','modules','families','candidate','registry','variantTests','discoveries','jobs','quality','leaderboard','crossQuality','calendar','statistics','shadow','gateway','v12Coverage','v12Regime','v12Jobs','v12Decision','v12Curve','v12Book','v12Portfolio','v12Review','trialTable','learningSummary','learningTable','accounts','paperTable','risk','health','healthStreams','events','chartOverview','chartMarket','ohlcOverview','ohlcMarket'])empty(id,message)}\nasync function load(){const g=++generation,stream=$('stream').value;busy=true;$('refresh').disabled=true;text('sync','Refreshing…');try{const [symbol,tf,provider='DERIV_PUBLIC']=stream.split(':');const [r,h]=await Promise.all([fetch('/api/research?symbol='+encodeURIComponent(symbol)+'&tf='+tf+'&provider='+encodeURIComponent(provider),{cache:'no-store'}),fetch('/api/health',{cache:'no-store'})]);if(g!==generation)return;if(!r.ok){clearPrivate(r.status===403?'Owner login required.':'Research unavailable.');throw Error(r.status===403?'Owner authentication required. Sign out and sign in again.':'Research API unavailable ('+r.status+').')}const next=await r.json(),nextHealth=await h.json();if(g!==generation)return;data=next;health=nextHealth;$('error').hidden=true;text('sync','Owner verified · '+when(data.asOf)+' PHT');render()}catch(e){if(g!==generation)return;clearPrivate('Snapshot unavailable.');text('sync','Not verified');text('error',e.message||'Unable to load data');$('error').hidden=false}finally{if(g===generation){busy=false;$('refresh').disabled=false}}}\nconst CT_OK='https://id.ctrader.com/my/settings/openapi/grantingaccess/',CT_LABEL={AWAITING_OWNER_CONSENT:'Ready to connect',VIEW_ONLY_DEMO_VERIFIED:'Connected · view-only demo verified',REAUTHORIZATION_REQUIRED:'Reauthorization required',AUTHORIZATION_IN_PROGRESS:'Authorization in progress',AWAITING_APPROVAL_AND_SECURE_CONFIGURATION:'Disabled · awaiting secure configuration'};\nlet ctS=null;function ctPaint(){if(ctS===null)return;const dd=typeof data==='undefined'?null:data,row=dd&&dd.streams?dd.streams.find(x=>x.provider==='DERIV_CTRADER_DEMO'):null;const coll=!dd?'Checking…':row?'ENABLED · '+clean(row.status):'NOT ENABLED (no enabled native stream)';pairs('ctrader',[['Status',CT_LABEL[ctS]||clean(ctS)],['Scope','VIEW ONLY · DEMO ONLY'],['Native collection',coll],['Last native candle',row?when(row.last_candle_epoch)+' PHT':'—'],['Trading','DISABLED']])}\nasync function ctLoad(){try{const r=await fetch('/api/ctrader/status',{cache:'no-store'});const j=r.ok?await r.json():null;const s=j&&j.status?j.status:'UNAVAILABLE';ctS=s;ctPaint();$('ctConnect').disabled=!['AWAITING_OWNER_CONSENT','REAUTHORIZATION_REQUIRED'].includes(s)}catch{empty('ctrader','cTrader status unavailable.');$('ctConnect').disabled=true}}\nasync function ctConnect(){const b=$('ctConnect');b.disabled=true;try{const r=await fetch('/api/ctrader/start',{method:'POST',cache:'no-store',redirect:'error',headers:{'X-Quorum-CT-Start':'1'}});const j=r.ok?await r.json():null;if(!j||typeof j.consent_url!=='string'||!j.consent_url.startsWith(CT_OK))throw Error('cTrader authorization could not be started.');window.location.assign(j.consent_url)}catch(e){text('error',e.message||'cTrader authorization could not be started.');$('error').hidden=false;b.disabled=false}}\n$('ctConnect').addEventListener('click',ctConnect);$('refresh').addEventListener('click',ctLoad);ctLoad();\n$('stream').addEventListener('change',()=>{$('offset').value=0;load()});$('refresh').addEventListener('click',load);$('bars').addEventListener('change',()=>{$('offset').value=0;renderCharts()});$('offset').addEventListener('input',renderCharts);window.addEventListener('hashchange',()=>showPage(location.hash.slice(1)));showPage(location.hash.slice(1));cards();load();setInterval(()=>{if(!document.hidden&&!busy)load()},60000);\n</script></body></html>";
