// VTA academy paper tests for the cloud worker (XAUUSD): Asia-range breakout with a stop limit, momentum stall, HYP3RSHOT.
// Line-by-line port of the MTF Scalper research code (backtest/families.py: asia_break_signals, momentum_stall_signals,
// hypershot_signals, h1_trend) and of its paper simulator (one trade at a time, stop before target, time exit first).
// Parity with the Python study is enforced by vta.test.mjs on fixtures written from the Exness XAUUSDm history.
// Advisory paper research only. Nothing here places an order.

export const VTA_TESTS = Object.freeze({
  vta_asia_breakout:{label:"Asia breakout",tf:900,targetR:1.5,stopCapPrice:9,flatHourUtc:16,
    backtest:"Exness XAUUSDm M15 2023-2026, H1 EMA 50/200 trend filter, stop limit $9 at 0.01 lot: +19.4R over 333 trades (PF 1.10, max drawdown 21R; 2023-24 +1.6R, 2025-26 +17.8R); ~1-2 a week"},
  vta_momentum_stall:{label:"Momentum stall",tf:300,targetR:3,maxBars:96,
    backtest:"Exness XAUUSDm M5 2023-2026, H1 filter, 3R, close after 8 h: +42.7R over 139 trades (PF 1.46, max drawdown 9.8R; 2023-24 +21.7R, 2025-26 +20.9R); ~0.7 a week"},
  vta_hypershot:{label:"HYP3RSHOT",tf:300,targetR:3,maxBars:48,
    backtest:"Exness XAUUSDm M5 2023-2026, EMA 5x20 + EMA 200 + H1 filter + key level + break of structure, 3R, close after 4 h: +28.4R over 345 trades (PF 1.13, max drawdown 22R); ~1.7 a week; borderline"},
  vta_fvg_choch:{label:"H1 FVG + M5 CHoCH engulfing",tf:300,targetR:2,maxBars:96,lossStop:false,
    backtest:"Owner's manual SMC method (docs/CANDLESTICK_SMC_PLAYBOOK.md). Tested locally on the owner's gold data 2024-2026: profitable in each year on one feed, but not proven (a random-direction placebo did nearly as well, a second gold feed was flat). About 2 a week. Judge it on live trades only."},
});
export const VTA_COST = 0.25;          // gold round-trip cost in price units (the study's spread floor); shorts trigger on bid + cost
export const VTA_RISK_CAP_USD = 9;     // 1.5% of $600: what the owner's account can take at 0.01 lot
export const VTA_USD_PER_PRICE = 1;    // XAUUSD at 0.01 lot: $1 per $1 move
export const VTA_DAILY_LOSS_STOP = 2;  // no new trade for a test after 2 losses in a UTC day (the study's rule)

// ---------------------------------------------------------------- indicators (same seeds as backtest/candidates.py)
export function ema(x,n){const out=new Array(x.length);const k=2/(n+1);if(!x.length)return out;out[0]=x[0];for(let i=1;i<x.length;i++)out[i]=out[i-1]+k*(x[i]-out[i-1]);return out;}
export function rma(x,n){const out=new Array(x.length).fill(NaN);if(x.length<n)return out;let s=0,m=0;for(let i=0;i<n;i++)if(x[i]===x[i]){s+=x[i];m++;}out[n-1]=m?s/m:NaN;const a=1/n;for(let i=n;i<x.length;i++)out[i]=out[i-1]+a*(x[i]-out[i-1]);return out;}
export function trueRange(h,l,c){const tr=new Array(c.length);for(let i=0;i<c.length;i++){if(i===0){tr[0]=h[0]-l[0];continue;}const pc=c[i-1];tr[i]=Math.max(h[i]-l[i],Math.abs(h[i]-pc),Math.abs(l[i]-pc));}return tr;}
const cols=c=>({t:c.map(x=>x.ts),o:c.map(x=>x.open),h:c.map(x=>x.high),l:c.map(x=>x.low),c:c.map(x=>x.close)});
const nan=x=>x!==x;

