// The incremental weekly-dip path must be indistinguishable from the original full-window path in everything the rule records,
// and must read far fewer rows. Both run on identical inputs; the full-window path is the reference implementation.
import test from "node:test";import assert from "node:assert/strict";import {DatabaseSync} from "node:sqlite";import {readFileSync} from "node:fs";
import {evaluateRules,RULES} from "./rule-runner.mjs";
import {weeklyDipSignals,weeklyDipSignalsWindow,dipWindowStart,daySlot,daySlotStart,US30_CLOCK} from "./us30.mjs";

const TF=300,DAY=86400;
const FULL=RULES.map(r=>r.rule==="us30_weekly_dip"?{...r,incremental:false}:r).filter(r=>r.rule==="us30_weekly_dip");
const INC=RULES.filter(r=>r.rule==="us30_weekly_dip");
assert.ok(INC[0].incremental===true);

function fakeD1(){const raw=new DatabaseSync(":memory:"),meter={rows:0,queries:0};
  raw.exec("CREATE TABLE quorum_candles(symbol TEXT,provider TEXT,timeframe_seconds INTEGER,epoch INTEGER,open REAL,high REAL,low REAL,close REAL,volume REAL,PRIMARY KEY(symbol,provider,timeframe_seconds,epoch))");
  raw.exec(readFileSync(new URL("./rules-schema.sql",import.meta.url),"utf8"));
  raw.exec("CREATE TABLE quorum_daily_seed(symbol TEXT,day_index INTEGER,close REAL,PRIMARY KEY(symbol,day_index))");
  const mk=sql=>{let a=[];const st=raw.prepare(sql);return {bind(...x){a=x;return this},
    async first(){meter.queries++;const r=st.get(...a)??null;meter.rows+=r?1:0;return r},
    async all(){meter.queries++;const r=st.all(...a);meter.rows+=r.length;return {results:r}},
    async run(){meter.queries++;const r=st.run(...a);return {meta:{changes:Number(r.changes)}}},
    _run(){if(/^\s*select/i.test(sql)){const r=st.all(...a);meter.rows+=r.length;return {results:r};}st.run(...a);return {results:[]};}}};
  const db={prepare:mk,async batch(list){meter.queries++;return list.map(s=>s._run());}};
  return {raw,db,meter};}

// Deterministic synthetic US30: 5-minute bars, open Sunday `openUtcHour`, closed from Friday 22:00 UTC to the Sunday reopen.
function lcg(seed){let s=seed>>>0;return()=>{s=(Math.imul(s,1664525)+1013904223)>>>0;return s/4294967296;};}
function series({weeks,seed,openHour=23,startMonday=Date.UTC(2026,0,5)/1000,drift=0,holidays=[],dropEvery=0}){
  const rnd=lcg(seed),out=[];let p=40000;
  for(let w=0;w<weeks;w++){
    const sunday=startMonday+w*7*DAY-DAY;                       // Sunday 00:00 UTC
    const open=sunday+openHour*3600,close=startMonday+w*7*DAY+4*DAY+22*3600;
    for(let t=open;t<close;t+=TF){
      const dayIdx=Math.floor((t-startMonday)/DAY);
      if(holidays.includes(dayIdx))continue;
      if(dropEvery&&((t/TF)%dropEvery===0))continue;
      const o=p;p=Math.max(1000,p+(rnd()-0.5)*40+drift);out.push([t,o,Math.max(o,p)+rnd()*5,Math.min(o,p)-rnd()*5,p]);}
  }
  return out;}
const insert=(raw,rows)=>{const st=raw.prepare("INSERT OR REPLACE INTO quorum_candles VALUES('US30','BIQUOTE_AGGREGATE',?,?,?,?,?,?,0)");for(const [t,o,h,l,c] of rows)st.run(TF,t,o,h,l,c);};
const sigs=raw=>raw.prepare("SELECT epoch,side,source,entry,stop,tp1,tp1_share,trail_mult,atr,exit_epoch FROM quorum_rule_signals WHERE rule='us30_weekly_dip' ORDER BY epoch").all();
const stateOf=raw=>{const r=raw.prepare("SELECT status,last_epoch,last_signal_epoch FROM quorum_rule_state WHERE rule='us30_weekly_dip'").get();return r?{...r}:null;};

