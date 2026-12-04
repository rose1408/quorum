import test from "node:test";
import assert from "node:assert/strict";
import {DatabaseSync} from "node:sqlite";
import {readFileSync} from "node:fs";
import worker,{meteredDb,budgetLevel,budgetDay,readBudgetLevel,recordReads,READ_BUDGET,withHttpMeter,noteHttpUsage} from "./worker.mjs";
import {d1Client,flushUsage,loop} from "./collector/deriv-collector.mjs";

// Minimal D1-shaped wrapper over node:sqlite that reports meta like D1 (rows_read approximated by rows returned/changed).
function d1(raw){
  const stmt=sql=>{let params=[];const o={bind:(...p)=>{params=p;return o;},
    all:async()=>{const rows=raw.prepare(sql).all(...params);return {results:rows,meta:{rows_read:rows.length+10,rows_written:0}};},
    run:async()=>{const r=raw.prepare(sql).run(...params);return {results:[],meta:{rows_read:1,rows_written:Number(r.changes)}};},
    first:async()=>raw.prepare(sql).get(...params)??null};return o;};
  return {prepare:stmt,batch:async list=>{const out=[];for(const s of list)out.push(await s.run());return out;}};
}
const setup=()=>{const raw=new DatabaseSync(":memory:");raw.exec(readFileSync(new URL("./read-budget-schema.sql",import.meta.url),"utf8"));raw.exec("CREATE TABLE t(a INTEGER,b TEXT)");raw.exec("INSERT INTO t VALUES (1,'x'),(2,'y'),(3,'z')");return raw;};

test("levels follow the share of the soft daily budget",()=>{
  assert.equal(budgetLevel(0),"NORMAL");assert.equal(budgetLevel(READ_BUDGET.daily*0.69),"NORMAL");
  assert.equal(budgetLevel(READ_BUDGET.daily*0.7),"CONSTRAINED");assert.equal(budgetLevel(READ_BUDGET.daily*0.95),"CRITICAL");
});

test("the meter counts reads and writes through all, first, run and batch without changing results",async()=>{
  const raw=setup(),tally={reads:0,writes:0},db=meteredDb(d1(raw),tally);
  assert.equal((await db.prepare("SELECT a FROM t WHERE a>?").bind(1).all()).results.length,2);
  assert.deepEqual({...await db.prepare("SELECT a,b FROM t WHERE a=?").bind(2).first()},{a:2,b:"y"});
  assert.equal(await db.prepare("SELECT b FROM t WHERE a=?").bind(3).first("b"),"z");
  assert.equal(await db.prepare("SELECT a FROM t WHERE a=99").first(),null);
  await db.prepare("INSERT INTO t VALUES (?,?)").bind(4,"w").run();
  await db.batch([db.prepare("INSERT INTO t VALUES (?,?)").bind(5,"v")]);
  assert.ok(tally.reads>=40&&tally.writes===2,JSON.stringify(tally));
});

test("daily total sums every source, drives the level, and a missing table never sheds work",async()=>{
  const raw=setup(),db=d1(raw),now=Date.parse("2026-12-04T10:00:00Z")/1000;
  await recordReads(db,now,{reads:1000,writes:5},"worker-scheduled");await recordReads(db,now+60,{reads:2_000_000,writes:1},"worker-scheduled");
  await recordReads(db,now+90,{reads:900_000,writes:0},"github-deriv");await recordReads(db,now+95,{reads:50,writes:0},"worker-http");
  const s=await readBudgetLevel(db,now+120);
  assert.equal(s.rowsRead,2_901_050);assert.equal(s.level,"CONSTRAINED");
  assert.deepEqual(s.bySource,{"worker-scheduled":2_001_000,"github-deriv":900_000,"worker-http":50});
  assert.match(s.coverage,/Not counted/);
  assert.equal((await readBudgetLevel(db,now+86400)).level,"NORMAL","a new UTC day starts from zero");
  assert.equal(budgetDay(now),"2026-12-04");
  const bare=d1(new DatabaseSync(":memory:"));
  assert.equal((await readBudgetLevel(bare,now)).level,"NORMAL");
  await recordReads(bare,now,{reads:5,writes:0}); // must not throw
});

test("HTTP usage is batched: small requests add nothing to D1, heavy ones flush at most once a minute",async()=>{
  const raw=setup(),db=d1(raw),writes=[];const spy={prepare:s=>{if(/INSERT INTO quorum_read_budget/.test(s))writes.push(s);return db.prepare(s);},batch:db.batch};
  const t0=Date.parse("2026-12-04T10:00:00Z")/1000+3600;
  await noteHttpUsage(spy,{reads:10,writes:0},t0);assert.equal(writes.length,0);
  await noteHttpUsage(spy,{reads:400,writes:0},t0+1);assert.equal(writes.length,1);
  await noteHttpUsage(spy,{reads:900,writes:0},t0+20);assert.equal(writes.length,1,"within a minute: held back");
  await noteHttpUsage(spy,{reads:1,writes:0},t0+62);assert.equal(writes.length,2);
  const total=(await readBudgetLevel(db,t0+70)).bySource["worker-http"];assert.equal(total,10+400+900+1);
});

test("the HTTP wrapper meters handler reads and leaves the response untouched",async()=>{
  const raw=setup(),db=d1(raw);
  const h=withHttpMeter(async(req,env)=>{const r=env.RESEARCH_DB?await env.RESEARCH_DB.prepare("SELECT a FROM t").all():{results:[]};return Response.json({n:r.results.length});});
  const res=await h(new Request("https://x.test/"),{RESEARCH_DB:db});assert.deepEqual(await res.json(),{n:3});
  const none=await h(new Request("https://x.test/"),{});assert.equal(none.status,200);
});

test("collector usage comes from D1 REST meta and is flushed in one small write per pass",async()=>{
  const sent=[];
  const q=d1Client({accountId:"a",databaseId:"d",token:"T"},async(url,init)=>{const b=JSON.parse(init.body);sent.push(b.sql);return {ok:true,status:200,json:async()=>({success:true,result:[{results:[],meta:{rows_read:120,rows_written:2}}]})};});
  await q("SELECT 1");await q("SELECT 2");
  assert.deepEqual(q.usage,{reads:240,writes:4});
  assert.equal(await flushUsage(q,"github-deriv",Date.parse("2026-12-04T10:00:00Z")/1000),true);
  assert.deepEqual(q.usage,{reads:120,writes:2},"only the flush statement itself is left, counted into the next pass");assert.match(sent.at(-1),/quorum_read_budget/);
  q.usage.reads=0;q.usage.writes=0;assert.equal(await flushUsage(q,"github-deriv"),false,"nothing to flush");
  const down=d1Client({accountId:"a",databaseId:"d",token:"T"},async()=>({ok:false,status:400,json:async()=>({success:false})}));
  down.usage.reads=50;assert.equal(await flushUsage(down,"github-news"),false);assert.equal(down.usage.reads>=50,true,"kept for the next pass");
});
