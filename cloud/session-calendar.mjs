// Session calendar for markets that close every day and over the weekend (gold and US30 on the Biquote feed).
//
// Observed on production 2026-12-04 (Biquote M5, bar-open epochs, winter): last bar 21:55 UTC, next bar 23:00 UTC every weekday,
// and Friday ~21:55 to Sunday 23:00. That is New York 17:00-18:00 ET (daily break) and Friday 17:00 ET to Sunday 18:00 ET (weekend),
// so the calendar is defined in New York local time and follows US daylight saving. It does NOT know exchange holidays or early closes:
// a bar missing for any reason the calendar does not explain is reported as MISSING, never silently bridged.
//
// A bar with open time x (aligned to the timeframe) exists iff x is open. All boundaries are on the hour, so 5 and 15 minute bars
// never straddle one.
export const NY17_VERSION="NY17-v1";
const H=3600,D=86400;

// US Eastern offset from UTC in seconds: -4h from the second Sunday of March 02:00 local to the first Sunday of November 02:00 local.
export function nyOffset(t){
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

export function isOpen(t){
  const {dow,sec}=parts(t);
  if(dow===6)return false;
  if(dow===0)return sec>=18*H;
  if(dow===5)return sec<17*H;
  return !(sec>=17*H&&sec<18*H);
}
// First open instant at or after t.
export function openAtOrAfter(t){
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

export function nextBar(e,tf){return alignUp(openAtOrAfter(e+tf),tf);}
export function prevBar(e,tf){
  let t=e-tf;
  if(isOpen(t))return alignDown(t,tf);
  return alignDown(closureStart(t)-1,tf);
}
export function addBars(e,n,tf){
  let x=e;
  for(let i=0;i<Math.abs(n);i++)x=n>0?nextBar(x,tf):prevBar(x,tf);
  return x;
}
// Gap between two stored consecutive bars a<b.
//   CONTIGUOUS  b=a+tf
//   CLOSURE     the calendar says the next bar after a is b (a break or weekend lies between)
//   MISSING     the calendar expects a bar before b: missing data, or an unmodelled holiday or early close
//   MISMATCH    b opens inside a modelled closure: the calendar is wrong for this feed
export function classifyGap(a,b,tf){
  if(b===a+tf)return isOpen(b)?"CONTIGUOUS":"MISMATCH"; // adjacent bars are only normal if the second one is inside open time
  const expected=nextBar(a,tf);
  if(expected===b)return "CLOSURE";
  return expected<b?"MISSING":"MISMATCH";
}
export function inspectSequence(rows,tf){
  const out={ok:true,closures:0,problems:[]};
  for(let i=0;i<rows.length;i++)if(!isOpen(rows[i].epoch)){out.ok=false;out.problems.push({index:i,epoch:rows[i].epoch,kind:"MISMATCH"});}
  for(let i=1;i<rows.length;i++){
    const kind=classifyGap(rows[i-1].epoch,rows[i].epoch,tf);
    if(kind==="CLOSURE")out.closures++;
    else if(kind!=="CONTIGUOUS"){out.ok=false;out.problems.push({index:i,epoch:rows[i].epoch,kind});}
  }
  return out;
}

export const NY17={version:NY17_VERSION,next:nextBar,prev:prevBar,add:addBars,classify:classifyGap,isOpen};

// Calendar for a stream, or null (strict contiguous bars, the original behaviour). 24/7 feeds and unknown feeds stay strict:
// an unknown calendar must fail closed, and crypto has no closures to explain.
export function calendarFor(symbol,provider){
  if(provider==="BIQUOTE_AGGREGATE"&&(symbol==="XAUUSD"||symbol==="US30"))return NY17;
  return null;
}
// Windows whose cutoff (or forward start) precedes this instant keep the original strict rule, so experiments frozen before the
// change are never reinterpreted. 2026-12-07 00:00 UTC.
export const SESSION_CALENDAR_ACTIVE_FROM=Date.UTC(2026,11,7)/1000;
export const calendarForEpoch=(symbol,provider,epoch)=>epoch>=SESSION_CALENDAR_ACTIVE_FROM?calendarFor(symbol,provider):null;