// Replays the same candle stream through both implementations. `mutate` may edit history identically in both databases at a given step.
async function replay({data,from,to,mutate,seedRows=[]}){
  const A=fakeD1(),B=fakeD1();
  for(const s of seedRows){for(const x of [A,B])x.raw.prepare("INSERT INTO quorum_daily_seed VALUES('US30',?,?)").run(s.day,s.close);}
  const hist=data.filter(r=>r[0]<from);insert(A.raw,hist);insert(B.raw,hist);
  const live=data.filter(r=>r[0]>=from&&r[0]<to);
  let compared=0,incUsed=0;
  for(let i=0;i<live.length;i++){
    insert(A.raw,[live[i]]);insert(B.raw,[live[i]]);
    if(mutate)await mutate(i,live,A.raw,B.raw);
    const now=live[i][0]+TF+20;
    const before=B.meter.rows;
    const ra=await evaluateRules(A.db,now,FULL),rb=await evaluateRules(B.db,now,INC);
    assert.deepEqual(rb,ra,"status at step "+i);
    assert.deepEqual(sigs(B.raw),sigs(A.raw),"signals at step "+i+" t="+live[i][0]);
    const sa=stateOf(A.raw),sb=stateOf(B.raw);assert.deepEqual(sb,sa,"state at step "+i);
    compared++;
  }
  return {A,B,compared,signals:sigs(B.raw).length};}

const TOTAL={signals:0};
const monday=(week)=>Date.UTC(2026,0,5)/1000+week*7*DAY;

test("window start and day slots follow the rule clock exactly",()=>{
  const m=monday(3);                                   // Monday 00:00 UTC; the window opens Monday 07:04 Manila = Sunday 23:04 UTC
  assert.equal(dipWindowStart(m+3600),m-DAY+23*3600+4*60);        // Monday 01:00 UTC is inside the window that opened 23:04 UTC Sunday
  assert.equal(dipWindowStart(m+DAY+2*3600),m-DAY+23*3600+4*60);  // Tuesday 02:00 UTC: still that window
  for(const t of [m,m+1,m+DAY-1])assert.ok(daySlotStart(daySlot(t))<=t&&t<daySlotStart(daySlot(t)+1));
});

test("the windowed signal function equals the full function on the last window (many seeds, with and without market closures)",()=>{
  let total=0;
  for(const seed of [1,2,3,4,5,6,7,8]){
    const data=series({weeks:14,seed,drift:seed%2?-0.4:0.2}).map(([t,o,h,l,c])=>({ts:t,open:o,high:h,low:l,close:c}));
    for(let w=8;w<13;w++){
      const upto=data.filter(c=>c.ts<monday(w)+DAY+7*3600);                    // through Tuesday 07:00 UTC of that week
      const full=weeklyDipSignals(upto.slice(-9000),{},US30_CLOCK,[]);
      const W=dipWindowStart(monday(w)+3600),from=W-TF;
      const idx=upto.findIndex(c=>c.ts>=from),pre=upto.slice(Math.max(0,idx-31),idx),win=upto.slice(idx);
      const D0=daySlot(win[0].ts),skip=pre.filter(c=>daySlot(c.ts)<D0).length,feed=pre.concat(win);
      const closes=[];for(let s=D0-1;s>=D0-45;s--){const day=upto.filter(c=>c.ts>=daySlotStart(s)&&c.ts<daySlotStart(s+1));if(day.length)closes.unshift(day[day.length-1].close);}
      const inc=weeklyDipSignalsWindow(feed,closes,skip);
      const a=[],b=[];
      upto.slice(-9000).forEach((c,k)=>{if(full[k]&&c.ts>=from)a.push([c.ts,JSON.stringify(full[k])]);});
      feed.forEach((c,k)=>{if(inc[k])b.push([c.ts,JSON.stringify(inc[k])]);});
      assert.deepEqual(b,a,`seed ${seed} week ${w}`);total+=a.length;}
  }
  assert.ok(total>0,"the scenarios must contain real signals, otherwise the comparison proves nothing");
});