// ---------------------------------------------------------------- H1 trend (EMA 50 vs 200 of closed H1 bars)
// H1 bars from lower-timeframe candles (UTC hours). Only hours known to be finished are returned: a later candle exists.
export function h1Bars(candles){
  const out=[];let cur=null;
  for(const x of candles){const hOpen=Math.floor(x.ts/3600)*3600;
    if(!cur||cur.ts!==hOpen){if(cur)out.push(cur);cur={ts:hOpen,close:x.close};}else cur.close=x.close;}
  return out; // the hour still in progress (cur) is left out
}
// Returns {close:[close time], dir:[+1/-1/0]}: 0 for the first 200 bars, as in h1_trend.
export function h1Trend(h1,fast=50,slow=200){
  const c=h1.map(x=>x.close),ef=ema(c,fast),es=ema(c,slow);
  return {close:h1.map(x=>x.ts+3600),dir:c.map((_,i)=>i<slow?0:Math.sign(ef[i]-es[i]))};
}
// Incremental version for the worker: state {n, ef, es, lastOpen, recent:[[closeTime,dir],...]} updated with new closed H1 bars.
export function h1TrendStep(state,bar,fast=50,slow=200,keep=96){
  const s=state&&state.n>0?{...state,recent:state.recent.slice()}:{n:0,ef:NaN,es:NaN,lastOpen:null,recent:[]};
  if(s.lastOpen!=null&&bar.ts<=s.lastOpen)return s;
  if(s.n===0){s.ef=bar.close;s.es=bar.close;}
  else{s.ef+=2/(fast+1)*(bar.close-s.ef);s.es+=2/(slow+1)*(bar.close-s.es);}
  const dir=s.n<slow?0:Math.sign(s.ef-s.es);
  s.n++;s.lastOpen=bar.ts;s.recent.push([bar.ts+3600,dir]);if(s.recent.length>keep)s.recent.splice(0,s.recent.length-keep);
  return s;
}
// Direction of the last H1 bar closed at or before time t (searchsorted right - 1). 0 when unknown.
export function trendAt(trend,t){
  const cl=trend.close??trend.recent.map(r=>r[0]),dir=trend.dir??trend.recent.map(r=>r[1]);
  let lo=0,hi=cl.length;while(lo<hi){const m=(lo+hi)>>1;if(cl[m]<=t)lo=m+1;else hi=m;}
  return lo-1>=0?dir[lo-1]:0;
}

// ---------------------------------------------------------------- setups
// Asia range = 00:00-07:00 UTC high/low; the FIRST close outside it between 07:00 and 11:00 UTC decides the day.
// Traded only in the direction of the last H1 bar closed by the signal bar's close. Stop at the range middle, but never
// further than stopCapPrice from the entry. Returns [{i, side, stop, risk, capped}].
export function asiaSignals(candles,trend,{tf=900,stopCapPrice=VTA_TESTS.vta_asia_breakout.stopCapPrice}={}){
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
export function stallSignals(candles,trend){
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
export function hypershotSignals(candles,trend,{fast=5,slow=20}={}){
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
export function openTrade(rule,candle,sig,{cost=VTA_COST}={}){
  const cfg=VTA_TESTS[rule];
  return {rule,entry_epoch:candle.ts,side:sig.side,entry:candle.close,stop:sig.stop,target:candle.close+sig.side*cfg.targetR*sig.risk,
    risk:sig.risk,cost,bars:0,risk_usd:sig.risk*VTA_USD_PER_PRICE,fits_cap:sig.risk*VTA_USD_PER_PRICE<=VTA_RISK_CAP_USD+1e-9,
    capped_from:sig.capped?sig.fullRisk:null,status:"OPEN"};
}
export function timeExitDue(rule,trade,candle){
  const cfg=VTA_TESTS[rule];
  if(cfg.maxBars)return trade.bars>=cfg.maxBars;
  const d0=Math.floor(trade.entry_epoch/86400),d1=Math.floor(candle.ts/86400),hr=Math.floor((candle.ts%86400)/3600);
  return d1!==d0||hr>=cfg.flatHourUtc;
}
export function stepTrade(trade,candle){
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
export function runPaper(rule,candles,signals,{cost=VTA_COST}={}){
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
export const FVG_RULES=Object.freeze({life:49*3600,window:24,lookback:6,maxZones:30});
const hourOf=t=>Math.floor(t/3600)*3600;
export function fvgStep(state,candles,{requireFullHours=false}={}){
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
