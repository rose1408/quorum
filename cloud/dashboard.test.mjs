import test from "node:test";
import assert from "node:assert/strict";
import worker from "./worker.mjs";
test("dashboard has no dependency on database and no fake data",async()=>{
 const r=await worker.fetch(new Request("https://example.com/dashboard"),{});
 assert.equal(r.status,200); assert.match(r.headers.get("content-type"),/text\/html/);
 const h=await r.text();assert.match(h,/Awaiting verified market data/);assert.match(h,/REAL ORDERS DISABLED/);
});
test("scheduler heartbeat survives an empty enabled set",async()=>{
 const calls=[];
 const db={prepare(sql){return {bind(...args){calls.push({sql,args});return this},async run(){},async first(){return null}}}};
 await worker.scheduled({}, {RESEARCH_DB:db});
 assert.equal(calls.length,2);assert.equal(calls[1].args[0],"NO_ENABLED_STREAMS");
});
test("only GET dashboard and health are exposed",async()=>{
 assert.equal((await worker.fetch(new Request("https://example.com/dashboard",{method:"POST"}),{})).status,405);
 assert.equal((await worker.fetch(new Request("https://example.com/api/collect"),{})).status,404);
});
