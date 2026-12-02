// Step Index Q v2 for the cloud worker: a line-by-line port of the Python engine's StepQ (quorum/agents/ported.py).
// Parity with Python is enforced by stepq.test.mjs against fixtures written by the engine.
// Advisory research only. Nothing here places an order.
import {RMA,EMA,RSI,DMI,trueRange,Resampler} from "./rules.mjs";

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

export const STEPQ_DEFAULTS = Object.freeze({pressMin:15,pullbackAtr:0.55,maxExtAtr:0.75,roomR:1.25,adxMin:18,spanAtr:1.8,slopeMajor:0.025,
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
export function stepQSignals(candles, over={}) {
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
export function stepQPlan(candles, signals, k, over={}) {
  const p={...STEPQ_DEFAULTS,...over},s=signals[k];if(!s)return null;
  const f=signals.feat,atr=f.atr[k],entry=candles[k].close,side=s.side;
  const edge=side>0?f.structLo[k]-p.structBuf*atr:f.structHi[k]+p.structBuf*atr;
  let dist=side*(entry-edge);
  if(!(p.minStructAtr*atr<=dist&&dist<=p.maxStructAtr*atr))dist=pyMax(p.stopAtrFallback*atr,SQ_TINY);
  return {side,source:s.source,entry,stop:entry-side*dist,tp1:entry+side*p.tp1R*dist,tp1Share:p.tp1Share,trail:p.trailAtr*atr,
          trailAtrLen:14,trailMult:p.trailAtr,breakevenAfterTp1:true,atr,ts:candles[k].ts};
}
