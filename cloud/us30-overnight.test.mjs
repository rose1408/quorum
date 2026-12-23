import test from "node:test";import assert from "node:assert/strict";import {readFileSync} from "node:fs";import {DatabaseSync} from "node:sqlite";
import {evaluateOvernight,nyAt,vtaSummary,OVERNIGHT} from "./vta-runner.mjs";

function d1(raw){const stmt=(sql,p=[])=>({bind:(...q)=>stmt(sql,q),first:async()=>raw.prepare(sql).get(...p)??null,
  all:async()=>({results:raw.prepare(sql).all(...p)}),run:async()=>raw.prepare(sql).run(...p),_exec:()=>raw.prepare(sql).run(...p)});
  return {prepare:sql=>stmt(sql),batch:async l=>{for(const s of l)s._exec();return l.map(()=>({success:true}));}};}
function world(){const raw=new DatabaseSync(":memory:");
  raw.exec("CREATE TABLE quorum_candles(symbol TEXT,provider TEXT,timeframe_seconds INTEGER,epoch INTEGER,open REAL,high REAL,low REAL,close REAL,PRIMARY KEY(symbol,provider,timeframe_seconds,epoch))");
  raw.exec(readFileSync(new URL("./vta-schema.sql",import.meta.url),"utf8"));return raw;}
const put=(raw,ts,o,c)=>raw.prepare("INSERT OR REPLACE INTO quorum_candles VALUES ('US30','BIQUOTE_AGGREGATE',300,?,?,?,?,?)").run(ts,o,Math.max(o,c),Math.min(o,c),c);
const D=(s)=>Date.parse(s+"T00:00:00Z")/1000;

test("New York times follow US daylight saving",()=>{
  assert.equal(nyAt(D("2026-12-22"),15,55),D("2026-12-22")+20*3600+55*60);   // EST: 20:55 UTC
  assert.equal(nyAt(D("2026-07-15"),9,30),D("2026-07-15")+13*3600+30*60);    // EDT: 13:30 UTC
});

test("buys the 16:00 close live, sells the next weekday's 09:30 open, skips the weekend",async()=>{
  const raw=world(),db=d1(raw),fri=D("2026-12-18"),mon=D("2026-12-21");
  const t0=nyAt(fri,15,55);put(raw,t0,49900,49950);
  assert.equal(await evaluateOvernight(db,t0+300+120),"EVALUATED");
  let rows=raw.prepare("SELECT * FROM quorum_vta_trades").all();
  assert.equal(rows.length,1);assert.equal(rows[0].status,"OPEN");assert.equal(rows[0].entry,49950);
  await evaluateOvernight(db,t0+300+240);                          // second run: no duplicate entry
  assert.equal(raw.prepare("SELECT COUNT(*) n FROM quorum_vta_trades").get().n,1);
  const ex=nyAt(mon,9,30);put(raw,ex,50010,50030);
  await evaluateOvernight(db,ex+600);
  rows=raw.prepare("SELECT * FROM quorum_vta_trades").all();
  assert.equal(rows[0].status,"EXIT_0930");assert.equal(rows[0].exit_epoch,ex);assert.equal(rows[0].r,50010-49950-OVERNIGHT.cost);
  const s=(await vtaSummary(db)).find(x=>x.rule===OVERNIGHT.rule);
  assert.equal(s.kind,"points");assert.equal(s.all.trades,1);assert.equal(s.all.netPoints,57);
});

test("live-only: a 16:00 candle found late (outage, first run) is never entered",async()=>{
  const raw=world(),db=d1(raw),day=D("2026-12-22"),t0=nyAt(day,15,55);put(raw,t0,49900,49950);
  await evaluateOvernight(db,t0+300+16*60);
  assert.equal(raw.prepare("SELECT COUNT(*) n FROM quorum_vta_trades").get().n,0);
});
