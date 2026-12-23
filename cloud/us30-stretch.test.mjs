import test from "node:test";import assert from "node:assert/strict";import {readFileSync} from "node:fs";import {DatabaseSync} from "node:sqlite";
import {evaluateStretch,stretchSignal,vtaSummary,STRETCH} from "./vta-runner.mjs";

function d1(raw){const stmt=(sql,p=[])=>({bind:(...q)=>stmt(sql,q),first:async()=>raw.prepare(sql).get(...p)??null,
  all:async()=>({results:raw.prepare(sql).all(...p)}),run:async()=>raw.prepare(sql).run(...p),_exec:()=>raw.prepare(sql).run(...p)});
  return {prepare:sql=>stmt(sql),batch:async l=>{for(const s of l)s._exec();return l.map(()=>({success:true}));}};}
function world(){const raw=new DatabaseSync(":memory:");
  raw.exec("CREATE TABLE quorum_candles(symbol TEXT,provider TEXT,timeframe_seconds INTEGER,epoch INTEGER,open REAL,high REAL,low REAL,close REAL,PRIMARY KEY(symbol,provider,timeframe_seconds,epoch))");
  raw.exec(readFileSync(new URL("./vta-schema.sql",import.meta.url),"utf8"));return raw;}
const D=s=>Date.parse(s+"T00:00:00Z")/1000;
const end=d=>d+22*3600;                                   // futures day of UTC date d ends 22:00 UTC
// 120 M5 candles ending at 21:55 UTC, the last one closing at `close`
function day(raw,d,close){const ins=raw.prepare("INSERT OR REPLACE INTO quorum_candles VALUES ('US30','BIQUOTE_AGGREGATE',300,?,?,?,?,?)");
  for(let i=120;i>=1;i--){const t=end(d)-i*300,c=i===1?close:close-5;ins.run(t,c,c+2,c-2,c);}}
function weekdays(from,n){const out=[];let d=D(from);while(out.length<n){const w=new Date(d*1000).getUTCDay();if(w>=1&&w<=5)out.push(d);d+=86400;}return out;}

test("z-score uses only the previous 20 closes (sample deviation)",()=>{
  const flat=Array.from({length:20},(_,i)=>50000+(i%2?10:-10));
  assert.equal(stretchSignal([...flat,50000]).side,0);
  assert.equal(stretchSignal([...flat,50100]).side,-1);   // far above: fade with a sell
  assert.equal(stretchSignal([...flat,49900]).side,1);
  assert.equal(stretchSignal(flat.slice(0,15)),null);     // not enough history
});

test("sells a stretched close live, exits at the next weekday close, no duplicates",async()=>{
  const raw=world(),db=d1(raw),ds=weekdays("2026-11-02",23);
  ds.slice(0,21).forEach((d,i)=>day(raw,d,50000+(i%2?10:-10)));
  day(raw,ds[21],50300);
  assert.equal(await evaluateStretch(db,end(ds[21])+300),"EVALUATED");
  let r=raw.prepare("SELECT * FROM quorum_vta_trades").all();
  assert.equal(r.length,1);assert.equal(r[0].side,-1);assert.equal(r[0].entry,50300);assert.equal(r[0].status,"OPEN");
  await evaluateStretch(db,end(ds[21])+600);
  assert.equal(raw.prepare("SELECT COUNT(*) n FROM quorum_vta_trades").get().n,1);
  day(raw,ds[22],50200);
  await evaluateStretch(db,end(ds[22])+300);
  r=raw.prepare("SELECT * FROM quorum_vta_trades WHERE status!='OPEN'").all();
  assert.equal(r.length,1);assert.equal(r[0].status,"EXIT_NEXT_CLOSE");assert.equal(r[0].r,100-STRETCH.cost);
  const s=(await vtaSummary(db)).find(x=>x.rule===STRETCH.rule);
  assert.equal(s.kind,"points");assert.equal(s.all.trades,1);assert.equal(s.all.netPoints,97);
});

test("live-only and warm-up: a late run or short history never opens a trade",async()=>{
  const raw=world(),db=d1(raw),ds=weekdays("2026-11-02",22);
  ds.slice(0,21).forEach((d,i)=>day(raw,d,50000+(i%2?10:-10)));day(raw,ds[21],50300);
  await evaluateStretch(db,end(ds[21])+25*60);
  assert.equal(raw.prepare("SELECT COUNT(*) n FROM quorum_vta_trades").get().n,0);
  const raw2=world(),db2=d1(raw2),short=weekdays("2026-11-02",10);short.forEach(d=>day(raw2,d,50000));
  assert.equal(await evaluateStretch(db2,end(short[9])+300),"WARMING_UP");
});

test("read cost: one cached-state read per run, candle range queries only once per new day",async()=>{
  const raw=world(),base=d1(raw),ds=weekdays("2026-11-02",23);let q=[];
  const db={prepare:sql=>{q.push(sql);return base.prepare(sql);},batch:base.batch};
  ds.slice(0,22).forEach((d,i)=>day(raw,d,50000+(i%2?10:-10)));
  await evaluateStretch(db,end(ds[21])+300);                       // first run: fills the cache
  assert.ok(q.every(s=>!/JOIN/i.test(s)),"never joins quorum_candles");
  q=[];await evaluateStretch(db,end(ds[21])+900);                  // same day again
  assert.equal(q.length,1);assert.match(q[0],/quorum_vta_state/);
  day(raw,ds[22],50005);q=[];await evaluateStretch(db,end(ds[22])+300); // next day: exactly one candle query
  assert.equal(q.filter(s=>/FROM quorum_candles/.test(s)).length,1);
});
