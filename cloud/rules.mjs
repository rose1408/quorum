// Quorum real rules for the cloud worker: a line-by-line port of the Python engine's XAUUSD Premium Fusion
// (quorum/agents/ported.py). Parity with Python is enforced by rules.test.mjs against fixtures written by the engine.
// Advisory research only. Nothing here places an order.
const NAN = NaN;
const isNaN_ = x => x !== x;
export class RMA { constructor(n){this.n=n;this.alpha=1/n;this.count=0;this.total=0;this.value=NAN;}
  update(x){ if(isNaN_(x))return this.value;
    if(this.count<this.n){this.count++;this.total+=x;if(this.count===this.n)this.value=this.total/this.n;return this.value;}
    this.value=this.alpha*x+(1-this.alpha)*this.value;return this.value;} }
export class EMA { constructor(n){this.alpha=2/(n+1);this.value=NAN;}
  update(x){this.value=isNaN_(this.value)?x:this.alpha*x+(1-this.alpha)*this.value;return this.value;} }
export class SMA { constructor(n){this.n=n;this.buf=[];this.total=0;}
  update(x){this.buf.push(x);this.total+=x;if(this.buf.length>this.n)this.total-=this.buf.shift();return this.buf.length===this.n?this.total/this.n:NAN;} }
export class RSI { constructor(n){this.up=new RMA(n);this.down=new RMA(n);this.prev=NAN;}
  update(x){ if(isNaN_(this.prev)){this.prev=x;return NAN;}
    const ch=x-this.prev;this.prev=x;
    const u=this.up.update(Math.max(ch,0)),d=this.down.update(Math.max(-ch,0));
    if(isNaN_(u)||isNaN_(d))return NAN; if(d===0)return 100; if(u===0)return 0;
    return 100-100/(1+u/d);} }
export class DMI { constructor(n=14){this.tr=new RMA(n);this.plus=new RMA(n);this.minus=new RMA(n);this.adxRma=new RMA(n);this.prev=null;this.diPlus=NAN;this.diMinus=NAN;this.adx=NAN;}
  update(c,tr){ if(this.prev===null){this.prev=c;return;}
    const up=c.high-this.prev.high,down=this.prev.low-c.low;this.prev=c;
    const plus=(up>down&&up>0)?up:0,minus=(down>up&&down>0)?down:0;
    const t=this.tr.update(tr),p=this.plus.update(plus),m=this.minus.update(minus);
    if(isNaN_(t)||isNaN_(p)||isNaN_(m)||t===0)return;
    this.diPlus=100*p/t;this.diMinus=100*m/t;const total=this.diPlus+this.diMinus;
    this.adx=this.adxRma.update(100*Math.abs(this.diPlus-this.diMinus)/(total!==0?total:1));} }
export function trueRange(c,prev){return prev?Math.max(c.high-c.low,Math.abs(c.high-prev.close),Math.abs(c.low-prev.close)):c.high-c.low;}
export class Resampler { constructor(bucket){this.bucket=bucket;this.cur=null;}
  push(c){const b=Math.floor(c.ts/this.bucket);let done=null;
    if(this.cur===null||b!==this.cur[0]){if(this.cur!==null)done=[this.cur[1],this.cur[2],this.cur[3],this.cur[4]];this.cur=[b,c.open,c.high,c.low,c.close];}
    else{this.cur[2]=Math.max(this.cur[2],c.high);this.cur[3]=Math.min(this.cur[3],c.low);this.cur[4]=c.close;}
    return done;} }
export const FUSION_DEFAULTS = Object.freeze({atrPeriod:10,fastLen:21,slowLen:55,utKey:1.5,rsiLen:14,htfS:3600,htfLen:50,useAdx:true,minAdx:18,useRsi:true,
  stopMult:1.5,tp1Mult:1.3,tp1Percent:75,trailImmediately:true,runnerAtr:3.5,moveBe:true,minAtr:0,maxAtr:0,newsMode:true,newsAtrLen:50,newsAtrRatio:1.8,
  newsBarRatio:1.5,newsMaxBarRatio:3.5,breakoutLen:12,newsMinBody:0.55,newsCooldown:8,newsStopMult:2.0,useStrongAdx:false,strongAdx:25,useEmaGap:false,
  emaGapAtr:0.3,useVolRegime:false,regimeLen:50,regimeMin:0.75,regimeMax:2.25});
// Decisions for every candle: null, or {side, source, stopMult}. Each value uses candles up to its own only.
export function fusionSignals(candles, over={}) {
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
export function fusionPlan(candles, signals, k, over={}) {
  const p={...FUSION_DEFAULTS,...over},s=signals[k];if(!s)return null;
  const atr=signals.atr[k],entry=candles[k].close;
  return {side:s.side,source:s.source,entry,stop:entry-s.side*atr*s.stopMult,tp1:entry+s.side*atr*p.tp1Mult,tp1Share:p.tp1Percent/100,
          trail:p.runnerAtr*atr,trailAtrLen:p.atrPeriod,trailMult:p.runnerAtr,breakevenAfterTp1:p.moveBe,atr,ts:candles[k].ts};
}