for(const [name,opts] of [["normal week",{seed:11,drift:-0.5}],["US DST shift: market opens an hour earlier",{seed:12,openHour:22,drift:-0.5}],["US DST shift: an hour later",{seed:13,openHour:0,drift:-0.5}],
                           ["a missing trading day (holiday) inside the 25-day average",{seed:14,holidays:[7*9+2],drift:-0.3}],["scattered missing candles",{seed:15,dropEvery:37,drift:-0.4}]]){
  test("incremental == full, step by step through two entry windows: "+name,async()=>{
    const data=series({weeks:16,seed:opts.seed,openHour:opts.openHour??23,drift:opts.drift,holidays:opts.holidays??[],dropEvery:opts.dropEvery??0});
    const from=monday(12)-DAY+23*3600-7200,to=monday(13)+DAY+3*3600;
    const {compared,B,A,signals}=await replay({data,from,to});
    TOTAL.signals+=signals;
    assert.ok(compared>300);
    assert.ok(stateOf(B.raw)!==null);
    assert.ok(B.meter.rows<A.meter.rows*0.5,`the incremental path must actually be used: ${B.meter.rows} vs ${A.meter.rows}`);
  });
}

test("a revised or back-filled candle in a COMPLETED earlier day is seen at once, as the full path sees it",async()=>{
  const data=series({weeks:16,seed:21,drift:-0.5});
  const from=monday(12)-DAY+23*3600-7200,to=monday(12)+DAY+3*3600;
  const prevDayLast=data.filter(r=>r[0]<monday(12)-DAY).at(-1);                 // last bar of the previous Friday
  const {A}=await replay({data,from,to,mutate:async(i,live,a,b)=>{
    if(i===120)for(const raw of [a,b])raw.prepare("UPDATE quorum_candles SET close=close-900 WHERE symbol='US30' AND epoch=?").run(prevDayLast[0]);}});
  assert.ok(A);
});

test("a late back-filled candle inside the current window is evaluated like the full path",async()=>{
  const data=series({weeks:16,seed:22,drift:-0.5});
  const from=monday(12)-DAY+23*3600-7200,to=monday(12)+DAY+3*3600;
  const hole=data.filter(r=>r[0]>=monday(12)-DAY+23*3600+3600)[40];
  const sub=data.filter(r=>r[0]!==hole[0]);
  const {A}=await replay({data:sub,from,to,mutate:async(i,live,a,b)=>{if(i===150)for(const raw of [a,b])insert(raw,[hole]);}});
  assert.ok(A);
});

test("restart: a wiped state row re-enters through the full path; signals and state agree at every step",async()=>{
  const data=series({weeks:16,seed:23,drift:-0.5});
  const from=monday(12)-DAY+23*3600-7200,to=monday(12)+DAY+3*3600;
  const {A,B}=await replay({data,from,to,mutate:async(i,live,a,b)=>{if(i===100)b.exec("DELETE FROM quorum_rule_state");}});
  assert.ok(B.meter.rows<A.meter.rows);
});

test("too few completed days falls back to the full path and still agrees",async()=>{
  const data=series({weeks:4,seed:24,drift:-0.5});
  const from=monday(2)-DAY+23*3600-7200,to=monday(2)+DAY+3*3600;
  await replay({data,from,to});
});

