import test from "node:test";import assert from "node:assert/strict";import {readFileSync} from "node:fs";import {DatabaseSync} from "node:sqlite";
import {appRoute,APP_PAGE} from "./app.mjs";
function d1(raw){const stmt=(sql,p=[])=>({bind:(...q)=>stmt(sql,q),first:async()=>raw.prepare(sql).get(...p)??null,all:async()=>({results:raw.prepare(sql).all(...p)})});return {prepare:sql=>stmt(sql)};}
const req=p=>new Request("https://example.test"+p);
const allow=async()=>true,deny=async()=>false;
test("MTF Scalper research data route is owner-only and read-only",async()=>{
  assert.equal((await appRoute(req("/api/app/mtf"),{},{},{authorizeOwner:deny})).status,403);
  assert.equal((await appRoute(new Request("https://example.test/api/app/mtf",{method:"POST"}),{},{},{authorizeOwner:allow})).status,405);
});
test("MTF Scalper research data route returns the four paper tests (three gold, one US30) with trades and status",async()=>{
  const raw=new DatabaseSync(":memory:");raw.exec(readFileSync(new URL("./vta-schema.sql",import.meta.url),"utf8"));
  raw.prepare("INSERT INTO quorum_vta_trades VALUES ('vta_asia_breakout',1797932700,-1,3587.73,3596.73,3574.23,9,0.25,9,1,21.839,12,'TP',1797943500,3574.23,1.5,13.5,1797943500,1,1)").run();
  raw.prepare("INSERT INTO quorum_vta_state VALUES ('status:vta_asia_breakout','{\"bars\":60,\"last\":1797950700,\"status\":\"EVALUATED\",\"lastSignal\":1797932700}',1)").run();
  const r=await appRoute(req("/api/app/mtf"),{RESEARCH_DB:d1(raw)},{},{authorizeOwner:allow});
  assert.equal(r.status,200);const j=await r.json();
  assert.equal(j.trading_enabled,false);assert.deepEqual(j.tests.map(t=>t.label),["Asia breakout","Momentum stall","HYP3RSHOT","H1 FVG + M5 CHoCH engulfing","US30 overnight hold","US30 stretch fade (20-day, 2 sigma)"]);
  const a=j.tests[0];assert.equal(a.all.trades,1);assert.equal(a.withinCap.netR,1.5);assert.equal(a.status.status,"EVALUATED");assert.equal(a.recent.length,1);
});
test("the dashboard has its own MTF Scalper research tab and no VTA wording",()=>{
  assert.match(APP_PAGE,/\["mtf","MTF Scalper research"\]/);assert.match(APP_PAGE,/\/api\/app\/mtf/);
  assert.equal(/VTA/.test(APP_PAGE),false);
});
test("the Worker routes /api/app/mtf to the dashboard (owner auth required, never a 404)",async()=>{
  const {default:worker}=await import("./worker.mjs");
  for(const p of ["/api/app/mtf","/api/app/summary"]){
    const r=await worker.fetch(new Request("https://example.test"+p),{},{});
    assert.equal(r.status,403,p+" must reach the dashboard's owner check");
  }
  // and the bundle the owner deploys has the same route
  const bundle=readFileSync(new URL("./dist/worker.single.mjs",import.meta.url),"utf8");
  assert.match(bundle,/path==="\/api\/app\/mtf"\)\{/);
});
test("counts read naturally and the tab says the record is live only",()=>{
  assert.match(APP_PAGE,/" trade · ":" trades · "/);assert.match(APP_PAGE,/Live only:/);
});
