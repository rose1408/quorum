import test from "node:test";
import assert from "node:assert/strict";
import vm from "node:vm";
import worker from "./worker.mjs";
test("eight dashboard pages and syntactically valid embedded script",async()=>{const r=await worker.fetch(new Request("https://example.test/dashboard/classic"),{});assert.equal(r.status,200);const html=await r.text();for(const p of ["overview","markets","agents","strategy","learning","portfolio","risk","health"])assert.ok(html.includes('id="page-'+p+'"'));assert.ok(html.includes("REAL ORDERS DISABLED"));assert.ok(html.includes("Owner authentication required"));const script=html.match(/<script>([\s\S]*)<\/script>/)[1];new vm.Script(script);assert.ok(r.headers.get("content-security-policy").includes("connect-src 'self'"));});
test("private research refuses unauthenticated requests",async()=>{const r=await worker.fetch(new Request("https://example.test/api/research"),{});assert.equal(r.status,403)});

test("scheduler heartbeat survives an empty enabled set",async()=>{
 const calls=[];
 const db={prepare(sql){return {bind(...args){calls.push({sql,args});return this},async run(){},async first(){return null},async all(){return {results:[]}}}}};
 // The Worker runs an extra Step Index turn in the first minute of every 5-minute window, which made this test depend on the wall clock.
 const realNow=Date.now;Date.now=()=>(Math.floor(realNow()/300000)*300+120)*1000;
 try{await worker.scheduled({}, {RESEARCH_DB:db});}finally{Date.now=realNow;}
 assert.equal(calls.filter(c=>c.sql.includes("UPDATE quorum_workers SET status=")).length,1);assert.equal(calls.at(-1).args[0],"NO_ENABLED_STREAMS");
});
test("only GET dashboard and health are exposed",async()=>{
 assert.equal((await worker.fetch(new Request("https://example.com/dashboard",{method:"POST"}),{})).status,405);
 assert.equal((await worker.fetch(new Request("https://example.com/api/collect"),{})).status,404);
});