async function brokenBatchRun(seed,breakIt){
  const data=series({weeks:16,seed,drift:-0.5});
  const from=monday(12)-DAY+23*3600-7200,to=monday(12)+DAY+3*3600;
  const B=fakeD1(),A=fakeD1();insert(A.raw,data.filter(r=>r[0]<from));insert(B.raw,data.filter(r=>r[0]<from));
  const real=B.db.batch;let hit=0;B.db.batch=async l=>{const out=await real(l);if(l.length===45){hit++;return breakIt(out);}return out;};   // only the 45-statement closes batch is broken
  for(const r of data.filter(x=>x[0]>=from&&x[0]<to).slice(0,250)){insert(A.raw,[r]);insert(B.raw,[r]);const now=r[0]+TF+20;
    await evaluateRules(A.db,now,FULL);await evaluateRules(B.db,now,INC);assert.deepEqual(sigs(B.raw),sigs(A.raw));assert.deepEqual(stateOf(B.raw),stateOf(A.raw));}
  assert.ok(hit>0,"the closes batch must have been attempted");
  assert.ok(B.meter.rows>=A.meter.rows*0.9,"fallback must be the full path, not a partial one");
}
for(const [name,f] of [["undefined",()=>undefined],["null",()=>null],["too short",o=>o.slice(0,44)],["too long",o=>o.concat([{results:[]}])],["one element missing results",o=>o.map((x,i)=>i===7?{}:x)],
                       ["one element success:false",o=>o.map((x,i)=>i===3?{...x,success:false}:x)],["one element null",o=>o.map((x,i)=>i===10?null:x)],["results not an array",o=>o.map((x,i)=>i===0?{results:"x"}:x)],
                       ["a NaN close",o=>o.map((x,i)=>i===2&&x.results[0]?{results:[{...x.results[0],close:NaN}]}:x)],["an off-grid close row",o=>o.map((x,i)=>i===2&&x.results[0]?{results:[{...x.results[0],epoch:x.results[0].epoch+1}]}:x)]]){
  test("a failed or incomplete closes batch ("+name+") triggers the unchanged full path and still agrees",()=>brokenBatchRun(26,f));
}
test("a thrown batch error triggers the full path",async()=>{
  const data=series({weeks:16,seed:27,drift:-0.5});
  const from=monday(12)-DAY+23*3600-7200,to=monday(12)+DAY+3*3600;
  const B=fakeD1(),A=fakeD1();insert(A.raw,data.filter(r=>r[0]<from));insert(B.raw,data.filter(r=>r[0]<from));
  const real=B.db.batch;B.db.batch=async l=>{if(l.length===45)throw new Error("D1_ERROR boom");return real(l);};
  for(const r of data.filter(x=>x[0]>=from&&x[0]<to).slice(0,200)){insert(A.raw,[r]);insert(B.raw,[r]);const now=r[0]+TF+20;
    await evaluateRules(A.db,now,FULL);await evaluateRules(B.db,now,INC);assert.deepEqual(sigs(B.raw),sigs(A.raw));assert.deepEqual(stateOf(B.raw),stateOf(A.raw));}
});

// ---- adversarial equivalence ----
test("adversarial: a week-long hole leaving old in-window candles adjacent to the current window",async()=>{
  const data=series({weeks:16,seed:31,drift:-0.9}).filter(r=>!(r[0]>monday(11)+20*3600&&r[0]<monday(12)-DAY+23*3600+3*3600));
  const from=monday(12)-DAY+23*3600-7200,to=monday(12)+DAY+3*3600;
  const {A,B,signals}=await replay({data,from,to});TOTAL.signals+=signals;
  assert.ok(B.meter.rows>=A.meter.rows*0.9,"the guard must send this window to the full path");
});
test("adversarial: sparse history (random 55% of older candles missing) cannot change signals",async()=>{
  const rnd=lcg(99);const base=series({weeks:16,seed:32,drift:-0.5});const from=monday(12)-DAY+23*3600-7200;
  const data=base.filter(r=>r[0]>=from-3*DAY||rnd()>0.55);
  const to=monday(12)+DAY+3*3600;const {signals}=await replay({data,from,to});TOTAL.signals+=signals;
});
test("adversarial: very sparse older history (only every 40th candle) cannot change signals",async()=>{
  const data=series({weeks:16,seed:33,drift:-0.5}).filter((r,i,arr)=>r[0]>=monday(12)-DAY-2*DAY||i%40===0);
  const from=monday(12)-DAY+23*3600-7200,to=monday(12)+DAY+3*3600;await replay({data,from,to});
});
test("adversarial: sparse recent days (some of the last 25 days hold a single candle) cannot change the average",async()=>{
  const data=series({weeks:16,seed:34,drift:-0.5}).filter(r=>{const d=Math.floor((r[0]-monday(0))/DAY);return d<7*9||d>7*12-2||(d%3!==0)||(r[0]%DAY<600);});
  const from=monday(12)-DAY+23*3600-7200,to=monday(12)+DAY+3*3600;const {signals}=await replay({data,from,to});TOTAL.signals+=signals;
});
test("adversarial: an off-grid candle in the window or in a recent day sends the evaluation to the full path and still agrees",async()=>{
  const data=series({weeks:16,seed:35,drift:-0.5});
  const from=monday(12)-DAY+23*3600-7200,to=monday(12)+DAY+3*3600;
  const odd=data.filter(r=>r[0]<from).at(-400);
  const rows=data.concat([[odd[0]+7,odd[1],odd[2],odd[3],odd[4]-500]]);
  const {A,B}=await replay({data:rows,from,to,mutate:async(i,live,a,b)=>{if(i===150)for(const raw of [a,b])insert(raw,[[live[150][0]+11,40000,40010,39990,39000]]);}});
  assert.ok(B.meter.rows>=A.meter.rows*0.5);
});
test("adversarial: a day slot holding more than 288 rows (off-grid duplicates) cannot widen the average beyond the full window",async()=>{
  const data=series({weeks:16,seed:36,drift:-0.5});
  const from=monday(12)-DAY+23*3600-7200,to=monday(12)+DAY+3*3600;
  const extra=[];for(let k=0;k<400;k++){const t=monday(11)+2*DAY+3600+k*7+1;extra.push([t,40000,40010,39990,40000+k]);}
  await replay({data:data.concat(extra),from,to});
});
test("adversarial: a revised close inside the 25-day average and one just outside it behave like the full path",async()=>{
  const data=series({weeks:16,seed:37,drift:-0.5});
  const from=monday(12)-DAY+23*3600-7200,to=monday(12)+DAY+3*3600;
  const days=[...new Set(data.filter(r=>r[0]<from).map(r=>daySlot(r[0])))];
  const inside=days.at(-5),outside=days.at(-28);
  const lastOf=sl=>data.filter(r=>daySlot(r[0])===sl).at(-1)[0];
  await replay({data,from,to,mutate:async(i,l,a,b)=>{if(i===60)for(const raw of [a,b]){raw.prepare("UPDATE quorum_candles SET close=close+700 WHERE epoch=?").run(lastOf(inside));raw.prepare("UPDATE quorum_candles SET close=close-9000 WHERE epoch=?").run(lastOf(outside));}}});
});
test("adversarial: the daily seed table (long broker history) cannot change the result: windows with at least 25 stored days ignore it, others use the full path",async()=>{
  const data=series({weeks:16,seed:38,drift:-0.5});
  const from=monday(12)-DAY+23*3600-7200,to=monday(12)+DAY+3*3600;
  const seedRows=[];for(let d=1;d<=200;d++)seedRows.push({day:daySlot(monday(0))-d,close:20000+d});
  await replay({data,from,to,seedRows});
});

