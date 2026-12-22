// The two US30 clock rules for the cloud worker: a port of the Python engine's WeeklyDip and AllDayLong
// (quorum/agents/scheduled.py). Times are on a fixed UTC+8 clock (Philippine time, no daylight saving).
// A candle counts as "now" when it closes. Parity with Python is enforced by us30.test.mjs against engine fixtures.
// Advisory research only. Nothing here places an order.

export const US30_CLOCK = Object.freeze({tzOffsetHours:8,dayStartHour:7});
const off = h => Math.trunc(h*3600);
export const localTs = (ts,h) => ts+off(h);
export const weekdayOf = (ts,h) => (Math.floor(localTs(ts,h)/86400)+3)%7;          // Monday is 0
export const minuteOfDay = (ts,h) => Math.floor((localTs(ts,h)%86400)/60);
export const localMidnight = (ts,h) => Math.floor(localTs(ts,h)/86400)*86400-off(h);

// The usual gap between candles from the most recent ones; ties go to the gap seen first, like Python's Counter.
export function inferTimeframe(candles,n=candles.length){
  if(n<2)return null;
  const tail=candles.slice(Math.max(0,n-31),n),counts=new Map();
  for(let i=1;i<tail.length;i++){const d=tail[i].ts-tail[i-1].ts;if(d>0)counts.set(d,(counts.get(d)||0)+1);}
  let best=null,top=0;for(const [d,c] of counts)if(c>top){best=d;top=c;}
  return best;
}

// Day slot of a timestamp on the rule clock (a trading day starts at dayStartHour) and the epoch at which a slot starts.
export const daySlot=(ts,clock=US30_CLOCK)=>Math.floor((ts+off(clock.tzOffsetHours-clock.dayStartHour))/86400);
export const daySlotStart=(slot,clock=US30_CLOCK)=>slot*86400-off(clock.tzOffsetHours-clock.dayStartHour);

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

export const WEEKLY_DIP_DEFAULTS = Object.freeze({maDays:25,stopPct:0.05,entryWeekday:0,exitWeekday:2,startMinute:7*60+4,exitMinute:4*60+55});
export const ALL_DAY_LONG_DEFAULTS = Object.freeze({stopPct:0.05,entryMinute:7*60+5,windowMinutes:5,exitMinute:5*60+50});

// Monday dip below the daily average: the first candle of the window that closes under it, once per week.
export function weeklyDipSignals(candles,over={},clock=US30_CLOCK,seed=[]){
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
export function inDipWindow(now,over={},clock=US30_CLOCK){
  const p={...WEEKLY_DIP_DEFAULTS,...over},h=clock.tzOffsetHours,wd=weekdayOf(now,h),m=minuteOfDay(now,h),dayStartMin=Math.trunc(clock.dayStartHour*60);
  return (wd===p.entryWeekday&&m>=p.startMinute)||(wd===(p.entryWeekday+1)%7&&m<dayStartMin);
}

// Start (epoch) of the weekly-dip entry window that contains `now`: the entry weekday at startMinute, or the previous day's when `now` is already past midnight on the rule clock.
export function dipWindowStart(now,over={},clock=US30_CLOCK){
  const p={...WEEKLY_DIP_DEFAULTS,...over},h=clock.tzOffsetHours,wd=weekdayOf(now,h);
  const back=wd===p.entryWeekday?0:((wd-p.entryWeekday)%7+7)%7;
  return localMidnight(now,h)-back*86400+p.startMinute*60;
}

// The weekly-dip signals computed from the current window only, with the completed daily closes supplied by the caller.
// Identical to weeklyDipSignals by construction: the signal loop is the same code path (shared body), `closes` are the completed daily closes of the days
// before the first fed candle, and the first `skip` candles are context only (they feed timeframe inference and nothing else). The caller guarantees at
// least maDays closes, so the source label is always "weekly_dip", exactly as the full-window run labels a window with >= maDays stored days.
export function weeklyDipSignalsWindow(candles,closes,skip,over={},clock=US30_CLOCK){
  return weeklyDipCore(candles,over,clock,{closes:closes.slice(),skip,seeded:0,seedClosesGiven:true});
}

// Buy at the first candle that closes in the daily 7:05 to 7:10 window, hold to 5:50 the next morning.
export function allDayLongSignals(candles,over={},clock=US30_CLOCK){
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
export function clockPlan(candles,signals,k,stopPct){
  const s=signals[k];if(!s)return null;
  const entry=candles[k].close;
  return {side:1,source:s.source,entry,stop:entry*(1-stopPct),tp1:null,tp1Share:null,trailMult:null,atr:null,exitTs:s.exitTs,ts:s.now};
}
export const weeklyDipPlan=(c,s,k,over={})=>clockPlan(c,s,k,{...WEEKLY_DIP_DEFAULTS,...over}.stopPct);
export const allDayLongPlan=(c,s,k,over={})=>clockPlan(c,s,k,{...ALL_DAY_LONG_DEFAULTS,...over}.stopPct);