test("measured reads on identical inputs: the incremental path reads a small fraction of the full-window path",async()=>{
  const data=series({weeks:16,seed:31,drift:-0.5});
  const from=monday(12)-DAY+23*3600-7200,to=monday(12)+DAY+3*3600;
  const {A,B,compared}=await replay({data,from,to});
  const full=A.meter.rows,inc=B.meter.rows;
  console.log(`measured rows returned over ${compared} evaluations: full=${full} incremental=${inc} (${(100*(1-inc/full)).toFixed(1)}% fewer), queries full=${A.meter.queries} incremental=${B.meter.queries}`);
  assert.ok(inc<full*0.2,`incremental ${inc} vs full ${full}`);
});

test("the scenarios above exercised real signals, not only empty windows",()=>{assert.ok(TOTAL.signals>0,"no scenario produced a weekly-dip signal");});

// ---- context-only candles, source labels, last_signal_epoch ----
test("adversarial: context candles of an EARLIER window (last context candle already outside it) never emit signals using this window's averages",async()=>{
  // previous window ends Monday 23:00 UTC; keep 20 minutes of candles after it, then a hole until this window's opening. The 31 context candles then
  // include in-window candles of the previous week although the last one is outside the window.
  const W=monday(12)-DAY+23*3600+4*60;
  const data=series({weeks:16,seed:51,drift:-0.7}).filter(r=>!(r[0]>monday(11)+23*3600+20*60&&r[0]<W-2*3600));
  const from=W-2*3600,to=monday(12)+DAY+3*3600;
  const {A,B,signals}=await replay({data,from,to});TOTAL.signals+=signals;
  assert.deepEqual(sigs(B.raw),sigs(A.raw));
  assert.deepEqual(stateOf(B.raw),stateOf(A.raw));
});
test("adversarial: a seeded stream stays on the full path and keeps its own label, and a long-history stream labels weekly_dip like the full path",async()=>{
  const data=series({weeks:16,seed:52,drift:-0.6});
  const from=monday(12)-DAY+23*3600-7200,to=monday(12)+DAY+3*3600;
  const {A,B,signals}=await replay({data,from,to});TOTAL.signals+=signals;
  const labels=new Set(sigs(B.raw).map(s=>s.source));
  assert.deepEqual(sigs(B.raw).map(s=>s.source),sigs(A.raw).map(s=>s.source));
  assert.ok([...labels].every(l=>l==="weekly_dip"||l==="weekly_dip_seeded"));
  // a young stream (fewer than 25 stored days) with a deep seed table: label and signals must match the full path at every step
  const young=series({weeks:5,seed:53,drift:-0.6}),seedRows=[];for(let d=1;d<=60;d++)seedRows.push({day:daySlot(monday(0))-d,close:41000-d});
  const r2=await replay({data:young,from:monday(4)-DAY+23*3600-7200,to:monday(4)+DAY+3*3600,seedRows});TOTAL.signals+=r2.signals;
  assert.deepEqual(sigs(r2.B.raw).map(s=>s.source),sigs(r2.A.raw).map(s=>s.source));
});
test("last_signal_epoch: identical to the full path at every step when a signal exists in an earlier window and when none exists in this one",async()=>{
  const data=series({weeks:16,seed:54,drift:+0.8});            // rising market: this window rarely dips under the average
  const from=monday(12)-DAY+23*3600-7200,to=monday(13)+DAY+3*3600;
  const {A,B,signals}=await replay({data,from,to});TOTAL.signals+=signals;
  assert.deepEqual(stateOf(B.raw),stateOf(A.raw));
});
test("a candle back-filled into the PREVIOUS window during this window: signals and state agree after the next window opens",async()=>{
  const data=series({weeks:16,seed:55,drift:-0.6});
  const hole=data.filter(r=>r[0]>=monday(11)+3*3600&&r[0]<monday(11)+DAY&&(r[0]/TF)%2===0);            // half of Monday's previous-window candles arrive late
  const kept=data.filter(r=>!hole.includes(r));
  const from=monday(12)-DAY+23*3600-7200,to=monday(13)+DAY+3*3600;
  const A=fakeD1(),B=fakeD1();
  for(const x of [A,B])insert(x.raw,kept.filter(r=>r[0]<from));
  const live=kept.filter(r=>r[0]>=from&&r[0]<to);
  let diverged=0;
  for(let i=0;i<live.length;i++){
    for(const x of [A,B])insert(x.raw,[live[i]]);
    if(i===100)for(const x of [A,B])insert(x.raw,hole);                    // the late candles land in the previous window mid-window
    const now=live[i][0]+TF+20;
    await evaluateRules(A.db,now,FULL);await evaluateRules(B.db,now,INC);
    if(JSON.stringify(sigs(A.raw))!==JSON.stringify(sigs(B.raw))||JSON.stringify(stateOf(A.raw))!==JSON.stringify(stateOf(B.raw)))diverged++;
  }
  console.log("steps where a previous-window back-fill made the incremental path differ before the next window opened: "+diverged);
  assert.deepEqual(sigs(B.raw),sigs(A.raw));assert.deepEqual(stateOf(B.raw),stateOf(A.raw));
});

test("unit: a context-only candle never emits, even when it sits in an earlier entry window far below the supplied average",()=>{
  // candles: 3 in-window candles of a PREVIOUS window (closing way below 100), then a normal window start; closes supply an average of 100
  const W=dipWindowStart(monday(10)+3600),ctx=[0,1,2].map(i=>({ts:W+i*TF,open:50,high:101,low:49,close:i<2?101:50}));
  const closes=Array.from({length:25},()=>100);
  const withCtx=weeklyDipSignalsWindow(ctx,closes,3);
  assert.deepEqual(withCtx.filter(x=>x),[],"context candles must not emit");
  const asWindow=weeklyDipSignalsWindow(ctx,closes,0);
  assert.ok(asWindow.some(x=>x),"the same candles as window candles do emit (the guard is what suppressed them)");
});
test("the context guard is strict: ANY in-window context candle sends the evaluation to the full path",async()=>{
  const W=monday(12)-DAY+23*3600+4*60;
  const data=series({weeks:16,seed:51,drift:-0.7}).filter(r=>!(r[0]>monday(11)+23*3600+20*60&&r[0]<W-2*3600));
  const from=W-2*3600,to=monday(12)+DAY+3*3600;
  const {A,B}=await replay({data,from,to});
  assert.ok(B.meter.rows>=A.meter.rows*0.9,"in-window context candles: the full path must be used");
});
